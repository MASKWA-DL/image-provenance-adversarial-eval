"""Transport for DeepSeek only. Never log request headers, raw error bodies or keys."""
import getpass
import json
import os
import re
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

BASE = "https://api.deepseek.com"
MODEL = "deepseek-flash"


class ReviewError(Exception):
    pass


class OutputError(ReviewError):
    """A completed generation that cannot be used as a valid review."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def detach_key():
    """Remove the key from the inherited environment before launching any child."""
    key = os.environ.pop("DEEPSEEK_API_KEY", "").strip()
    if not key and os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as handle:
                key = winreg.QueryValueEx(handle, "DEEPSEEK_API_KEY")[0].strip()
        except OSError:
            pass
    return key


def prompt_key(gui=False,*,batch=False):
    if not gui:
        if not sys.stdin.isatty():
            raise ReviewError("未设置 DEEPSEEK_API_KEY。请双击 evaluate.cmd 在本机输入。")
        return getpass.getpass("DeepSeek API 密钥（不回显，留空取消） ").strip()
    import tkinter as tk
    from tkinter import ttk
    win = tk.Tk()
    win.title("DeepSeek · 图像溯源平台多智能体评审")
    win.resizable(False, False)
    body = ttk.Frame(win, padding=24)
    body.pack()
    ttk.Label(body, text="连接你的 DeepSeek API", font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
    budget="三轮独立复测最多 36 次计费生成。" if batch else "单独校准最多 6 次，完整流程最多 12 次计费生成。"
    ttk.Label(body, text="输入已轮换的密钥，仅本次使用，不保存。请勿发到聊天。\n"
                        "将向 api.deepseek.com 发送选取的技术文档、代码片段及脱敏测试摘要。\n"
                        f"校准偏差将记录并继续正式评审。{budget}\n"
                        "可取消后查看 evidence 目录中的脱敏摘要。", justify="left").pack(anchor="w", pady=14)
    entry = ttk.Entry(body, show="●", width=65, exportselection=False)
    entry.pack(fill="x")
    status = ttk.Label(body, text="模型 deepseek-flash · 仅直连官方 HTTPS 接口")
    status.pack(anchor="w", pady=10)
    result = []
    def submit(*_):
        value = entry.get().strip()
        if not re.fullmatch(r"sk-[a-zA-Z0-9_-]{12,180}", value):
            status.config(text="请输入有效的 DeepSeek 密钥，或点取消。")
            return
        result.append(value)
        entry.delete(0, "end")
        win.destroy()
    ttk.Button(body, text="连接并评审", command=submit).pack(side="right")
    ttk.Button(body, text="取消", command=win.destroy).pack(side="right", padx=10)
    win.bind("<Return>", submit)
    win.bind("<Escape>", lambda _: win.destroy())
    win.after(1200000, win.destroy)
    win.update_idletasks()
    win.geometry(f"+{max(0,(win.winfo_screenwidth()-win.winfo_width())//2)}+{max(0,(win.winfo_screenheight()-win.winfo_height())//2)}")
    win.lift()
    entry.focus_set()
    win.mainloop()
    return result[0] if result else ""


def parse_json(text):
    def unique(pairs):
        obj={}
        for k,v in pairs:
            if k in obj:
                label=k if re.fullmatch(r"[A-H][0-9]{1,2}|review|status|why|refs|next_check",k) else "未知字段"
                raise ValueError("重复 JSON 字段 "+label)
            obj[k]=v
        return obj
    return json.loads(text, object_pairs_hook=unique)


class DeepSeek:
    def __init__(self, key):
        if not re.fullmatch(r"sk-[a-zA-Z0-9_-]{12,180}", key):
            raise ReviewError("密钥未输入或格式无效，已停止。")
        self._key = key
        self.trace = []
        self.attempts = 0
        self.phase = "project"
        self.validation_attempts = 1  # 6 calibration + up to 6 live calls, no extra paid generations
        self._lock = threading.Lock()

    def request(self, path, data=None):
        if path not in ("/models", "/chat/completions"):
            raise ReviewError("目标接口无效。")
        raw = None if data is None else json.dumps(data, ensure_ascii=False).encode()
        if raw and self._key.encode() in raw:
            raise ReviewError("请求正文含密钥，已停止。")
        req = Request(BASE + path, data=raw, headers={
            "Authorization": "Bearer " + self._key, "Content-Type": "application/json",
            "Accept": "application/json", "User-Agent": "ImageEvidenceReview/2.0"})
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=240 if raw else 20) as res:
                blob = res.read(2_000_001)
        except HTTPError as ex:
            explanation = {401: "密钥未通过认证", 402: "余额不足", 403: "访问受限",
                           429: "请求频率受限", 400: "请求参数有误", 422: "模型参数不兼容"}
            raise ReviewError(f"DeepSeek HTTP {ex.code}，{explanation.get(ex.code,'请求失败')}。") from None
        except (URLError, OSError):
            raise ReviewError("无法连接 DeepSeek，请检查 HTTPS 网络连接。") from None
        if len(blob) > 2_000_000 or self._key.encode() in blob:
            raise ReviewError("接口响应异常，已停止。")
        try:
            return json.loads(blob)
        except ValueError:
            raise ReviewError("接口未返回有效 JSON。") from None

    def check(self):
        names = {m.get("id") for m in self.request("/models").get("data", [])}
        if MODEL not in names:
            raise ReviewError(f"账号模型列表中未找到 {MODEL}，请核对官方模型名。")

    def complete(self, role, system, payload):
        with self._lock:
            if self.attempts>=12:
                raise ReviewError("已达到本轮 12 次生成预算，停止出分。")
            self.attempts+=1
        start = time.monotonic()
        rsp = self.request("/chat/completions", {
            "model": MODEL, "temperature": 0, "stream": False, "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"}, "max_tokens": 15000,
            "messages": [{"role":"system","content":system},
                         {"role":"user","content":json.dumps(payload, ensure_ascii=False)}]})
        choices = rsp.get("choices") if isinstance(rsp,dict) else None
        if not isinstance(choices,list) or not choices or not isinstance(choices[0],dict):
            raise ReviewError("DeepSeek 接口响应缺少有效的生成记录。")
        choice = choices[0]
        with self._lock:
            self.trace.append({"phase": self.phase,"role": role, "model": rsp.get("model"), "request_id": rsp.get("id"),
                               "elapsed_s":round(time.monotonic()-start,2), "usage":rsp.get("usage",{}),
                               "finish_reason":choice.get("finish_reason")})
        if choice.get("finish_reason") != "stop":
            raise OutputError(role+" 模型输出中断，无法形成完整判定。")
        message = choice.get("message")
        if not isinstance(message,dict) or not isinstance(message.get("content"),str):
            raise OutputError(role+" 缺少可解析的模型输出。")
        return message["content"]
