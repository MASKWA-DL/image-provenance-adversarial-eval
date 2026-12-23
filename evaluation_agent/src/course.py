"""Frozen scope, evidence provenance and course report fields."""
from pathlib import Path
from collections import Counter
from datetime import datetime,timezone
import json
import re

from ds_api import ReviewError, MODEL, parse_json
from ds_evidence import HERE, ROOT, constraints_for, digest, dump, rubric, collect, SECRET
from ds_audit import LABELS
from support import add_verified_facts
from scoring import policy
from standards import VERSION, standards
from arbitration import DIRECTIVE

EVIDENCE=HERE/"evidence"
REPORTS=HERE/"reports"
CONTRACT=HERE/"config/contract.json"
COLLECTOR=("src/probe.py","src/measure.py","src/evidence.py","src/ds_evidence.py","config/models.json","config/course.tsv","config/contract.json")

def stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")

def contract():
    cfg=parse_json(CONTRACT.read_text("utf-8-sig"))
    if cfg["target"]!=ROOT.name or not cfg["version"]:
        raise ReviewError("目标项目与契约不匹配")
    checks={}
    for claim in cfg["claims"]:
        for num,(name,*ranges) in enumerate(claim["checks"],1):
            ids=[]
            for span in ranges:
                match=re.fullmatch(r"([A-H])(\d+)-(\d+)",span)
                if not match:
                    raise ReviewError("无效的验收范围")
                group,lo,hi=match.groups()
                ids.extend(group+str(i) for i in range(int(lo),int(hi)+1))
            checks[f'{claim["claim"]}-{num}']={"claim":claim["name"],"name":name,"ids":ids}
    ids=[k for c in checks.values() for k in c["ids"]]
    if len(checks)!=10 or len(ids)!=100 or set(ids)!={r["id"] for r in rubric()}:
        raise ReviewError("契约应完整覆盖 100 项且不能重复")
    exempt=cfg["exemptions"]
    if not isinstance(exempt,dict) or (exempt and (not str(cfg["approval_record"] or "").strip() or
        not set(exempt)<set(ids) or not all(isinstance(x,str) and x.strip() for x in exempt.values()))):
        raise ReviewError("豁免须有批准记录、有效项目编号及理由，且至少保留一个计分项")
    return cfg,checks

def hashes(files):
    return {name:digest(HERE/name) for name in files}

LOCK=HERE/"config/standard.lock.json"


def standard_files():
    return sorted(p.relative_to(HERE).as_posix() for p in
                  [*(HERE/"src").glob("*.py"),*(HERE/"config").glob("*.tsv"),
                   *(HERE/"config").glob("*.json")] if p!=LOCK)


def verify_standard():
    try:
        locked=parse_json(LOCK.read_text("utf8"))
        if locked["files"]!=hashes(standard_files()) or locked["model"]!=MODEL:
            raise ReviewError("评价代码、模型或配置与已冻结标准不一致，停止本轮")
        return digest(LOCK)
    except (OSError,ValueError,TypeError,KeyError):
        raise ReviewError("缺少有效的冻结清单，停止本轮") from None


def target_hashes():
    paths=[p for base in ("platform_app","tests","webui","scripts") for p in (ROOT/base).rglob("*")
           if p.suffix in {".py",".js",".html",".css"} and p.is_file()]
    paths.extend(p for p in ROOT.glob("*.py") if p.is_file())
    if any(not p.resolve().is_relative_to(ROOT.resolve()) for p in paths):
        raise ReviewError("目标文件超出项目目录")
    return {p.relative_to(ROOT).as_posix():digest(p) for p in sorted(paths)}

def create_snapshot(args):
    contract()
    out=EVIDENCE/stamp()
    out.mkdir(parents=True)
    source=target_hashes()
    tools=hashes(COLLECTOR)
    data=collect(ROOT,out,args)
    if source!=target_hashes() or tools!=hashes(COLLECTOR):
        raise ReviewError("采集期间项目或采集器有变化")
    manifest={"snapshot":out.name,"collector":tools,"target":source,
              "local_sha256":digest(out/"local.json"),"evidence_sha256":digest(out/"evidence.json")}
    dump(out/"manifest.json",manifest)
    preflight(out,check_bundle(out))
    (EVIDENCE/"latest.txt").write_text(out.name,"ascii")
    print("采集完成",out.name,len(data["cards"]),"条证据。未调用模型。")
    return out

def select_snapshot(name):
    if not name:
        if not (EVIDENCE/"latest.txt").exists():
            raise ReviewError("尚无完整快照。仅为可信项目运行 collect.cmd。")
        name=(EVIDENCE/"latest.txt").read_text("ascii").strip()
    if not re.fullmatch(r"\d{8}T\d{12}Z",name):
        raise ReviewError("无效的快照编号")
    folder=EVIDENCE/name
    if folder.resolve().parent!=EVIDENCE.resolve() or not folder.is_dir():
        raise ReviewError("指定快照不存在")
    return folder

