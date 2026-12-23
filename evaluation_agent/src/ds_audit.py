"""Deterministic checks shared by all DeepSeek sessions."""
import json
import re

LABELS={"NOT_APPLICABLE":"不适用","PASS":"通过","FAIL":"未通过","INSUFFICIENT_EVIDENCE":"证据不足"}
EXPECTED={"not_applicable":"NOT_APPLICABLE","pass":"PASS","fail":"FAIL","unknown":"INSUFFICIENT_EVIDENCE"}


def validate_finding(k, finding, task, *, preliminary=False):
    status=finding["status"]
    if not isinstance(status,str) or status not in LABELS:
        raise ValueError(k+" 状态无效")
    refs=finding["refs"]
    if (not isinstance(refs,list) or not 1<=len(refs)<=5 or
        not all(isinstance(x,str) and x in task["evidence"] for x in refs)):
        raise ValueError(k+" 须引用本轮提供的证据键")
    rule=task["constraints"].get(k)
    if status=="NOT_APPLICABLE" and (not rule or rule["outcome"]!="not_applicable"):
        raise ValueError(k+" 未经契约批准不可豁免")
    if rule and (status!=EXPECTED[rule["outcome"]] or rule["required_ref"] not in refs):
        raise ValueError(k+" 必须遵守 constraints 并引用 required_ref")
    if len(set(refs))!=len(refs):
        raise ValueError(k+" 引用重复")
    if status in ("PASS","FAIL") and k[0] in "ABCDEH" and all(task["evidence"][x].get("层级")=="CLAIM_ONLY" for x in refs) and k not in ("D1","D17","D18","D19","D20","C1","C2","C3","C4","C5","C6","C7"):
        # Keep an unsupported opinion only if the evidence screen will explicitly flag it.
        from standards import minimum_error
        if not preliminary or rule or not minimum_error(k,finding,task["evidence"]):
            raise ValueError(k+" 仅有自述不能证明运行行为或失败")
    why=finding["why"]+" "+finding.get("next_check","")
    if re.search(r"待核|待复核|人工签署|人工复核|(?:扣|得|加)(?:了|除)?\s*\d+(?:\.\d+)?\s*分",why):
        raise ValueError(k+" 只写证据事实，不得写分值或安排人工操作")
    if re.search(r"(?:涉嫌|构成|确定|确认|存在|认定|明显|证明|属于)(?:学术|数据|实验|主动|恶意|故意)?(?:造假|伪造|虚构)",why):
        raise ValueError(k+" 只陈述可定位的矛盾，禁止推断个人诚信")
    if status=="PASS" and any(x in why for x in ("有运行号","看到运行号","含运行号","含运行编号")):
        if not any(re.search(r"run_id|运行号|运行编号",task["evidence"][ref]["内容"]) for ref in refs):
            raise ValueError(k+" 所引用的摘要不含运行号")
    if status!="PASS" and k[0] in "AH" and any(x in why for x in ("旋转","透视","多人并发")):
        raise ValueError(k+" 请按单机验收条件判断，扩展场景不计分")


def flags(data):
    history=json.loads(data["cards"]["HISTORY"]["text"])
    if "汇总查询" in history:
        n=history["汇总查询"]
        count=history["明细正例"]+history["明细负例"]
        if count!=n:
            return [f"历史汇总有 {n} 条查询，阈值明细有 {count} 条。两者可能采用不同的样本范围，差额本身不能证明虚构。"]
    return []
