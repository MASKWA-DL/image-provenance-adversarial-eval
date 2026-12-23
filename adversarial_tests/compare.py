"""Recheck two completed runs and compare like-for-like outputs."""
import csv
import sys
from statistics import mean
from audit import ROOT, read, review, require, cases, sha, PROJECT


def collect(p):
    review(p)
    rows=list(csv.DictReader((p/"cases.csv").open(encoding="utf-8-sig")))
    data={r["case"]:r for r in rows}
    require(len(data)==54,"缺少观测")
    raw=[r for r in rows if r["group"]!="P" and r["watermark"]=="True"]
    marked=[r for r in rows if r["group"]=="P" and r["outcome"]=="登记正确"]
    print("当轮登记与载荷一致",len(marked),"/ 6")
    print("未嵌入水印但检出",len(raw),"/ 48",[r["case"] for r in raw])
    print("其中登记成功",[r["case"] for r in raw if r["reg"]=="registered"])
    print("原图裁剪平均 IoU",round(mean(float(r["iou"]) for r in rows if r["group"]=="C"),4))
    env=read(p/"environment.json")
    print("与当轮不同或缺少的项目源文件",[f for f,h in env["source"].items()
          if not (PROJECT/f).is_file() or sha(PROJECT/f)!=h])
    return data,env


def main():
    selected=[ROOT/"runs"/arg for arg in sys.argv[1:]] or sorted((ROOT/"runs").iterdir())[-2:]
    require(len(selected)==2 and selected[0].resolve()!=selected[1].resolve(),"需要两个独立轮次")
    (a,x),(b,y)=map(collect,selected)
    require(x["start"]!=y["start"] and x["manifest"]==y["manifest"],"轮次或题库不一致")
    require(not {r["detection_id"] for r in a.values()} & {r["detection_id"] for r in b.values()},"记录编号重用")
    print("条件有变化的字段",[k for k in x if k!="start" and x[k]!=y.get(k)])
    for fields in [("level","reg","reg_id","top1","watermark"),("phash","distance"),("iou",)]:
        keys=[k for k in a if a[k][fields[0]]!=""]
        diff=[k for k in keys if any(a[k][f]!=b[k][f] for f in fields)]
        print(fields,"一致",len(keys)-len(diff),"/",len(keys),"差异",diff)
    static=[k for k in a if not k.startswith("P")]
    require(all(a[k]["sha256"]==b[k]["sha256"] for k in static),"固定输入不同")
    print("固定输入最大首位余弦差",max(abs(float(a[k]["cosine"])-float(b[k]["cosine"])) for k in static))
    print("两轮发布图字节不同",sum(a[k]["sha256"]!=b[k]["sha256"] for k in a if k.startswith("P")),"/ 6")


if __name__=="__main__":
    main()
