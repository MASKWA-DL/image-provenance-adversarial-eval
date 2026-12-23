"""Create the TF Flowers protocol before inference. Read only regular image members."""
import hashlib, io, json, sys, tarfile
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw, ImageFont
ROOT=Path(__file__).resolve().parent
DATA=ROOT/"data"
URL="https://storage.googleapis.com/download.tensorflow.org/example_images/flower_photos.tgz"
TYPES=("daisy","dandelion","roses","sunflowers","tulips")
GROUPS="OPJSC"
def digest(b):
    return hashlib.sha256(b).hexdigest()
def sha(p):
    return digest(p.read_bytes())
def save(p,v):
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+"\n","utf8")
def read(p):
    return json.loads(p.read_text("utf8"))
def check(ok,msg):
    if not ok:raise ValueError(msg)
def rgb(b):
    with Image.open(io.BytesIO(b)) as im:
        return ImageOps.exif_transpose(im).convert("RGB")
def generate(archive):
    check(not (DATA/"plan.json").exists(),"保留原题库，禁止覆盖")
    check(hashlib.md5(archive.read_bytes()).hexdigest()=="6f87fb78e9cc9ab41eff2015b380011d","档案与官方对象摘要不符")
    for g in "OJSCN":
        (DATA/g).mkdir(parents=True,exist_ok=True)
    by_class={k:[] for k in TYPES}
    with tarfile.open(archive,"r:gz") as t:
        for f in t:
            if not f.isfile():continue
            rel=f.name.removeprefix("flower_photos/")
            if rel=="LICENSE.txt":
                (DATA/"LICENSE.txt").write_bytes(t.extractfile(f).read())
            elif rel.endswith(".jpg") and rel.split("/")[0] in TYPES:
                by_class[rel.split("/")[0]].append((rel,t.extractfile(f).read()))
    license_text=(DATA/"LICENSE.txt").read_text("utf8")
    by_name={line.split()[0].rstrip(":"):line for line in license_text.splitlines() if ".jpg" in line}
    check(sum(map(len,by_class.values()))==3670,"档案数量变化")
    ids=set()
    pixels=set()
    plan=[]
    contact=Image.new("RGB",(1000,805),"white")
    draw=ImageDraw.Draw(contact)
    font=ImageFont.truetype("arial.ttf",18)
    for ci,kind in enumerate(TYPES):
        n=0
        for rel,b in sorted(by_class[kind],key=lambda pair:digest(("flower-v1/"+pair[0]).encode())):
            fid=Path(rel).name.split("_")[0]
            im=rgb(b)
            pix=digest(im.tobytes())
            if min(im.size)<200 or pix in pixels or fid in ids:continue
            pixels.add(pix)
            ids.add(fid)
            label=by_name.get(rel) or next((l for l in license_text.splitlines() if rel in l),None)
            check(label is not None,rel+" attribution missing")
            positive=n<20
            no=(n if positive else n-20)*5+ci+1
            key=("G" if positive else "N")+f"{no:03}"
            entry=dict(id=key,kind=kind,source=rel,credit=label,pixels=pix,dimensions=im.size,files={})
            w,h=im.size
            l,t=round(w*.1),round(h*.1)
            for g in ("OJSC" if positive else "N"):
                p=DATA/g/(key+(".jpg" if g in "ONJ" else ".png"))
                if g in "ON":p.write_bytes(b)
                elif g=="J":im.save(p,quality=85)
                elif g=="S":im.resize((round(w*.75),round(h*.75)),Image.Resampling.LANCZOS).save(p)
                elif g=="C":
                    entry["crop_xywh"]=[l,t,w-2*l,h-2*t]
                    im.crop((l,t,w-l,h-t)).save(p)
                entry["files"][g]=[p.relative_to(DATA).as_posix(),sha(p)]
            plan.append(entry)
            if n in (0,1,2,20,21,22):
                x=(n if positive else n-17)*166+4
                y=ci*160
                tile=ImageOps.contain(im,(160,130))
                contact.paste(tile,(x+(160-tile.width)//2,y))
                draw.text((x,y+130),key+"  "+kind,font=font,fill="#123453")
            n+=1
            if n==60:break
        check(n==60,kind)
    contact.save(DATA/"preview.jpg",quality=90)
    plan.sort(key=lambda a:a["id"])
    save(DATA/"plan.json",dict(version="flower-v1",url=URL,archive_sha256=sha(archive),
            license_sha256=sha(DATA/"LICENSE.txt"),stages=[25,100],gallery_groups=GROUPS,entries=plan))
    print("plan",sha(DATA/"plan.json"),len(plan))
if __name__=="__main__":
    generate(Path(sys.argv[1]))
