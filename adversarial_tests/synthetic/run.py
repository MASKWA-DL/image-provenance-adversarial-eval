"""Execute from this folder or its parent. Temporary platform state, local weights only."""
import os
import sys
import json
import shutil
import tempfile
from datetime import datetime, timezone
from contextlib import closing
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from samples import ROOT, DATA, sha, save, Image

PROJECT = ROOT.parents[1] / "llm-content-trust-trace"
MANIFEST = "16e9fb693e706b4bdaa7ba39621e6cf52fac58faa38bd3fde87452248f657f58"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def cases():
    p=DATA/"manifest.json"
    require(sha(p)==MANIFEST,"题库版本不符")
    rows=json.loads(p.read_text("utf8"))
    for row in rows:
        if row["group"]!="P":
            require(sha(DATA/row["file"])==row["sha256"],"样本变化 "+row["case"])
    for i in range(1,7):
        with Image.open(DATA/"O"/f"O{i:02}.png") as original, Image.open(DATA/"W"/f"W{i:02}.webp") as webp:
            require(original.tobytes()==webp.convert("RGB").tobytes(),"无损组像素不符")
    return rows


def execute(work,out,plan):
    os.environ.update(PLATFORM_ROOT=str(work),PACKAGE_ROOT=str(PROJECT),HF_HUB_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1",TRANSFORMERS_OFFLINE="1")
    for name in ("DEEPSEEK_API_KEY","OPENAI_API_KEY","HF_TOKEN"):
        os.environ.pop(name,None)
    sys.path.insert(0,str(PROJECT))
    shutil.copyfile(PROJECT/"verify_evidence.py",work/"verify_evidence.py")
    from platform_app import config, pipeline, registry, web, localize, decision
    require(config.APP_ROOT.resolve()==work.resolve() and config.PKG_ROOT.resolve()==PROJECT.resolve(),"未隔离")
    config.check_package()
    t=decision.load_thresholds(require_frozen=True)
    print("Loading local models...",flush=True)
    m=pipeline.Models("auto")
    src=sorted((PROJECT/"platform_app").glob("*.py"))+[PROJECT/"verify_evidence.py",decision.THRESHOLD_PATH]
    meta=dict(start=out.name,python=sys.version,versions={x:version(x) for x in
              ("torch","transformers","pillow","trustmark","imagehash","cryptography")},
              manifest=MANIFEST,device=m.device,gpu=m.gpu,dino=m.feature_model_sha256,thresholds=asdict(t),
              source={p.relative_to(PROJECT).as_posix():sha(p) for p in src},
              harness={p.name:sha(p) for p in ROOT.glob("*.py")})
    save(out/"environment.json",meta)
    with closing(web.connect()) as db:
        gallery={}
        for row in plan:
            if row["group"]!="O":
                continue
            aid=row["expected_id"]
            a=pipeline.register_artwork(db,m,aid,DATA/row["file"],row["theme"],"synthetic")
            pub=out/"published"/("P"+aid[1:]+".png")
            shutil.copyfile(work/a["published"]["path"],pub)
            require(sha(pub)==a["published"]["sha256"] and row["sha256"]==a["original"]["sha256"],aid)
            gallery[aid]=dict(original=row["sha256"],published=sha(pub),payload=a["payload"])
            print("Registered",aid,flush=True)
        save(out/"gallery.json",gallery)
        (out/"public.hex").write_text(registry.read_public_key(config.KEYS).hex(),"ascii")
        faults={}
        for row in plan:
            code=row["case"]
            p=(out if row["group"]=="P" else DATA)/row["file"]
            try:
                result=pipeline.detect(db,m,p,t)
                stored=db.execute("SELECT report_json FROM detections WHERE detection_id=?",
                                  (result["detection_id"],)).fetchone()
                report=json.loads(stored[0])
                require(report=={k:v for k,v in result.items() if k!="report_path"},"回读不一致")
                report["input"]["path"]=row["file"]
                save(out/"records"/(code+".json"),report)
                print(code,report["decision"]["level"],report["visual"]["top1"],
                      round(report["visual"]["top1_cosine"],6),flush=True)
            except Exception as exc:
                faults[code]=type(exc).__name__
                print(code,"ERROR",faults[code],flush=True)
            if row["group"]=="C":
                try:
                    with Image.open(p) as crop, Image.open(DATA/"O"/("O"+code[1:]+".png")) as original:
                        loc=localize.locate(m,crop,original)
                    save(out/"records"/(code+"-loc.json"),loc)
                except Exception as exc:
                    faults[code+"-loc"]=type(exc).__name__
            save(out/"errors.json",faults)
    save(out/"finished.json",dict(end=datetime.now(timezone.utc).isoformat(),errors=len(faults)))


def main():
    plan=cases()
    stamp=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    out=ROOT/"runs"/stamp
    print("RUN",stamp,flush=True)
    (out/"records").mkdir(parents=True)
    (out/"published").mkdir()
    try:
        with tempfile.TemporaryDirectory(prefix="art-qa-") as tmp:
            execute(Path(tmp),out,plan)
    except (Exception,SystemExit) as exc:
        save(out/"aborted.json",dict(error=type(exc).__name__))
        raise
    from audit import review
    review(out,write=True)


if __name__=="__main__":
    main()
