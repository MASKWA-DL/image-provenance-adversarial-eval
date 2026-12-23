"""Fixed-input three-run comparison. No voting across runs or synthetic replacement grades."""
import statistics
from ds_api import OutputError, ReviewError, parse_json
from ds_evidence import digest, dump, GROUPS
from ds_audit import LABELS
from course import stamp, check_bundle, verify_standard, contract
from experience import previous, plan


def summary(reports):
    if not reports:
        raise ReviewError("无有效报告可统计")
    rows=[{x["id"]:x for x in r["items"]} for r in reports]
    if any(len(t)!=100 or t.keys()!=rows[0].keys() for t in rows):
        raise ReviewError("复测量表编号不一致")
    grades=[r["automatic_score"] for r in reports]
    result={"count":len(reports),"scores":grades,"average":statistics.mean(grades),
            "range":max(grades)-min(grades),"sd":statistics.pstdev(grades)}
    result["groups"]={}
    for k in GROUPS:
        points=[r["groups"][k]["得分"] for r in reports]
        result["groups"][k]={"scores":points,"sd":statistics.pstdev(points)}
    for stage in ("initial","independent","final"):
        varying={}
        for k in rows[0]:
            votes=[(t[k] if stage=="final" else t[k][stage])["status"] for t in rows]
            if len(set(votes))>1:
                varying[k]=votes
        result[stage]={"unanimous":100-len(varying),"varying":varying}
    result["meets_target"]=(len(reports)==3 and result["range"]<=2 and result["final"]["unanimous"]>=95)
    return result


def report(batch,attempts,results):
    complete=[r["name"] for r in attempts if r["ok"]]
    info=summary(results) if len(results)>=2 else None
    dump(batch/"results.json",{"runs":attempts,"statistics":info})
    lines=["# 固定标准复测","",
           "每轮独立校准和打分，使用相同的项目快照、评分标准及核查提醒。轮内新增经验单独保存，不改变本批任何一轮的提示。",
           "","|轮次|报告|分数|初审与盲审分歧|重点校准|回查命中|仲裁校准|生成次数|",
           "|---|---|---:|---:|---:|---:|---:|---:|"]
    i=0
    for n,entry in enumerate(attempts,1):
        path="../../"+entry["name"]+"/"
        if not entry["ok"]:
            lines.append(f"|{n}|[中断记录]({path}interruption.json)|未出分|—|—|—|—|—|{entry['calls']}|")
            continue
        r=results[i]
        i+=1
        c=r["calibration"]
        rechecked=f"{c['rechecked']-c['regression_count']}/{c['rechecked']}" if c["rechecked"] else "未完成"
        lines.append(f"|{n}|[原始报告]({path}report.html)|{r['automatic_score']:g}|{len(r['disagreements'])}|"
                     f"[{c['correct']}/30]({path}calibration.md)|{rechecked}|{c['arbiter']['correct']}/6|{entry['calls']}|")
    lines+=["",f"生成共 {sum(a['calls'] for a in attempts)} 次，接口共记录 {sum(a['tokens'] for a in attempts):,} tokens。"]
    if info:
        lines+=["",f"有效报告 {len(complete)} 份。均分 {info['average']:.2f}，极差 {info['range']:g}，总体标准差 {info['sd']:.3f}。",
                "",f"逐项状态在全部有效轮次中一致的数量为初审 {info['initial']['unanimous']}/100，盲审 {info['independent']['unanimous']}/100，终审 {info['final']['unanimous']}/100。",
                "", "三轮完整、极差不超过 2 分且终审一致率至少 95% 为本批观察目标。"+
                ("本批达到目标。" if info["meets_target"] else "本批未达到目标。"),
                "","## 各维度得分","","|维度|各有效轮次得分（按顺序）|总体标准差|","|---|---|---:|"]
        for k,g in info["groups"].items():
            lines.append(f"|{k} {GROUPS[k]}|{' / '.join(format(v,'g') for v in g['scores'])}|{g['sd']:.3f}|")
        lines+=["","## 发生过变化的项目","","|编号|验收条件|权重|初审|盲审|终审|","|---|---|---:|---|---|---|"]
        for item in results[0]["items"]:
            k=item["id"]
            if any(k in info[s]["varying"] for s in ("initial","independent","final")):
                def describe(s):
                    votes=info[s]["varying"].get(k)
                    return " → ".join(LABELS[v] for v in votes) if votes else "一致"
                lines.append(f"|{k}|{item['评审要求']}|{item['weight']:g}|{describe('initial')}|{describe('independent')}|{describe('final')}|")
        if not info["final"]["varying"]:
            lines+=["","所有有效轮次的终审状态一致。"]
    lines+=["","统计仅描述同一快照下的重复性。均分用于观察波动，不覆盖单轮分数。高一致率不能排除共同误判。"]
    (batch/"summary.md").write_text("\n".join(lines)+"\n","utf8")


def run_three(key,folder,data,root,run_once):
    lock=verify_standard()
    batch=root/"stability"/stamp()
    batch.mkdir(parents=True)
    history=previous(root,contract()[0]["version"])
    frozen=plan(history)
    dump(batch/"plan.json",{"snapshot":folder.name,"lock_sha256":lock,"runs":3,
        "range_limit":2,"agreement_min":95,"max_generations":36,"coaching":frozen})
    print("固定标准三轮复测",batch,flush=True)
    results=[]
    attempts=[]
    baseline=None
    for n in range(1,4):
        if verify_standard()!=lock or check_bundle(folder)!=data:
            raise ReviewError("复测期间快照或标准变更")
        out=root/stamp()
        print(f"开始第 {n}/3 轮",flush=True)
        try:
            run_once(key,folder,data,out,fixed_history=history)
        except OutputError as exc:
            print("本轮输出无效，保留错误，不补造分数。",exc,flush=True)
        def read(name):
            return parse_json((out/name).read_text("utf8"))
        calls=read("calls.json")
        ok=(out/"report.json").exists()
        entry={"name":out.name,"ok":ok,"calls":calls["attempts"],
               "tokens":sum((x.get("usage") or {}).get("total_tokens",0) for x in calls["calls"])}
        attempts.append(entry)
        if ok:
            signature=[digest(out/file) for file in ("freeze.json","evidence.json","calibration/synthetic.json")]
            experience=read("experience.json")
            if baseline is None:
                baseline=signature
            if (baseline!=signature or verify_standard()!=lock or experience["calibration"]!=frozen
                    or experience["project"]!=frozen or digest(out/"report.json")!=read("signoff-template.json")["report_sha256"]):
                raise ReviewError("轮间输入、提醒或报告摘要不一致")
            entry["input_sha256"]=signature
            results.append(read("report.json"))
        report(batch,attempts,results)
    (batch.parent/"latest.txt").write_text(batch.name,"ascii")
    print(batch/"summary.md",flush=True)
    return 0 if len(results)==3 else 1
