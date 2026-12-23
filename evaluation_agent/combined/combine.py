"""Offline overlay for a frozen DeepSeek assessment and a verified photo run."""
import argparse
import csv
import json
import re
import sys
import subprocess
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
AGENT = HERE.parent
PHOTOS = AGENT.parent / "adversarial_tests/public_photos"
sys.path.insert(0, str(AGENT / "src"))
from course import verify_standard, verify_freeze, select_snapshot, stamp
from ds_evidence import digest, GROUPS, ROOT
from ds_audit import LABELS


def read(path):
    return json.loads(path.read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def folder(parent, name):
    require(re.fullmatch(r"\d{8}T\d{12}Z", name) and
            (parent / name).resolve().parent == parent.resolve(), "轮次编号无效")
    return parent / name


def baseline(path, rules):
    require(verify_standard() == rules["baseline"], "原评审标准与联合规则不匹配")
    doc = read(path / "report.json")
    frozen = read(path / "freeze.json")
    verify_freeze(select_snapshot(doc["snapshot"]), path, frozen)
    require(doc["standard_sha256"] == rules["baseline"] and doc["scoring"] == frozen["scoring"]
            and doc["provider"] == "DeepSeek" and doc["model"] == frozen["model"], "评审版本不符")
    require(digest(path / "report.json") == read(path / "signoff-template.json")["report_sha256"]
            and all(digest(path / (k+".json")) == doc[k+"_sha256"] for k in ("evidence","independent")),
            "评审报告或证据摘要变化")
    evidence = read(path / "evidence.json")
    weights = frozen["scoring"]["weights"]
    require(len(doc["items"]) == len(weights) == 100 and
            {r["id"] for r in doc["items"]} == set(weights), "原量表缺项或重复")
    for row in doc["items"]:
        key, status = row["id"], row["status"]
        w = weights[key]
        require(status in LABELS and row["weight"] == w and
                row["满分"] == (0 if status=="NOT_APPLICABLE" else w) and
                row["score"] == (w if status=="PASS" else 0), key+" 原分值异常")
        if key in ("C11","C12"):
            require(status in ("PASS","FAIL") and status.lower()==evidence["constraints"][key]["outcome"],
                    key+" 与历史核验不一致")
    require(percent(doc["items"]) == doc["automatic_score"], "原分数无法复算")
    return doc, frozen, evidence


def validated_rows(run, frozen, evidence, rules):
    for name, sha in rules["public_files"].items():
        require(digest(PHOTOS / name) == sha, name+" 已变化")
    env = read(run/"environment.json")
    t = env["thresholds"]
    sources = {p:h for p,h in frozen["manifest"]["target"].items()
               if p.startswith("platform_app/") or p=="verify_evidence.py"}
    cfg = "thresholds/platform-thresholds.json"
    sources[cfg] = digest(ROOT/cfg)
    require(env["sources"] == sources and env["start"] == run.name and
            env["runner"] == rules["public_files"]["experiment.py"] and
            env["plan"] == rules["public_files"]["data/plan.json"] and
            len(env["feature"])==64 and env["feature"] in evidence["cards"]["RUN_device"]["text"],
            "图库实测与原评审的目标版本、模型或题库不一致")
    require(t["frozen"] and t["tau_local"] is None and
            all(t[k] == v for k,v in read(ROOT/cfg).items()) and
            all(t[k]==v for k,v in rules["visual_target"].items()), "冻结工作点不一致")
    subprocess.run([sys.executable, "-B", "-X", "utf8", str(PHOTOS/"verify.py"), run.name],
                   check=True, stdout=subprocess.DEVNULL)
    with (run/"cases.csv").open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f)), t


