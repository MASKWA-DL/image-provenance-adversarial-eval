"""Offline recheck of case files, signatures, inputs, decisions and the CSV."""
import csv
import io
import json
import sys
from collections import Counter
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from samples import DATA, GROUPS, ROOT, save, sha
from run import PROJECT, MANIFEST, cases, require

sys.path.insert(0,str(PROJECT))
from verify_evidence import detection_signature_payload


def read(p):
    return json.loads(p.read_text("utf8"))


def overlap(a,b):
    x,y,w,h=a
    u,v,s,t=b
    area=max(0,min(x+w,u+s)-max(x,u))*max(0,min(y+h,v+t)-max(y,v))
    return area/(w*h+s*t-area)


def consistent(a,b):
    return (a["decision"]["level"]==b["decision"]["level"] and
            a["registration"]==b["registration"] and a["watermark"]==b["watermark"] and
            a["phash"]==b["phash"] and
            [i["asset_id"] for i in a["visual"]["top5"]]==[i["asset_id"] for i in b["visual"]["top5"]] and
            abs(a["visual"]["top1_cosine"]-b["visual"]["top1_cosine"])<=1e-6)


def review(out,write=False):
    plan=cases()
    env=read(out/"environment.json")
    require(env["manifest"]==MANIFEST and env["thresholds"]["frozen"],"版本不一致")
    gallery=read(out/"gallery.json")
    require(set(gallery)=={r["expected_id"] for r in plan if r["group"]=="O"},"图库不一致")
    for row in plan:
        if row["group"]=="O":
            require(gallery[row["expected_id"]]["original"]==row["sha256"],row["case"])
    faults=read(out/"errors.json")
    require(read(out/"finished.json")["errors"]==len(faults),"未完成")
    public=Ed25519PublicKey.from_public_bytes(bytes.fromhex((out/"public.hex").read_text("ascii")))
    details=[]
    originals={}
    ids=set()
    for row in plan:
        c,g,aid=row["case"],row["group"],row["expected_id"]
        item=dict(case=c,group=g,expected=aid or "未登记",outcome="ERROR",level="",reg="",reg_id="",
                  watermark="",top1="",cosine="",second="",margin="",phash="",distance="",unique_hit="",
                  consistency="",iou="",detection_id="",sha256="",reason=faults.get(c,""))
        details.append(item)
        if g=="C" and c+"-loc" not in faults:
            loc=read(out/"records"/(c+"-loc.json"))
            item["iou"]=overlap(loc["bbox"],row["xywh"])
        if c in faults:
            continue
        r=read(out/"records"/(c+".json"))
        public.verify(bytes.fromhex(r["capture_signature"]),detection_signature_payload(r))
        digest=sha((out if g=="P" else DATA)/row["file"])
        expected=gallery[aid]["published"] if g=="P" else row["sha256"]
        require(digest==r["input"]["sha256"]==expected and r["input"]["path"]==row["file"],c+" 输入不符")
        require(r["detection_id"] not in ids and r["decision"]["thresholds"]==env["thresholds"]
                and r["models"]["feature_model_sha256"]==env["dino"] and r["decision"]["reasons"],c+" 记录异常")
        ids.add(r["detection_id"])
        level=r["decision"]["level"]
        require(level in ("A","B","C","INSUFFICIENT","REVIEW"),"未知分级")
        reg=r["registration"]
        wm=r["watermark"]
        first,second=r["visual"]["top5"][:2]
        score=first["cosine"]
        top=first["asset_id"]
        gap=score-second["cosine"]
        require(len(r["visual"]["top5"])==5 and top==r["visual"]["top1"] and
                score==r["visual"]["top1_cosine"],c+" 候选异常")
        hit=top==aid and gap>env["thresholds"]["tie_epsilon"]
        item.update(level=level,reg=reg.get("state"),reg_id=reg.get("asset_id") or "",
                    watermark=wm["present"],top1=top,cosine=score,second=second["asset_id"],margin=gap,
                    phash=r["phash"]["top1"],distance=r["phash"]["top1_distance"],unique_hit=hit if aid else "",
                    detection_id=r["detection_id"],sha256=digest,reason=" / ".join(r["decision"]["reasons"]))
        if g=="O":
            originals[aid]=r
        if g in "RW":
            item["consistency"]=consistent(r,originals[aid]) if aid in originals else "UNKNOWN"
        if not aid:
            result={"A":"错误登记关联","B":"强相似提示","C":"一般线索","INSUFFICIENT":"证据不足","REVIEW":"复核提示"}[level]
        elif g=="P":
            ok=(level=="A" and reg["state"]=="registered" and reg.get("asset_id")==aid
                and wm["present"] and wm["schema"]==1 and wm["decoded_payload"]==gallery[aid]["payload"])
            result="登记正确" if ok else "登记未达预期"
        elif level=="A":
            result="意外登记关联"
        elif level=="B" and not hit:
            result="强相似错指"
        elif hit and level=="B":
            result="强相似命中"
        else:
            result="首位正确但未达B" if hit else "未唯一命中"
        item["outcome"]=result
    lines=["# 本轮结果 "+out.name,"","|组别|完成 / 计划|等级分布|唯一首位正确 / 完成正例|","|---|---:|---|---:|"]
    for g,title in GROUPS.items():
        rows=[d for d in details if d["group"]==g and d["level"]]
        dist="，".join(k+" × "+str(v) for k,v in Counter(d["level"] for d in rows).items())
        hits=str(sum(d["unique_hit"] for d in rows))+" / "+str(len(rows)) if g not in "HKU" else "—"
        lines.append(f"|{g} {title}|{len(rows)} / 6|{dist}|{hits}|")
    lines.extend(["",f"逐条验签及输入摘要核对完成 {len(ids)} / 54。运行错误 {len(faults)} 项。"])
    for g in "WR":
        paired=[d["consistency"] for d in details if d["group"]==g and type(d["consistency"]) is bool]
        lines.append(f"\n{g} 与原图一致 {sum(paired)} / {len(paired)} 对，计划 6 对。")
    locs=[d["iou"] for d in details if d["iou"]!=""]
    lines.append(f"\n已知原图时，定位 IoU ≥ 0.5 共 {sum(x>=0.5 for x in locs)} / {len(locs)}，计划 6 项。")
    for g in ("HK","U"):
        neg=[d for d in details if d["group"] in g and d["level"]]
        lines.append(f"\n{g} 未登记图中，A 级 {sum(d['level']=='A' for d in neg)} 张，B 级 {sum(d['level']=='B' for d in neg)} 张，共完成 {len(neg)} 张。")
    lines.extend(["","B 表示强视觉相似，不能据此认定已登记。样本间共享模板，禁止推算总体误报率。详见 cases.csv。"])
    buf=io.StringIO()
    writer=csv.DictWriter(buf,fieldnames=list(details[0]))
    writer.writeheader()
    writer.writerows(details)
    for name,blob in [("cases.csv",buf.getvalue().encode("utf-8-sig")),("summary.md",("\n".join(lines)+"\n").encode("utf8"))]:
        if write:
            (out/name).write_bytes(blob)
        else:
            require((out/name).read_bytes()==blob,name+" 与复算结果不符")
    print("\n".join(lines))
    if faults:
        raise SystemExit(2)


if __name__=="__main__":
    review(ROOT/"runs"/sys.argv[1] if len(sys.argv)>1 else max((ROOT/"runs").iterdir()))
