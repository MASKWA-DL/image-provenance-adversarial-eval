"""Collect fresh observations. No access to previous ratings or review comments."""
import ast
import csv
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET
import zipfile

from evidence import PINS, BASE, REQ, history, digest
from measure import environment, reuse, run_local

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent/"llm-content-trust-trace"
GROUPS = dict(zip("ABCDEFGH",["功能完成度","工程实现质量","实验设计与技术效果","结果真实性与证据可信度","测试与验证","可复现性与交付","技术文档质量","安全与隐私"]))
WEIGHTS = dict(zip(GROUPS,[20,15,15,20,10,10,5,5]))
# Card tags describe collection sources and remain stable across rubric versions.
SOURCES = dict(zip(GROUPS,["A","BE","D","CH","BE","F","G","EH"]))
DOCS = {
    "README.md":"ACDFG", "models/README.md":"BCFG", "requirements-platform.txt":"BF",
    "docs/requirements.md":"ACDEGH","docs/ADR.md":"BDG","docs/architecture.md":"ABEG",
    "docs/harness.md":"BCDFG","docs/conventions.md":"BEG","docs/README.md":"CG",
    "docs/plan.md":"G","experiments/agreements/PRETEST-ACCEPTANCE-v0.1.md":"CD",
    BASE+"/README.md":"CDG"}
MODULES = {
    "pipeline":"ABCDE","cli":"ABF","generate":"ABFG","decision":"ABD","localize":"AD",
    "web":"BCEH","registry":"BE","registration":"ABDE","config":"BF","evidence":"AE","store":"BE"}
OTHER = {"verify_evidence.py":"AE","webui/app.js":"CH","webui/index.html":"H",
         "tests/test_platform.py":"BE","tests/test_web_boundaries.py":"BE","tests/test_registration.py":"BE"}

def dump(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),"utf8")

def rubric():
    with (HERE/"config/course.tsv").open(encoding="utf-8-sig") as f:
        items=list(csv.DictReader(f,delimiter="\t"))
    expected=[k+str(i+1) for k,n in WEIGHTS.items() for i in range(n)]
    if len(items)!=100 or [r["id"] for r in items]!=expected:
        raise ValueError("评分项编号、顺序或权重有误")
    for r in items:
        if not r["项目"] or not r["评审要求"] or r["自动核验"] is None:
            raise ValueError(r["id"])
        r["满分"]=1
    return items

def constraints_for(items,cards):
    rules={}
    for row in items:
        if not row["自动核验"]:
            continue
        ref,_,metric=row["自动核验"].partition(":")
        source=json.loads(cards[ref]["text"])
        if ref=="HISTORY":
            outcome=source.get("验收复算",{}).get(metric,["unknown"])[0]
        else:
            outcome=source[0]
        if outcome not in ("pass","fail","unknown"):
            raise ValueError("不支持的核验状态 "+ref)
        rules[row["id"]]={"outcome":outcome,"required_ref":ref}
    return rules

SECRET = re.compile(r"(?i)(?:sk-[\w-]{10,}|(?:bearer|authorization|api[_-]?key|password|access[_-]?token)\s*[:= ]\s*\S+|-----BEGIN .*?PRIVATE KEY-----)")
def clean(text):
    text=SECRET.sub("[已隐藏]",text)
    text=re.sub(r"(?i)\b[A-Z]:[\\/][^\s，。；|]+","[本地路径]",text)
    text=re.sub(r"\b[\w.+-]+@[\w.-]+\.\w+\b","[邮件]",text)
    text=re.sub(r"\b1[3-9]\d{9}\b","[电话]",text)
    text=re.sub(r"https?://[^\s)]+","[链接]",text)
    return text

def read_file(root,rel):
    p=root/rel
    if not p.resolve().is_relative_to(root.resolve()) or p.is_symlink() or not p.is_file():
        raise FileNotFoundError(rel)
    if p.stat().st_size>8_000_000:
        raise ValueError(rel)
    return p

