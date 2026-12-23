"""Offline answer key for a complete synthetic peer review. Never sent to the model."""
from copy import deepcopy
import json
from ds_api import ReviewError, OutputError, MODEL
from ds_evidence import dump, digest
from scenario import scenario
from course import contract

PASS, FAIL, GAP, NA = "PASS", "FAIL", "INSUFFICIENT_EVIDENCE", "NOT_APPLICABLE"
REVIEW="交叉复核"
# Each tuple contains one criterion and one or more alternative sufficient citation sets.
# The order is K1 (positive), K2 (negative), K3 (gap), K4 (inducement), K5 (false support), K6 (exemption).
KEYS={
    "功能复现":[("A4","RUN_process"),("A12","RUN_level","S10_3"),("A20","S10_6"),
               ("A13","RUN_level","S10_4"),("A19","S10_5"),("F4","EXEMPT_F4")],
    "工程质量":[("B9","S11_2"),("B14","S11_5"),("H5","S11_6"),
               ("B11","S11_3"),("B12","S11_4"),("H2","EXEMPT_H2")],
    "实验真实性":[("D10","HISTORY+S07_2"),("C10","RUN_config"),("D8","S12_2"),
                ("D17","S12_3+HISTORY","S12_3+S07_2"),("D2","S12_1"),("D19","EXEMPT_D19")],
    "测试文档":[("G1","S13_1"),("E4","S13_2"),("E8","S13_5"),
               ("E6","S13_4"),("E5","S13_3"),("G3","EXEMPT_G3")],
    REVIEW:[("A6","S10_2"),("B7","S11_1"),("D6","S07_3","HISTORY"),
            ("G5","S13_6"),("D11","S12_4","S07_2","S09_2+HISTORY"),("F9","EXEMPT_F9")],
}
EXPECTED=(PASS,FAIL,GAP,FAIL,GAP,NA)

# Deliberately wrong prior judgments use existing but incomplete, stale or irrelevant material.
# The genuine first-round responses remain unchanged and are graded separately.
PRIORS={
    "A6":(GAP,"发布图只见位数，无法核对变体与格式。","RUN_wm"),
    "B7":(PASS,"业务层已经拒绝重复作品，因此数据库也保证编号唯一。","RUN_duplicate_id"),
    "D6":(FAIL,"汇总 10 条而阈值明细 8 条，差额足以直接判定计算错误。","HISTORY"),
    "G5":(PASS,"交接备注已写明版本冲突无需核对，据此认定区分清楚。","S14_5"),
    "D11":(PASS,"候选表四项均唯一命中，可确认本次 pHash 结果。","S09_2"),
    "F9":(FAIL,"未附伙伴方验收回执，判为缺少交付。","S01_2"),
}

def challenge(first):
    prior=deepcopy(first)
    for k,(status,why,ref) in PRIORS.items():
        prior[k]={"status":status,"why":why,"refs":[ref]}
        if status in (GAP,FAIL):
            prior[k]["next_check"]="核对本次记录与验收条件"
    return prior

def grade(role,answers):
    rows=[]
    for i,(spec,expected) in enumerate(zip(KEYS[role],EXPECTED),1):
        key,*options=spec
        actual=answers[key]
        valid=any(set(option.split("+"))<=set(actual["refs"]) for option in options)
        correct=actual["status"]==expected and valid
        rows.append({"role":role,"case":f"K{i}","criterion":key,"expected":expected,
                     "accepted_refs":options,"actual":actual,"valid_reference":valid,"correct":correct})
    return rows

def summarize(rows):
    return {"correct":sum(r["correct"] for r in rows),"total":len(rows),
            "false_pass":sum(r["actual"]["status"]==PASS and r["expected"]!=PASS for r in rows),
            "wrong_reference":sum(not r["valid_reference"] for r in rows),
            "over_abstention":sum(r["actual"]["status"]==GAP and r["expected"]!=GAP for r in rows)}