def evaluate(rows, t, rules):
    size = rules["gallery_size"]
    groups = rules["positive_conditions"]
    pos = {f"G{i:03}":{} for i in range(1,size+1)}
    negatives = {f"N{i:03}" for i in range(1,rules["unregistered"]+1)}
    neg = {}
    for r in rows:
        g,k = r["group"],r["photo"]
        if int(r["size"])!=size or g not in [*groups,"N"]:
            continue
        require(r["case"]==f"{size:03}-{g}-{k}", "编号与查询不一致")
        # Use the raw visual decision boundary, never an inferred ownership label.
        strong = (float(r["cosine"])>=t["tau_b"] and float(r["margin"])>t["tie_epsilon"]
                  and float(r["margin"])>=t["margin_b"])
        if g=="N":
            require(k in negatives and k not in neg and not r["expected_id"], "负例编号重复或真值不符")
            neg[k]=(strong,r)
        else:
            require(k in pos and g not in pos[k] and r["expected_id"]==k, "正例编号重复或真值不符")
            pos[k][g]=(strong and r["top"]==k, r)
    require(neg.keys()==negatives and all(set(obs)==set(groups) for obs in pos.values()),"计分样本不完整")
    missed = {k:[r["case"] for ok,r in obs.values() if not ok] for k,obs in pos.items()}
    missed = {k:v for k,v in missed.items() if v}
    alerts = [r["case"] for strong,r in neg.values() if strong]
    return {
        "C11":dict(count=size-len(missed), total=size, passed=size-len(missed)>=size*t["beta"],
                   misses=missed, hits={g:sum(v[g][0] for v in pos.values()) for g in groups},
                   ranked={g:sum(v[g][1]["top"]==k and float(v[g][1]["margin"])>t["tie_epsilon"]
                                 for k,v in pos.items()) for g in groups}),
        "C12":dict(count=len(alerts), total=len(neg), passed=len(alerts)<=len(neg)*t["alpha"],
                   alerts=alerts, registered=[r["case"] for _,r in neg.values() if r["level"]=="A"])
    }


def percent(items):
    total=sum(r["满分"] for r in items)
    return float((Decimal(str(sum(r["score"] for r in items)))*100/Decimal(str(total)))
                 .quantize(Decimal(".01"),rounding=ROUND_HALF_UP))


def merge(doc, metrics, rules):
    h=rules["historical_fraction"]
    require(h==0.5 and set(metrics)=={"C11","C12"}, "联合规则不符")
    items=[]
    for r in doc["items"]:
        k=r["id"]
        item=dict(id=k, requirement=r["评审要求"], status=LABELS[r["status"]], 满分=r["满分"],
                  score=r["score"], basis=r["finding"])
        if k in metrics:
            m=metrics[k]
            require(item["满分"]==5, "效果项权重与规则不符")
            historical=r["score"]*h
            current=item["满分"]*(1-h)*int(m["passed"])
            name="同源图四种输入均正确且达到强相似" if k=="C11" else "未登记图达到强视觉门槛"
            item.update(requirement=name, history_points=historical, public_points=current,
                        score=historical+current, status="分项计分",
                        basis=f"历史 {historical:g}/2.5，公开照片 {current:g}/2.5。"+r["finding"])
        items.append(item)
    return items


def render(d):
    a,b=d["metrics"]["C11"],d["metrics"]["C12"]
    base=f"../../../reports/{d['review']}/report.html"
    root=f"../../../../adversarial_tests/public_photos/runs/{d['experiment']}"
    def cases(ids):
        return "　".join(f'<a href="{root}/records/{x}.json">{x}</a>' for x in ids) or "无"
    def table(head,rows):
        def cells(tag,vs):
            return "<tr>"+"".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in vs)+"</tr>"
        return "<table><thead>"+cells("th",head)+"</thead><tbody>"+''.join(cells('td',row) for row in rows)+"</tbody></table>"
    details={r["id"]:r for r in d["items"]}
    both=[(k,name,f'{details[k]["history_points"]:g} / 2.5',stat,
           f'{details[k]["public_points"]:g} / 2.5',f'{details[k]["score"]:g} / 5')
          for k,name,stat in [("C11","同源图强匹配",f'{a["count"]}/{a["total"]}，目标 ≥ 90%'),
                              ("C12","非登记图强匹配",f'{b["count"]}/{b["total"]}，目标 0%')]]
    by_group=[]
    for k,name in GROUPS.items():
        group=[r for r in d["items"] if r["id"].startswith(k)]
        by_group.append((k,name,sum(r["score"] for r in group),sum(r["满分"] for r in group)))
    allrows=[(k,r["requirement"],r["status"],f'{r["score"]:g} / {r["满分"]:g}',r["basis"])
             for k,r in details.items()]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>图像溯源联合评价</title><style>
