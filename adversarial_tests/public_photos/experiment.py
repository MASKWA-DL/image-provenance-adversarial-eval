"""Run the real local pipeline without changing the evaluated project or the scoring agent."""
import os, sys, tempfile, platform
from datetime import datetime,timezone
from contextlib import closing
from dataclasses import asdict
from prepare import ROOT,DATA,save,read,sha,check,TYPES
PROJECT=ROOT.parents[1]/"llm-content-trust-trace"
PLAN=DATA/"plan.json"

def validated():
    plan=read(PLAN)
    check(sha(PLAN)==(DATA/"plan.sha256").read_text("ascii").strip(),"plan hash")
    check(sha(DATA/"LICENSE.txt")==plan["license_sha256"],"license")
    check(len(plan["entries"])==len(set(e["pixels"] for e in plan["entries"]))==300,"samples")
    for e in plan["entries"]:
        for file,h in e["files"].values():check(sha(DATA/file)==h,file)
    return plan

def inputs(plan,size):
    for e in plan["entries"]:
        k=e["id"]
        if k.startswith("G") and int(k[1:])>size:continue
        for g in ("N" if k.startswith("N") else plan["gallery_groups"]):
            yield e,g,f"{size:03}-{g}-{k}"

def main():
    plan=validated()
    out=ROOT/"runs"/datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    print(out.name,flush=True)
    (out/"published").mkdir(parents=True)
    (out/"records").mkdir()
    with tempfile.TemporaryDirectory(prefix="photo-bench-") as tmp:
        execute(plan,out,tmp)
    from verify import audit
    audit(out,True)

def execute(plan,out,tmp):
    os.environ.update(PLATFORM_ROOT=tmp,PACKAGE_ROOT=str(PROJECT),HF_HUB_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1",TRANSFORMERS_OFFLINE="1")
    for name in ("DEEPSEEK_API_KEY","OPENAI_API_KEY","HF_TOKEN"):os.environ.pop(name,None)
    sys.path.insert(0,str(PROJECT))
    from platform_app import config,pipeline,decision,registry,web
    from pathlib import Path
    check(config.APP_ROOT.resolve()==Path(tmp).resolve() and config.PKG_ROOT.resolve()==PROJECT,"isolation")
    t=decision.load_thresholds(require_frozen=True)
    m=pipeline.Models("auto")
    files=list((PROJECT/"platform_app").glob("*.py"))+[PROJECT/"verify_evidence.py",decision.THRESHOLD_PATH]
    save(out/"environment.json",dict(start=out.name,python=platform.python_version(),device=m.device,gpu=m.gpu,
         feature=m.feature_model_sha256,thresholds=asdict(t),plan=sha(PLAN),runner=sha(ROOT/"experiment.py"),
         sources={p.relative_to(PROJECT).as_posix():sha(p) for p in files}))
    gallery={}
    errors={}
    with closing(web.connect()) as db:
        for size in plan["stages"]:
            for e in plan["entries"]:
                k=e["id"]
                if not k.startswith("G") or k in gallery or int(k[1:])>size:continue
                rel,h=e["files"]["O"]
                a=pipeline.register_artwork(db,m,k,DATA/rel,e["kind"],"TF Flowers test fixture")
                pub=out/"published"/(k+".png")
                pub.write_bytes((config.APP_ROOT/a["published"]["path"]).read_bytes())
                check(a["original"]["sha256"]==h and sha(pub)==a["published"]["sha256"],k)
                gallery[k]=dict(original=h,published=sha(pub),payload=a["payload"])
                if len(gallery)%10==0:print("gallery",len(gallery),flush=True)
            check(len(gallery)==size and db.execute("SELECT count(*) FROM artworks").fetchone()[0]==size,"gallery")
            save(out/"gallery.json",gallery)
            (out/"public.hex").write_text(registry.read_public_key(config.KEYS).hex(),"ascii")
            for idx,(e,g,c) in enumerate(inputs(plan,size),1):
                k=e["id"]
                path=out/"published"/(k+".png") if g=="P" else DATA/e["files"][g][0]
                try:
                    result=pipeline.detect(db,m,path,t)
                    stored=read_db(db,result)
                    stored["input"]["path"]=path.relative_to(out if g=="P" else DATA).as_posix()
                    save(out/"records"/(c+".json"),stored)
                except Exception as exc:
                    errors[c]=type(exc).__name__
                    print(c,errors[c],flush=True)
                if idx%25==0:print("stage",size,"queries",idx,"errors",len(errors),flush=True)
            save(out/"errors.json",errors)
    save(out/"finished.json",dict(end=datetime.now(timezone.utc).isoformat(),errors=len(errors)))

def read_db(db,result):
    import json
    r=json.loads(db.execute("SELECT report_json FROM detections WHERE detection_id=?",
                             (result["detection_id"],)).fetchone()[0])
    check(r=={k:v for k,v in result.items() if k!="report_path"},"db")
    return r

if __name__=="__main__":main()
