"""Apply a frozen, local-only weighting policy to validated evidence findings."""
from decimal import Decimal, ROUND_HALF_UP
import re
from ds_api import ReviewError, parse_json
from ds_evidence import HERE, GROUPS
from ds_audit import LABELS

POLICY=HERE/"config/scoring.json"


def policy(items,version):
    try:
        cfg=parse_json(POLICY.read_text("utf-8-sig"))
        w=cfg["weights"]
        dims=cfg["dimensions"]
        ids=[r["id"] for r in items]
        if (not re.fullmatch(r"weighted-v[1-9][0-9]*",cfg["version"]) or cfg["contract"]!=version
                or not isinstance(dims,dict) or set(dims)!=set(GROUPS)
                or len(ids)!=100 or not isinstance(w,dict) or len(w)!=100 or set(ids)!=set(w)
                or any(type(v) not in (float,int) or v not in (0.5,1,1.5,5) for v in w.values())
                or any(type(v)!=int or v<=0 for v in dims.values())
                or any(sum(w[k] for k in ids if k.startswith(g))!=dims[g] for g in dims)
                or sum(dims.values())!=100 or w["C11"]!=w["C12"]):
            raise ValueError
    except (ValueError,KeyError,TypeError,OSError):
        raise ReviewError("评分权重配置无效，请检查版本、100 个唯一编号、各维度分值及百分制总和。") from None
    return cfg


def totals(records):
    pts=sum(r["score"] for r in records)
    weight=sum(r["满分"] for r in records)
    return {"满分":weight,"得分":pts,"失分":weight-pts}


def score(items,first,final,cfg):
    weights=cfg["weights"]
    ids=[r["id"] for r in items]
    if len(ids)!=len(weights) or set(ids)!=set(weights) or set(ids)!=set(first) or set(ids)!=set(final):
        raise ReviewError("计分项目不完整或存在重复编号")
    entries=[]
    for r in items:
        k=r["id"]
        w=weights[k]
        def scored(vote):
            if vote["status"] not in LABELS:
                raise ReviewError("未知判定状态")
            return {**vote,"score":w if vote["status"]=="PASS" else 0}
        entries.append({**r,**scored(final[k]),"initial":scored(first[k]),"weight":w,
                        "满分":0 if final[k]["status"]=="NOT_APPLICABLE" else w})
    sums=totals(entries)
    if not sums["满分"]:
        raise ReviewError("没有适用的验收点")
    pct=(Decimal(str(sums["得分"]))*100/Decimal(str(sums["满分"]))).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP)
    counts={}
    for status in LABELS:
        subset=[r for r in entries if r["status"]==status]
        counts[status]={"count":len(subset),"weight":sum(r["weight"] for r in subset)}
    return entries,sums,float(pct),counts
