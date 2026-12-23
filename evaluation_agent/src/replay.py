"""Offline score comparison. Uses saved judgments only. Never publishes a new grade."""
import re
from course import REPORTS, check_bundle, select_snapshot, contract
from ds_api import ReviewError,parse_json
from ds_evidence import GROUPS, digest, dump
from ds_audit import LABELS
from scoring import score,policy,totals
from support import reconcile,require_supported
from standards import VERSION,standards
from arbitration import read_record


def diagnostic(out,name,original,task,first,blind,final,audit):
    """Report historical routing without treating missing online opinions as evidence gaps."""
    pending=audit["needs_arbitration"]
    ids=audit["disagreements"]
    weights={r["id"]:r.get("weight",r["满分"]) for r in original["items"]}
    total=sum(weights[k] for k in ids)
    lines=["# 历史分歧回放","",f"[原报告](../../{name}/report.html) 得分 {original['automatic_score']:g}/100。"
           f"共有 {len(ids)} 项分歧，涉及原权重 {total:g} 分。按当前证据规则可直接判定 {len(ids)-len(pending)} 项，另有 {len(pending)} 项会交给独立仲裁。",
           "", "本次只复查历史意见。旧报告没有独立仲裁答复，未调用模型，未生成新分数。","",
           "| 编号 | 权重 | 初审 | 盲审 | 新规则处理 | 最低证据 |","|---|---:|---|---|---|---|"]
    rows=[]
    for item in task["items"]:
        k=item["id"]
        if k not in ids:
            continue
        outcome=None if k in pending else final[k]
        route="独立仲裁" if outcome is None else LABELS[outcome["status"]]+"。"+audit["resolution"][k]["reason"][0]
        lines.append(f"| {k} | {weights[k]:g} | {LABELS[first[k]['status']]} | {LABELS[blind[k]['status']]} | {route} | {item['最低证据']} |")
        rows.append({"item":item,"weight":weights[k],"initial":first[k],"independent":blind[k],"direct_result":outcome})
    out.mkdir(parents=True,exist_ok=True)
    dump(out/"disputes.json",{"mode":"routing-only","source":name,"before":original["automatic_score"],
         "evidence_standard":VERSION,"needs_arbitration":pending,"rows":rows})
    (out/"disputes.md").write_text("\n".join(lines)+"\n","utf8")
    return out/"disputes.md"