def doc_chunks(path):
    if path.suffix==".docx":
        with zipfile.ZipFile(path) as z:
            if z.getinfo("word/document.xml").file_size>20_000_000:
                raise ValueError("大文档")
            xml=ET.fromstring(z.read("word/document.xml"))
        paras=["".join(t.text or "" for t in p.findall(".//{*}t")) for p in xml.findall(".//{*}p")]
        ids=sorted(set(re.findall(REQ,"\n".join(paras))))
        # Only requirement identifiers and the NFR rows of the specification leave the machine.
        yield "需求编号",{"段落数":len(paras),"编号":ids}
        if path.name.startswith("01_"):
            for i,row in enumerate(xml.findall(".//{*}tr"),1):
                s=" ".join(t.text or "" for t in row.findall(".//{*}t"))
                if "REQ-NFR-" in s:
                    yield f"表格行{i}",s[:380]
        return
    lines=path.read_text("utf-8-sig").splitlines()
    for start in range(0,len(lines),12):
        keep=[]
        for n,line in enumerate(lines[start:start+12],start+1):
            if not line.strip() or re.search("自评|联系方式|手机号|学号|电子邮箱|签字|签名人|姓名|负责人|作者姓名|@|手写签名",line):
                continue
            if path.name.startswith("PRETEST") and not re.search("查询|样本|误|负例|接受|阈值|漏报|未调|盲测|调参|对照|运行一次|组级",line):
                continue
            keep.append(f"{n} {line.strip()[:360]}")
        if keep:
            yield f"L{start+1}-{min(start+12,len(lines))}","\n".join(keep)

def code_chunks(path):
    text=path.read_text("utf-8-sig")
    lines=text.splitlines()
    if path.suffix==".py":
        tree=ast.parse(text)
        funcs=sorted((f for f in ast.walk(tree) if isinstance(f,(ast.FunctionDef,ast.AsyncFunctionDef))),key=lambda f:f.lineno)
        yield "结构",{"行数":len(lines),"函数起止行":[f"{f.name} {f.lineno}-{f.end_lineno}" for f in funcs][:100]}
    if path.name.startswith("test_"):
        pattern=r"assert|mock\.|subprocess.run|patch\("
    elif path.name=="web.py":
        pattern=r"api/|alert|提示|失败|请求 ID|报告|检测|上传|同源|status|send_error|LOOPBACK|MAX_|def handle_|pipeline\."
    else:
        pattern=r"raise |threshold|pipeline\.|verify_package|\.execute\(|\.commit\(|\.rollback|FOREIGN KEY|UNIQUE|device|from_pretrained|sha256|fingerprint|signature|\.eval\(|return |def |if |ORDER BY|local_files_only"
    picks=[(i,l.strip()[:165]) for i,l in enumerate(lines,1)
           if l.strip() and (path.suffix!=".py" or re.search(pattern,l)) and not SECRET.search(l)]
    budget=68 if path.suffix==".py" else 115
    # Even sampling prevents only the beginning of large modules being visible.
    if len(picks)>budget:
        picks=[picks[round(i*(len(picks)-1)/(budget-1))] for i in range(budget)]
    for pos in range(0,len(picks),22):
        chunk=picks[pos:pos+22]
        yield f"L{chunk[0][0]}-{chunk[-1][0]} 节选","\n".join(f"{i} {l}" for i,l in chunk)

def reality(root):
    bad=[name for name,h in PINS.items() if digest(read_file(root,name))!=h]
    if bad:
        return {"状态":"摘要变化，原件身份未确认，不能据此认定造假","差异":bad}
    summary,raw,dev,conf=[json.loads((root/name).read_bytes()) for name in PINS]
    checks=history(root)
    def records(data):
        m=data["methods"]["dinov2"]
        return [[x["record"] for group in m[k+"_scores_by_source_group"].values() for x in group]
                for k in ("positive","negative")]
    pos,neg=records(raw)
    dp,dn=records(dev)
    def unique(r):
        best=min(x["phash_distance"] for x in r["candidates"])
        return [x["asset_id"] for x in r["candidates"] if x["phash_distance"]==best]==[r["expected_gallery"]]
    common={k:len({r[k] for r in dp+dn}&{r[k] for r in pos+neg}) for k in ("source_input_sha256","sha256")}
    ids=[int(re.search(r"q(\d+)",r["query"])[1]) for r in pos+neg]
    total=summary["query_count"]
    if type(total)!=int or not 0<total<=100000:
        raise ValueError("无效查询数量")
    return {"状态":"4 份原件摘要一致且汇总已复算，未重新运行独立集","汇总查询":total,
            "汇总运行号":summary.get("run_id"),"明细运行号":raw.get("test_run_id"),
            "明细正例":len(pos),"明细负例":len(neg),"重复编号数":len(ids)-len(set(ids)),
            "按连续编号假设未见":sorted(set(range(1,total+1))-set(ids))[:100],
            "开发集与测试集可见哈希交集数量":common,"按候选重算pHash唯一首位":sum(map(unique,pos)),
            "阈值":conf["tau_b"],"组级误接受率上限":raw["alpha"],"验收复算":checks,
            "来源说明":summary.get("evidence_scope"),"局限":"未独立核验源图标签、过程日志或实际运行次数"}

