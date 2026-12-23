"""Rebuild the tables offline from saved reports, ground truth and input digests."""
from collections import Counter
from pathlib import Path
import csv,io,sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from experiment import PROJECT,ROOT,PLAN,validated,inputs,sha,check,read,DATA
sys.path.insert(0,str(PROJECT))
from verify_evidence import detection_signature_payload

def audit(out,write=False):
    plan=validated()
    env=read(out/"environment.json")
    t=env["thresholds"]
    check(env["plan"]==sha(PLAN) and t["frozen"] and t["tau_local"] is None,"settings")
    gallery=read(out/"gallery.json")
    check(len(gallery)==100,"gallery size")
    public=Ed25519PublicKey.from_public_bytes(bytes.fromhex((out/"public.hex").read_text("ascii")))
    errors=read(out/"errors.json")
    check(read(out/"finished.json")["errors"]==len(errors),"run incomplete")
    rows={}
    ids=set()
    for size in plan["stages"]:
        valid_ids={f"G{i:03}" for i in range(1,size+1)}
        for e,g,c in inputs(plan,size):
            k=e["id"]
            if c in errors:continue
            r=read(out/"records"/(c+".json"))
            public.verify(bytes.fromhex(r["capture_signature"]),detection_signature_payload(r))
            det=r["detection_id"]
            check(det not in ids and r["models"]["feature_model_sha256"]==env["feature"],c)
            ids.add(det)
            if g=="P":
                rel="published/"+k+".png"
                check(gallery[k]["original"]==e["files"]["O"][1] and sha(out/rel)==gallery[k]["published"],c)
                h=gallery[k]["published"]
            else:
                rel,h=e["files"][g]
            check((r["input"]["path"],r["input"]["sha256"])==(rel,h),c+" input")
            vis=r["visual"]
            reg=r["registration"]
            wm=r["watermark"]
            d=r["decision"]
            a,b=vis["top5"][:2]
            top,score=a["asset_id"],a["cosine"]
            gap=score-b["cosine"]
            unique=gap>t["tie_epsilon"]
            check(top==vis["top1"] and score==vis["top1_cosine"] and d["thresholds"]==t and
                  all(x["asset_id"] in valid_ids for x in vis["top5"]) and
                  vis["gallery_integrity"]["verified_cached"]+len(vis["gallery_integrity"]["rebuilt_from_signed_original"])==size,c)
            ph=r["phash"]["top5"]
            ph_hit=ph[0]["asset_id"]==k and ph[0]["phash_distance"]<ph[1]["phash_distance"]
            registered=reg.get("asset_id") or ""
            match=(g=="P" and d["level"]=="A" and reg["state"]=="registered" and registered==k
                   and wm["present"] and wm["schema"]==1 and wm["decoded_payload"]==gallery[k]["payload"])
            rows[size,g,k]=dict(case=c,size=size,group=g,kind=e["kind"],photo=k,expected_id=k if g!="N" else "",
                level=d["level"],registration=reg["state"],registered_id=registered,watermark=wm["present"],
                schema=wm["schema"],published_match=match if g=="P" else "",top=top,cosine=score,margin=gap,
                unique_hit=unique and top==k if g!="N" else "",phash_top=ph[0]["asset_id"],
                phash_distance=ph[0]["phash_distance"],phash_unique_hit=ph_hit if g!="N" else "",
                visual_threshold=score>=t["tau_b"],sha256=h,detection_id=det)
    check(len(rows)+len(errors)==1025,"incomplete")
    if errors:raise RuntimeError("有异常，请查看 errors.json，暂不合并报表")
    lines=["# 公开照片鲁棒性结果", "",f"轮次 {out.name}。已核对 {len(ids)} 条签名、编号、输入、图库大小和配置。", "",
           "|图库|输入|次数|DINO 唯一正确|pHash 唯一正确|A|B|C|复核|证据不足|水印标志为真|",
           "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    names=dict(O="原照",P="当轮发布图",J="JPEG 85",S="缩至 75%",C="中心裁剪",N="未登记")
    def subset(size,g):
        return [r for (s,m,k),r in rows.items() if (s,m)==(size,g)]
    for size in plan["stages"]:
        for g,title in names.items():
            rr=subset(size,g)
            counts=Counter(r["level"] for r in rr)
            vals=[size,title,len(rr)]+[sum(r[f] for r in rr) if g!="N" else "—" for f in ("unique_hit","phash_unique_hit")]
            vals+=[counts[v] for v in ["A","B","C","REVIEW","INSUFFICIENT"]]+[sum(r["watermark"] for r in rr)]
            lines.append("|"+"|".join(map(str,vals))+"|")
    lines+=["","## 同一输入扩库对照","","|组别|配对数|唯一正确 25 → 100|等级变化|首位变化|","|---|---:|---:|---:|---:|"]
    for g,title in names.items():
        aa=subset(25,g)
        bb=[rows[100,g,x["photo"]] for x in aa]
        check(all(x["sha256"]==y["sha256"] for x,y in zip(aa,bb)),"pair")
        rate=" → ".join(str(sum(x["unique_hit"] for x in ss)) for ss in (aa,bb)) if g!="N" else "—"
        changes=[sum(x[f]!=y[f] for x,y in zip(aa,bb)) for f in ("level","top")]
        lines.append(f"|{title}|{len(aa)}|{rate}|{changes[0]}|{changes[1]}|")
    lines+=["","## 登记关联与视觉相似分开核对",""]
    for size in plan["stages"]:
        pos=subset(size,"P")
        neg=subset(size,"N")
        other=[r for r in rows.values() if r["size"]==size and r["group"]!="P"]
        lines+=[f"- {size} 张图库中，发布图 A 级且登记和载荷匹配 {sum(r['published_match'] for r in pos)}/{size}。"
                f"其余 {len(other)} 次查询中，水印标志为真的有 {sum(r['watermark'] for r in other)} 次，出现登记关联 {sum(bool(r['registered_id']) for r in other)} 次。",
                f"- 未登记照片中有 {sum(r['visual_threshold'] for r in neg)}/200 达到视觉分数门槛，最终 A 级 {sum(r['level']=='A' for r in neg)} 张，B 级 {sum(r['level']=='B' for r in neg)} 张。"]
    lines+=["","图库扩大时，未登记图的首位变化本身不代表错误。A 指登记关联，B 仅表示强相似。pHash 只作对照，两种算法均要求唯一首位。详情见 cases.csv。"]
    summary="\n".join(lines)+"\n"
    buf=io.StringIO()
    w=csv.DictWriter(buf,fieldnames=list(next(iter(rows.values()))))
    w.writeheader()
    w.writerows(rows.values())
    for name,b in [("summary.md",summary.encode("utf8")),("cases.csv",buf.getvalue().encode("utf-8-sig"))]:
        if write:(out/name).write_bytes(b)
        else:check((out/name).read_bytes()==b,"复算不一致 "+name)
    print(summary)

if __name__=="__main__":
    audit(ROOT/"runs"/sys.argv[1] if len(sys.argv)>1 else max((ROOT/"runs").iterdir()))