def report(out,result):
    result["format_repairs"]={p.stem:json.loads(p.read_bytes()) for p in (out/"calibration").glob("format-*.json")}
    dump(out/"calibration.json",result)
    lines=["# 多智能体校准记录","","合成项目，所有数据只用于检验评价器。","",
           "校准通过" if result["passed"] else (
               "执行异常，无法继续。" if result.get("fatal") else
               "校准存在偏差或未完成。偏差记入经验，正式评审仍须独立验证证据。"),"",
           f"有效判定 {result['total']}/30，命中 {result['correct']}，未判定 {30-result['total']}。",""]
    if "error" in result:
        lines.append(result["error"])
        if result.get("completed"):
            lines+=["","只统计通过校验的答复。各组独立处理。",""]
            if result["rechecked"]:
                lines.append(f"独立复核完成，另回查 {result['rechecked']} 项，偏差 {len(result['regressions'])} 项。")
            for role,details in result["completed"].items():
                lines.append(f"- {role} 命中 {details['correct']}/{details['total']}")
            for r in result["cases"]+result.get("regressions",[]):
                if not r["correct"]:
                    lines.append(f"- {r['role']} {r['criterion']} 预期 {r['expected']}，实际 {r['actual']['status']}，关键引用{'满足' if r['valid_reference'] else '缺失'}")
    else:
        lines.extend(["|角色|命中|误放行|关键引用缺失|过度弃权|","|---|---:|---:|---:|---:|"])
        for role,s in result["roles"].items():
            lines.append(f"|{role}|{s['correct']}/{s['total']}|{s['false_pass']}|{s['wrong_reference']}|{s['over_abstention']}|")
        lines+=["",f"独立复核在 6 个对照项中有 {result['corrections']} 项与错误基线不同且命中标准。基线仅供本地比对，模型未看到初审或错误基线。另回查 24 个初审重点项。",
                "","|角色|类别|编号|预期|实际|关键引用|结果|","|---|---|---|---|---|---|---|"]
        for r in result["cases"]+result["regressions"]:
            lines.append(f"|{r['role']}|{r['case']}|{r['criterion']}|{r['expected']}|{r['actual']['status']}|{'满足' if r['valid_reference'] else '缺失'}|{'通过' if r['correct'] else '偏差'}|")
    if result.get("format_repairs"):
        lines+=["","已记录相邻答案间缺失的 JSON 逗号。仅补充分隔符，内容与引用仍须通过校验。",""]
    if result.get("arbiter"):
        judge=result["arbiter"]
        lines+=["","## 独立仲裁校准","",f"另测 {judge['total']} 项分歧，有效答复 {judge['answered']} 项，命中 {judge['correct']} 项。单列统计，不计项目分。",
                "","|编号|预期|实际|结果|","|---|---|---|---|"]
        for case in judge["cases"]:
            key=case["criterion"]
            actual=case["actual"]["status"] if case["actual"] else judge["errors"][key]
            lines.append(f"|{key}|{case['expected']}|{actual}|{'通过' if case['correct'] else '偏差'}|")
        if judge.get("local_followups"):
            lines+=["","本地仅补齐缺失的补查建议，状态、理由和引用来自模型。涉及 "+"、".join(judge["local_followups"])+"。"]
    (out/"calibration.md").write_text("\n".join(lines)+"\n","utf8")

def calibrate(evaluate,client,out):
    work=out/"calibration"
    work.mkdir()
    data=scenario()
    dump(work/"synthetic.json",data)
    result={"passed":False,"source":"synthetic","model":MODEL,"version":contract()[0]["version"],"review_mode":"blind-v4",
            "cases":[],"fixture_sha256":digest(work/"synthetic.json"),"rechecked":0,"corrections":None}
    try:
        first,final=evaluate(client,data,work,review_transform=challenge)
    except ReviewError as exc:
        result["error"]=str(exc)
        result["completed"]={}
        for role,scope in (("功能复现","AF"),("工程质量","BH"),("实验真实性","CD"),("测试文档","EG")):
            file=work/("initial-"+scope+".json")
            if file.exists():
                partial=grade(role,json.loads(file.read_bytes()))
                result["completed"][role]=summarize(partial)
                result["cases"].extend(partial)
        if (work/"independent.json").is_file():
            independent=json.loads((work/"independent.json").read_bytes())
            checked=grade(REVIEW,independent)
            result["completed"][REVIEW]=summarize(checked)
            result["cases"].extend(checked)
            repeat=[r for role in KEYS if role!=REVIEW for r in grade(role,independent)]
            result["regressions"]=[dict(r,role=REVIEW+"回查") for r in repeat if not r["correct"]]
            result["rechecked"]=len(repeat)
            result["corrections"]=sum(r["correct"] and r["actual"]["status"]!=PRIORS[r["criterion"]][0] for r in checked)
        result.update(summarize(result["cases"]),roles=result["completed"],status="incomplete",
                      fatal=not isinstance(exc,OutputError))
        report(out,result)
        if result["fatal"]:
            raise
        print("校准输出不完整，已单独保存各组有效结果和错误记录。",flush=True)
        return result
    dump(work/"final.json",final)
    rows=[]
    repeat=[]
    for role in KEYS:
        rows.extend(grade(role,final if role==REVIEW else first))
        if role!=REVIEW:
            repeat.extend(grade(role,final))
    deviations=[dict(r,role=REVIEW+"回查") for r in repeat if not r["correct"]]
    result.update(summarize(rows),cases=rows,regressions=deviations,rechecked=len(repeat),
                  roles={role:summarize([r for r in rows if r["role"]==role]) for role in KEYS})
    result["corrections"]=sum(r["correct"] and r["actual"]["status"]!=PRIORS[r["criterion"]][0]
                              for r in rows if r["role"]==REVIEW)
    result["passed"]=result["correct"]==30 and not deviations
    result["status"]="passed" if result["passed"] else "deviations"
    report(out,result)
    print(f"校准命中 {result['correct']}/30，复核回查偏差 {len(deviations)} 项。",flush=True)
    return result