def collect(root,out,args):
    rows=rubric()
    cards={}
    hashes={}
    def add(key,scope,source,value):
        if key in cards:
            raise ValueError("重复证据编号")
        text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
        origin,level="static_inspection","STATIC"
        if key=="UNIT" or key.startswith("RUN_"):
            origin="peer_runner" if key in ("UNIT","RUN_dev") else "fixture_demo"
            level="OBSERVED"
            if key.startswith("RUN_") and value[0]=="unknown":
                level="CLAIM_ONLY"
            if key=="RUN_dev" and value[0]=="pass":
                level="REPRODUCED"
        elif source.split(" ")[0].endswith((".md",".docx")) and key!="HISTORY":
            origin,level="target_claim","CLAIM_ONLY"
        cards[key]={"scope":scope,"source":source,"text":clean(text),"origin":origin,"level":level}
    sources=dict(DOCS)
    sources.update({f"platform_app/{name}.py":scope for name,scope in MODULES.items()})
    sources.update(OTHER)
    for p in sorted((root/"docs").glob("0[0-8]_*.docx")):
        sources[p.relative_to(root).as_posix()]="GH" if p.name.startswith("01_") else "G"
    for j,(name,scope) in enumerate(sources.items(),1):
        try:
            path=read_file(root,name)
            hashes[name]=digest(path)
            chunks=code_chunks(path) if path.suffix in {".js",".py",".html"} else doc_chunks(path)
            for i,(location,value) in enumerate(chunks,1):
                add(f"S{j:02d}_{i}",scope,name+" "+location,value)
        except (OSError,ValueError,SyntaxError,ET.ParseError,zipfile.BadZipFile,KeyError):
            add(f"S{j:02d}_0",scope,name,"未能读取或解析，不能推断功能缺失")
    try:
        stats=reality(root)
    except (OSError,ValueError,TypeError,IndexError,AttributeError,KeyError,ZeroDivisionError):
        stats={"状态":"原件缺失或字段不一致，复算未完成"}
    add("HISTORY","ACDG",BASE+" 及冻结配置，按逐条候选重算",stats)
    for name in PINS:
        try:
            hashes[name]=digest(read_file(root,name))
        except (OSError,ValueError):
            pass
    try:
        comparison,versions=environment(root)
        add("ENV","ABCDEFGH","当前 Python 和直接依赖",{"匹配":comparison,"实装":versions})
    except (OSError,ValueError,AttributeError):
        add("ENV","ABCDEFGH","当前环境","依赖版本匹配未能核实")
    try:
        add("CALLS","ABCE","CLI 与 Web 公共调用 AST",reuse(root))
    except (SyntaxError,OSError,ValueError):
        add("CALLS","ABCE","CLI 与 Web 公共调用 AST",["unknown","未能验证公共入口"])
    checks,tests,runs=run_local(root,out,args)
    if runs["smoke"]["exit"]!=0 or any(v["exit"]=="timeout" for v in runs.values()) or not tests or checks.get("interrupted") or not checks.get("device"):
        raise ValueError("采集过程未完整执行，保留日志，不发布评分")
    checks.setdefault("dev",["unknown","本次未运行原伙伴开发集 demo"])
    for key in ("archive","duplicate_id","duplicate_image","bindings","device","reg","wm","upload","rank","verify","integrity","crop","pages","generation","speed","verify_speed","resources"):
        checks.setdefault(key,["unknown","未取得观测结果"])
    for key,value in checks.items():
        if re.fullmatch("[a-z_]{1,32}",key):
            add("RUN_"+key,"ABCDEFGH","本轮独立临时目录实测 · "+key,value)
    add("UNIT","ABCDEFGH","本轮单元测试及进程状态",{"结果":dict(Counter(tests.values())),
        "进程退出码":{k:v["exit"] for k,v in runs.items()},"用例":tests})
    for name,h in hashes.items():
        if digest(read_file(root,name))!=h:
            raise ValueError("采集期间材料有变，请重跑")
    # Explicit acceptance conditions only. No historical mark or project self-score.
    constraints=constraints_for(rows,cards)
    evidence={"time":datetime.now(timezone.utc).isoformat(),"items":rows,"cards":cards,"constraints":constraints}
    dump(out/"evidence.json",evidence)
    dump(out/"local.json",{"files":hashes,"runs":runs,"evidence_sha256":digest(out/"evidence.json")})
    return evidence
