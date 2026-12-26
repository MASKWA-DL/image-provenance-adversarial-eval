"""Arithmetic-only cross-check of published tables. No models, credentials or network."""
import csv
import sys
from pathlib import Path

BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent/"evaluation_agent/combined"))
from combine import HERE, evaluate, merge, percent, read, require, verify_standard

def table(name):
    with (BASE/name).open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))

def cases(name):
    rows=table(name)
    by_id={r["case"]:r for r in rows}
    require(len(rows)==len(by_id)==1025,f"{name}: query coverage")
    return by_id

def compare(first,repeat):
    require(first.keys()==repeat.keys(),"Different case IDs")
    fields=("level","registration","registered_id","watermark","top")
    fixed=0
    for key,row in first.items():
        other=repeat[key]
        for field in ("size","group","photo",*fields):
            require(row[field]==other[field],f"{key}: {field} differs")
        # Re-registering a publication can change its pixels and similarity score.
        if row["group"]!="P":
            fixed+=1
            require(float(row["cosine"])==float(other["cosine"]),f"{key}: cosine differs")
    require(fixed==900,"Unexpected number of fixed-file queries")
    print(f"Matched {len(first)} / {len(first)} cases, {fixed} fixed-input cosine scores")

def main():
    rules=read(HERE/"rules.json")
    require(verify_standard()==rules["baseline"],"Frozen configuration mismatch")
    weights=read(HERE.parent/"config/scoring.json")["weights"]
    items=[]
    for row in table("system.csv"):
        k=row["id"]
        w=weights[k]
        require(float(row["满分"])==w and float(row["得分"])==(w if row["status"]=="PASS" else 0),k)
        items.append(dict(id=k,评审要求=row["评审要求"],status=row["status"],满分=w,
                          score=float(row["得分"]),finding=""))
    require(len(items)==100 and set(weights)=={r["id"] for r in items},"Item coverage")
    t=dict(tau_b=0.9378374814987183,margin_b=0.01,tie_epsilon=1e-6,**rules["visual_target"])
    first,repeat=cases("cases.csv"),cases("repeat.csv")
    compare(first,repeat)
    for label,rows in (("Initial",first),("Repeat",repeat)):
        metrics=evaluate(list(rows.values()),t,rules)
        combined=merge(dict(items=items),metrics,rules)
        for key,m in metrics.items():
            print(label,key,m["count"],"/",m["total"])
        print(f"System {percent(items):.2f} / 100    Combined {percent(combined):.2f} / 100")
        require(percent(items)==87.5 and percent(combined)==85,"Published score differs")

if __name__=="__main__":
    main()
