"""Generate the fixed, original illustration set. No platform imports."""
import hashlib
import json
import math
import random
import shutil
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageColor

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "samples"
FAMILIES = ["山谷", "帆船", "夜城", "花瓶", "行星", "柑橘"]
GROUPS = dict(O="登记原图", P="当轮发布图", J="JPEG 质量 85", W="无损 WebP", R="原图改名", C="原图局部", H="同构新图", K="同题新构图", U="异题对照")
BOXES = [(88,64,576,480),(213,92,480,400),(44,128,520,432),
         (100,39,528,440),(160,123,480,400),(29,72,544,454)]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def save(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)+"\n","utf8")


def art(i, v):
    # v = 0 gallery, 1 independent seed and similar layout, 2 different composition
    r = random.Random(20261200 + i*10 + v)
    j = r.randint
    x = [384,405,260][v]
    a,b = [("#faf1c9","#f49c72"),("#8dcad5","#ffe2ba"),("#182741","#bb7196"),
           ("#ffebcb","#eeaf90"),("#061834","#374171"),("#f2dda7","#f5dda0")][i]
    im = Image.new("RGB",(768,640))
    d = ImageDraw.Draw(im)
    for y in range(640):
        d.line((0,y,768,y),fill=tuple(round(m+(n-m)*y/640) for m,n in zip(ImageColor.getrgb(a),ImageColor.getrgb(b))))
    def circ(cx,cy,rad,c):
        d.ellipse((cx-rad,cy-rad,cx+rad,cy+rad),fill=c)
    def box(coords,c):
        d.rectangle(coords,fill=c)
    cream,red,navy,green,amber = "#fff4db","#dc563b","#123447","#277367","#f4ad49"
    if i==0:
        circ(x+80,164,94,red)
        for n,c in enumerate(["#ce7660","#a24d47","#476362",navy]):
            points=[(t,285+n*94+j(-94,70)) for t in range(-60,865,84)]
            d.polygon(points+[(820,650),(-60,650)],c)
        for _ in range(38):
            t=j(0,768)
            y=j(540,637)
            h=j(50,183)
            d.polygon([(t-22,y),(t,y-h),(t+22,y)],navy)
        for _ in range(8):
            t,y=j(45,355),j(52,184)
            d.line((t-16,y,t,y+8,t+16,y),navy,3)
    if i==1:
        circ(576 if v<2 else 148,160,79,cream)
        box((0,370,768,640),"#248998")
        for _ in range(170):
            t,y=j(-20,755),j(375,640)
            d.line((t,y,t+j(9,89),y),r.choice([cream,"#76c6bf",navy]),j(2,6))
        d.polygon([(x-201,449),(x+216,449),(x+155,514),(x-138,514)],navy)
        d.line((x,72,x,450),navy,9)
        d.polygon([(x-12,100),(x-182-j(0,50),423),(x-12,423)],red if v<2 else amber)
        d.polygon([(x+12,181),(x+12,423),(x+182,423)],cream)
        d.polygon([(x,72),(x+93,92),(x,111)],red)
    if i==2:
        for _ in range(118):
            circ(j(0,767),j(0,340),j(1,3),cream)
        circ(x+125,123,65,"#ffdc9a")
        for n,c in enumerate(["#664967","#292e50","#101d32"]):
            for t in range(-29,770,95):
                y=j(161,382)+n*90
                box((t,y,t+94,640),c)
                for h in range(y+19,630,36):
                    for k in range(t+15,t+87,26):
                        if j(0,2):
                            box((k,h,k+11,h+16),r.choice([cream,amber,"#c07b68"]))
        d.polygon([(x-55,640),(x,43),(x+55,640)],navy)
        box((x-41,188,x+41,211),red)
    if i==3:
        box((0,482,768,640),green)
        d.ellipse((x-135,520,x+218,593),navy)
        for k in range(8):
            u,y=x+j(-210,210),j(75,284)
            d.line((x,400,u,y),green,8)
            for z in range(7):
                circ(u+math.cos(z*.898)*35,y+math.sin(z*.898)*35,26,[cream,red,amber][k%3])
            circ(u,y,21,navy)
        circ(x,439,127,cream)
        box((x-72,312,x+72,420),cream)
        for t in range(-80,81,20):
            d.line((x+t,389,x+t,526),red if v<2 else navy,7)
    if i==4:
        for _ in range(280):
            circ(j(0,767),j(0,639),j(1,3),cream)
        for _ in range(8):
            circ(j(32,755),j(25,620),j(8,31),r.choice([red,cream,amber]))
        circ(x,315,181,amber)
        for t in range(146,484,23):
            w=int(math.sqrt(181**2-(315-t)**2))
            d.line((x-w,t,x+w,t),r.choice([red,cream,"#e98740"]),j(4,15))
        d.arc((x-285,235,x+285,397),-26,205,cream,16)
        circ(x+189,103,35,"#87c7c9")
    if i==5:
        for t in range(0,768,48):
            box((t,0,t+24,640),"#efd18b")
        circ(x,318,275,navy)
        circ(x,318,253,cream)
        for u,y in [(x-82,221),(x+83,308),(x-74,417)]:
            u+=j(-20,20)
            circ(u,y,101,red)
            circ(u,y,89,cream)
            for z in range(9):
                d.pieslice((u-79,y-79,u+79,y+79),z*40,z*40+36,r.choice([amber,"#fc882c",red]))
        d.ellipse((x+40,140,x+169,201),green)
        d.ellipse((x+49,438,x+183,492),green)
    return im