def check_bundle(folder):
    cfg,_=contract()
    manifest=parse_json((folder/"manifest.json").read_text("utf8"))
    if (manifest["snapshot"]!=folder.name or manifest["collector"]!=hashes(COLLECTOR) or
        manifest["target"]!=target_hashes() or manifest["local_sha256"]!=digest(folder/"local.json") or
        manifest["evidence_sha256"]!=digest(folder/"evidence.json")):
        raise ReviewError("目标、规则或材料有变化，需重新采集")
    local=json.loads((folder/"local.json").read_bytes())
    if manifest["evidence_sha256"]!=local["evidence_sha256"]:
        raise ReviewError("证据摘要不一致")
    data=parse_json((folder/"evidence.json").read_text("utf8"))
    if data["items"]!=rubric() or data["constraints"]!=constraints_for(data["items"],data["cards"]):
        raise ReviewError("量表或自动结论不一致")
    scoring=policy(data["items"],cfg["version"])
    # Retain the archived collection untouched. Bind the current weights only in the review copy.
    for item in data["items"]:
        item["满分"]=scoring["weights"][item["id"]]
    for info in local["runs"].values():
        if info["log"] not in {"unit.log","smoke.log","package.log","demo.log"} or digest(folder/info["log"])!=info["sha256"]:
            raise ReviewError("日志校验未通过")
    for name,expected in local["files"].items():
        path=ROOT/name
        if not path.resolve().is_relative_to(ROOT.resolve()) or not path.is_file() or digest(path)!=expected:
            raise ReviewError("项目材料已变化，需重新采集")
    add_verified_facts(ROOT,local["files"],data["cards"])
    if SECRET.search(json.dumps(data["cards"],ensure_ascii=False)):
        raise ReviewError("快照包含未清除的敏感内容，禁止外发")
    for k in cfg["exemptions"]:
        ref="EXEMPT_"+k
        data["cards"][ref]={"source":"已登记的契约豁免 "+k,"origin":"contract","level":"STATIC",
                            "scope":"ABCDEFGH","text":"该验收点已列入教师批准豁免清单，具体凭据仅本地留存。"}
        data["constraints"][k]={"outcome":"not_applicable","required_ref":ref}
    data["snapshot"]=folder.name
    return data

def freeze(folder,out,data,system,roles):
    cfg,_=contract()
    files=sorted(p.relative_to(HERE).as_posix() for p in (HERE/"src").glob("*.py"))
    record={"contract":cfg,"model":MODEL,"snapshot":folder.name,"reviewer":hashes(files),
            "scoring":policy(data["items"],cfg["version"]),
            "manifest":json.loads((folder/"manifest.json").read_bytes()),
            "standard_sha256":verify_standard(),"review_mode":"blind-v4","evidence_standard":VERSION,"minimum":standards(data["items"]),
            "budget":{"requests":12,"extra_target_runs":0}}
    record["instructions"]={"system":system,"arbitrator":DIRECTIVE,"roles":{k:list(v) for k,v in roles.items()}}
    dump(out/"freeze.json",record)
    dump(out/"evidence.json",data)
    return record

def verify_freeze(folder,out,record):
    if (record!=parse_json((out/"freeze.json").read_text("utf8"))
        or record["standard_sha256"]!=verify_standard()
        or record["scoring"]!=policy(rubric(),record["contract"]["version"])
        or record["manifest"]!=parse_json((folder/"manifest.json").read_text("utf8"))
        or record["reviewer"]!=hashes(record["reviewer"])
        or check_bundle(folder)!=json.loads((out/"evidence.json").read_bytes())):
        raise ReviewError("评审期间评价器或快照有变化，禁止发布")

def course_rows(entries,data):
    _,checks=contract()
    rows={r["id"]:r for r in entries}
    replies=[]
    for code,c in checks.items():
        group=[rows[k] for k in c["ids"]]
        counts=Counter(r["status"] for r in group)
        c["counts"]=dict(counts)
        c["status"]=next(x for x in ("FAIL","INSUFFICIENT_EVIDENCE","PASS","NOT_APPLICABLE") if counts[x])
        for r in group:
            refs=[data["cards"][key] for key in r["refs"]]
            levels={key:card.get("level","STATIC") for key,card in zip(r["refs"],refs)}
            r.update(criterion_id=r["id"],check=code,scope=c["claim"]+" · "+c["name"],
                     evidence_ids=r["refs"],evidence_level=levels,finding=r["why"],
                     score_suggestion=None,human_signoff=None)
            uncertain=r["status"]=="INSUFFICIENT_EVIDENCE"
            r["missing_evidence"]=[r["why"]] if uncertain else []
            r["suggested_check"]=r.get("next_check","")
            if r["status"] in ("FAIL","INSUFFICIENT_EVIDENCE"):
                replies.append({"criterion_id":r["id"],"finding":r["why"],"response":"","new_evidence_ids":[]})
    return checks,replies

def preflight(folder,data):
    """List only observations fixed by the runner. Never infer the remaining judgments."""
    from ds_audit import flags,EXPECTED
    from html import escape
    def cell(v):
        return escape(str(v)).replace("|","｜").replace("\n"," ").replace("[","［").replace("]","］")
    cards=data["cards"]
    summary=json.loads(cards["UNIT"]["text"])["结果"]
    lines=["# 快照预检记录","",f"快照编号 `{folder.name}`。包含 {len(cards)} 条证据。单元测试通过 {summary.get('pass',0)} 项。",
           "", "仅列出程序可直接判定的验收点。未调用 DeepSeek，未完成模型校准或项目评分。历史数据按文件复算，合成图仅支持本机样例。",""]
    lines += ["- "+note for note in flags(data)]
    lines+=["","|编号|检查|判定|引用|程序观测|","|---|---|---|---|---|"]
    for r in data["items"]:
        rule=data["constraints"].get(r["id"])
        if not rule:
            continue
        ref=rule["required_ref"]
        value=cards[ref]["text"]
        if ref=="HISTORY":
            history=json.loads(value)
            metric=r["自动核验"].split(":")[1]
            value=history.get("验收复算",{}).get(metric,["unknown",history.get("状态")])[1]
        elif not ref.startswith("EXEMPT_"):
            value=json.loads(value)[1]
        lines.append("|"+"|".join(map(cell,[r["id"],r["评审要求"],LABELS[EXPECTED[rule["outcome"]]],ref,value]))+"|")
    (folder/"preflight.md").write_text("\n".join(lines)+"\n","utf8")