def replay(name,packet,validate):
    if not re.fullmatch(r"\d{8}T\d{12}Z",name):
        raise ReviewError("回放编号无效")
    source=REPORTS/name
    if source.resolve().parent!=REPORTS.resolve():
        raise ReviewError("回放来源超出报告目录")
    def load(file):
        return parse_json((source/file).read_text("utf8"))
    original=load("report.json")
    prior=load("evidence.json")
    cfg,_=contract()
    if (original["rubric"]!=cfg["version"]
            or load("signoff-template.json")["report_sha256"]!=digest(source/"report.json")
            or original["evidence_sha256"]!=digest(source/"evidence.json")):
        raise ReviewError("需使用同一契约下可核验的历史报告")
    weighted_source="scoring" in original
    data=check_bundle(select_snapshot(original["snapshot"]))
    def criteria(source):
        return [{k:v for k,v in item.items() if k!="满分"} for item in source["items"]]
    if (prior["snapshot"]!=original["snapshot"] or criteria(prior)!=criteria(data)
            or (not weighted_source and not all(item.get("满分")==1 for item in prior["items"]))
            or prior["constraints"]!=data["constraints"]
            or any(data["cards"].get(k)!=v for k,v in prior["cards"].items())):
        raise ReviewError("快照、验收条件或原有证据不一致，不能只比较计分规则")
    def finding(row):
        return {k:row[k] for k in ("status","why","refs","next_check") if k in row}
    first={r["id"]:finding(r["initial"]) for r in original["items"]}
    old={r["id"]:finding(r) for r in original["items"]}
    task=packet(data,"ABCDEFGH")
    modern=original.get("review_mode") in ("blind-v3","blind-v4")
    prior_pool=original.get("review_mode")=="blind-v3"
    validate(first,task,preliminary=modern)
    validate(old,task)
    blind=old
    if weighted_source:
        if original.get("review_mode") not in ("blind-v1","blind-v2","blind-v3","blind-v4") or original["scoring"]!=load("freeze.json").get("scoring"):
            raise ReviewError("历史盲审或权重版本不一致")
        blind=load("independent.json")
        validate(blind,packet(prior,"ABCDEFGH"),preliminary=modern)
        if "independent_sha256" in original and (
                digest(source/"independent.json")!=original["independent_sha256"]
                or any(row.get("independent")!=blind[row["id"]] for row in original["items"])):
            raise ReviewError("历史独立意见与报告不一致")
        if score(prior["items"],first,old,original["scoring"])[2]!=original["automatic_score"]:
            raise ReviewError("无法复算加权报告的原始得分")
    final,audit=reconcile(first,blind,task,legacy=not modern,prior_pool=prior_pool)
    weights=policy(data["items"],cfg["version"])
    out=REPORTS/"replays"/(name+"-"+weights["version"])
    keys=audit["needs_arbitration"]
    if modern or original.get("review_mode")=="blind-v2":
        frozen=load("freeze.json")
        if (original.get("evidence_standard")!=(VERSION if modern else "evidence-v1") or frozen.get("minimum")!=standards(data["items"])
                or not original.get("independent_sha256")):
            raise ReviewError("历史证据标准或盲审记录与当前版本不一致")
        if keys:
            record=read_record(source,keys,task,validate)
            if original.get("arbitration")!=record or original.get("arbitration_sha256")!=digest(source/"arbitration.json"):
                raise ReviewError("历史仲裁意见与报告不一致")
            final,audit=reconcile(first,blind,task,record["votes"],legacy=not modern,prior_pool=prior_pool)
        if modern and audit["supplement_candidates"]!=original["supplement_candidates"]:
            raise ReviewError("补证候选无法复算")
        if final!=old or audit["resolution"]!=original["resolution"] or bool(keys)!=bool(original.get("arbitration")):
            raise ReviewError("历史终审意见无法复算")
    elif keys:
        return diagnostic(out,name,original,task,first,blind,final,audit)
    validate(final,task)
    require_supported(final,task,legacy=not modern)
    rows,summary,weighted,counts=score(data["items"],first,final,weights)
    def equal(votes):
        return round(100*sum(r["status"]=="PASS" for r in votes.values())/
                     sum(r["status"]!="NOT_APPLICABLE" for r in votes.values()),2)
    if len(original["items"])!=100 or (not weighted_source and equal(old)!=original["automatic_score"]):
        raise ReviewError("原报告无法按等权公式复算")
    after=equal(final)
    note="离线规则回放，沿用旧版非盲审意见，未调用 DeepSeek。此文件不替代原报告或新版正式评审。"
    if weighted_source:
        note="离线回放已保存的专项和盲审原始意见。未调用 DeepSeek，不修改正式报告。"
        if "independent_sha256" not in original:
            note+="旧版未单独冻结盲审文件摘要，已核验原报告与证据摘要。"
    groups={g:totals([r for r in rows if r["id"].startswith(g)]) for g in GROUPS}
    result={"mode":"offline-replay","note":note,"source":name,"snapshot":data["snapshot"],
            "report_sha256":digest(source/"report.json"),"scoring":weights,
            "before":original["automatic_score"],"equal_after_checks":after,"weighted_after_checks":weighted,
            "breakdown":counts,"groups":groups,"totals":summary,"resolution":audit["resolution"],
            "new_evidence":{k:v for k,v in data["cards"].items() if k not in prior["cards"]},
            "rows":[{**r,"old_status":old[r["id"]]["status"]} for r in rows]}
    result["audit"]=audit
    result["model_status"]={k:{"initial":first[k]["status"],"review":blind[k]["status"]} for k in first}
    if weighted_source and (source/"calibration/independent.json").exists() and all((source/f"calibration/initial-{g}.json").is_file() for g in ("AF","BH","CD","EG")):
        meta=load("calibration.json")
        if meta["fixture_sha256"]!=digest(source/"calibration/synthetic.json"):
            raise ReviewError("合成校准证据摘要不一致")
        synthetic=packet(load("calibration/synthetic.json"),"ABCDEFGH")
        initial={}
        for group in ("AF","BH","CD","EG"):
            initial.update(load(f"calibration/initial-{group}.json"))
        review=load("calibration/independent.json")
        validate(initial,synthetic,preliminary=modern)
        validate(review,synthetic,preliminary=modern)
        corrected,diagnostics=reconcile(initial,review,synthetic,legacy=not modern,prior_pool=prior_pool)
        result["calibration_replay"]={k:{"initial":initial[k]["status"],"review":review[k]["status"],
                "local":corrected[k]["status"],"reason":v["reason"]} for k,v in diagnostics["resolution"].items()}
    out.mkdir(parents=True,exist_ok=True)
    dump(out/"comparison.json",result)
    lines=["# 计分规则变化对照","",note,"",
           f"[原报告](../../{name}/report.html) · {weights['version']} · [逐项数据](comparison.json)","",
           "| 回放步骤 | 百分制分数 | 与上一步差值 |","|---|---:|---:|"]
    before=original["automatic_score"]
    same_policy=score(data["items"],first,final,original["scoring"])[2] if weighted_source else after
    lines+=[f"| 原报告 | {before:g} | — |",
            f"| 保持原权重，仅重新核对证据 | {same_policy:g} | {same_policy-before:+.2f} |",
            f"| 使用当前权重 | {weighted:g} | {weighted-same_policy:+.2f} |","",
            "## 未得分项及本地处理项","","| 编号 | 验收要求 | 旧判定 | 回放判定 | 得分 / 权重 | 引用 |","|---|---|---|---|---:|---|"]
    for r in rows:
        k=r["id"]
        if r["status"]!="PASS" or k in audit["resolution"]:
            lines.append(f"| {k} | {r['评审要求']} | {LABELS[old[k]['status']]} | {LABELS[r['status']]} | {r['score']:g} / {r['weight']:g} | {', '.join(r['refs'])} |")
    lines+=["","## 分项统计","","| 维度 | 得分 | 满分 |","|---|---:|---:|"]
    for k,g in groups.items():
        lines.append(f"| {k} {GROUPS[k]} | {g['得分']:g} | {g['满分']:g} |")
    if weighted_source:
        lines+=["","## 双方判定与程序介入","","| 编号 | 初审 | 盲审 | 本地核对后 | 原因 |","|---|---|---|---|---|"]
        for k,v in audit["resolution"].items():
            lines.append(f"| {k} | {LABELS[first[k]['status']]} | {LABELS[blind[k]['status']]} | {LABELS[final[k]['status']]} | {' '.join(v['reason'])} |")
        if result.get("calibration_replay"):
            lines+=["","## 合成校准回放","","下列记录来自历史校准回答。回放不更改模型当时的命中数，不计入项目得分。",""]
            for k,v in result["calibration_replay"].items():
                lines.append(f"- {k} 初审{LABELS[v['initial']]}，盲审{LABELS[v['review']]}，本地核对后为{LABELS[v['local']]}。{' '.join(v['reason'])}")
    lines+=["","未通过和证据不足均不计入已得分。缺少材料不证明项目失败或虚构结果。权重为组内方案，尚未经教师确认。"]
    (out/"comparison.md").write_text("\n".join(lines)+"\n","utf8")
    return out/"comparison.md"