def control(i):
    im=Image.new("RGB",(768,640),["#222831","#d6e2be","#733d55","#9a492e","#e4def8","#f7e9cf"][i])
    d=ImageDraw.Draw(im)
    r=random.Random(20261800+i)
    for t in range(36):
        c=r.choice(["#ffce56","#65b5b5","#fff8ec","#283455","#eb7553"])
        x,y=t%6*128,t//6*108
        if i==0:
            d.arc((x,y,x+110,y+110),t*30,t*30+240,c,17)
        elif i==1:
            d.polygon([(x,y),(x+128,y+108),(x,y+108)],c)
        elif i==2:
            d.line((t*22,0,760-t*22,640),c,6)
        elif i==3:
            d.rounded_rectangle((x,y,x+120,y+100),radius=19,outline=c,width=8)
        elif i==4:
            d.line([(k,y/6+t*12+42*math.sin(k/68+t*.12)) for k in range(768)],c,7)
        else:
            d.rectangle((t*21,590-r.randint(40,540),t*21+15,590),c)
    return im


def sheet():
    out=Image.new("RGB",(1284,844),"#faf9f5")
    d=ImageDraw.Draw(out)
    font=ImageFont.truetype("arialbd.ttf",23)
    for row,g in enumerate("OHKU"):
        for i in range(1,7):
            code=f"{g}{i:02}"
            x,y=18+(i-1)*210,12+row*209
            with Image.open(DATA/g/(code+".png")) as im:
                out.paste(im.resize((198,165),Image.Resampling.LANCZOS),(x,y))
            d.text((x,y+167),code,fill="#142d40",font=font)
    out.save(DATA/"index.png")


def build():
    if (DATA/"manifest.json").exists():
        raise SystemExit("已有固定题库，停止覆盖。可在新目录单独运行 samples.py 生成副本。")
    for g in GROUPS:
        if g!="P":
            (DATA/g).mkdir(exist_ok=True,parents=True)
    manifest=[]
    for idx,name in enumerate(FAMILIES):
        n=f"{idx+1:02}"
        im=art(idx,0)
        x,y,w,h=BOXES[idx]
        for g in GROUPS:
            code=g+n
            row=dict(case=code,group=g,theme=name if g!="U" else "抽象图案",expected_id=None if g in "HKU" else "G"+n)
            manifest.append(row)
            if g=="P":
                row["file"]="published/"+code+".png"
                continue
            p=DATA/g/(code+{"J":".jpg","W":".webp"}.get(g,".png"))
            if g=="O": im.save(p)
            if g=="R": shutil.copyfile(DATA/"O"/("O"+n+".png"),p)
            if g=="J": im.save(p,quality=85)
            if g=="W": im.save(p,lossless=True)
            if g=="C":
                im.crop((x,y,x+w,y+h)).save(p)
                row["xywh"]=[x,y,w,h]
            if g in "HK": art(idx,1 if g=="H" else 2).save(p)
            if g=="U": control(idx).save(p)
            row.update(file=p.relative_to(DATA).as_posix(),sha256=sha(p))
    sheet()
    save(DATA/"manifest.json",manifest)
    print("manifest SHA-256",sha(DATA/"manifest.json"))


if __name__=="__main__":
    build()