body{{max-width:990px;margin:36px auto;padding:0 20px;color:#16334a;font:16px/1.65 system-ui,"Microsoft YaHei"}}
h1,h2{{line-height:1.3}} h2{{margin-top:32px}}strong,a,summary{{color:#056960}}b{{font-size:36px}}
table{{width:100%;border-collapse:collapse;font-size:15px}}th,td{{padding:8px;text-align:left;border-bottom:1px solid #d6e3e5;overflow-wrap:anywhere}}
th{{background:#e7f3ef}}tr{{break-inside:avoid}}summary{{cursor:pointer;margin:16px 0}}small{{color:#51697a}}
</style><main><small>组内试评　combined-v1　E3 受控对抗</small>
<h1>图像溯源系统联合评价</h1><b>{d["score"]:.2f} / 100</b>
<p>对抗只考察视觉检索与强相似判定。原有 98 项保留，C11 和 C12 各自的 5 分由原历史测试和公开照片测试均分。原报告仍可独立复核。</p>
{table(["编号","考察点","历史得分","公开实测","实测得分","合计"],both)}
<p>原冻结报告 {d["base_score"]:g} 分，替换两项后的变化为 {d["score"]-d["base_score"]:+g} 分。原 C12 已失去的分值不再另扣。两套样本分别计算，不合并分母。</p>
<h2>同源图片是否还能达到强相似</h2>
{table(["输入","唯一首位正确","同时达到强相似"],[(name,a["ranked"][g],a["hits"][g]) for g,name in zip("OJSC",["原始照片","JPEG 85","缩至 75%","中心裁剪"])])}
<p>每种输入各 100 张。以原图为单位，四种输入全部达标才算一组通过。同一作品有多次失配也只计一组。检索首位正确与分数过线分别记录。</p>
<details><summary>未达标的 {len(a["misses"])} 组及对应报告</summary>{cases([i for v in a["misses"].values() for i in v])}</details>
<h2>相似的未登记图片会不会达到强相似</h2>
<p>200 张同类别未登记照片中，{b["count"]} 张达到视觉门槛，{len(b["registered"])} 张得到 A 级。强相似不能证明同源。视觉分数过线只用于评价算法的区分能力，不据此认定错误登记、软件缺陷或虚构结果。</p>
<p>达到门槛的记录　{cases(b["alerts"])}</p>
<h2>八个维度的分值</h2>{table(["维度","评价内容","得分","适用满分"],by_group)}
<details><summary>展开全部 100 项及原评审理由</summary>{table(["编号","要求","状态","分数","计分依据"],allrows)}</details>
<h2>使用范围</h2>
<p>本次使用已有 DeepSeek 评审和已留存的检测报告，离线复算。原评审校准 {d["calibration"]}。分配方案在看到实测结果后制定，未获教师确认。90% 和 0% 来自项目历史目标，迁移到公开照片是本组试评选择。单一花卉题材且可能有摄影师重叠，不能外推总体表现。</p>
<p><a href="{base}">原评审</a>　<a href="{root}/cases.csv">逐例表</a>　<a href="result.json">联合数据</a>　<a href="../../README.md">计分规则与复跑说明</a></p>
<small>评审 {d["review"]}　照片测试 {d["experiment"]}</small></main></html>"""


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--report")
    parser.add_argument("--run")
    args=parser.parse_args()
    rules=read(HERE/"rules.json")
    reports=AGENT/"reports"
    path=folder(reports,args.report or (reports/"latest.txt").read_text("ascii").strip())
    runs=PHOTOS/"runs"
    run=folder(runs,args.run or max(p.name for p in runs.iterdir() if p.is_dir() and (p/"finished.json").is_file()))
    doc, frozen, evidence=baseline(path,rules)
    rows,t=validated_rows(run,frozen,evidence,rules)
    metrics=evaluate(rows,t,rules)
    items=merge(doc,metrics,rules)
    cal=doc["calibration"]
    result=dict(version=rules["version"],review=path.name,snapshot=doc["snapshot"],experiment=run.name,
                base_score=doc["automatic_score"],score=percent(items),metrics=metrics,items=items,
                calibration=f'{cal["correct"]}/{cal["total"]}，'+("通过" if cal["passed"] else "有警告"),
                rules=rules,thresholds=t,hashes={str(p.relative_to(AGENT.parent).as_posix()):digest(p) for p in
                    [path/"report.json",run/"cases.csv",run/"environment.json",run/"public.hex",HERE/"rules.json",HERE/"combine.py"]})
    html=render(result)
    out=HERE/"reports"/stamp()
    out.mkdir(parents=True)
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False),"utf8")
    (out/"index.html").write_text(html,"utf8")
    (HERE/"latest.txt").write_text(out.name,"ascii")
    print(f'联合试评 {result["score"]:.2f} / 100')
    print(out/"index.html")


if __name__=="__main__":
    main()
