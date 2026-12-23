"""Worker for locally trusted projects. Parent creates a disposable PLATFORM_ROOT."""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import traceback
import unittest
from contextlib import closing
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path.cwd()))
root = Path(os.environ["PLATFORM_ROOT"])
results = {}

def save(key, status, detail):
    results[key] = [status, detail]
    (root / "checks.json").write_text(json.dumps(results, ensure_ascii=False), "utf8")

def check(key, ok, detail):
    save(key, "pass" if ok else "fail", detail)

def tests():
    class Result(unittest.TextTestResult):
        def stopTest(self, test):
            super().stopTest(test)
            outcomes = [(self.failures, "fail"), (self.errors, "error"), (self.skipped,"skip"),
                        (self.expectedFailures,"skip"), (self.unexpectedSuccesses,"error")]
            def issue(t):
                return (t[0] if isinstance(t, tuple) else t).id().split(" (")[0] == test.id()
            state = next((label for group, label in outcomes if any(map(issue, group))), "pass")
            results[test.id()] = state
    suite = unittest.defaultTestLoader.discover("tests")
    r = unittest.TextTestRunner(resultclass=Result, verbosity=2).run(suite)
    (root / "tests.json").write_text(json.dumps(results),"utf8")
    return 0 if r.wasSuccessful() else 1

def specimen(n):
    from PIL import Image, ImageDraw
    import random
    rand = random.Random(187 + n)
    image = Image.new("RGB", (768, 640), ["#0b3654", "#f2cc83", "#d9f0e3"][n])
    draw = ImageDraw.Draw(image)
    for i in range(96):
        x,y = rand.randrange(740),rand.randrange(610)
        w,h = rand.randrange(22,160),rand.randrange(26,134)
        color = tuple(rand.randrange(40,245) for _ in range(3))
        if n == 0:
            draw.ellipse((x,y,x+w,y+w),fill=color,outline="white",width=3)
        elif n == 1:
            draw.rectangle((x,y,x+w,y+h),outline=color,width=9)
        else:
            draw.line((x,y,x+w,y+h,x-w,y+h),fill=color,width=4)
    path = root / f"sample-{n}.png"
    image.save(path)
    return path

def smoke():
    import requests
    from platform_app import web, decision, pipeline, localize, cli, registry
    from verify_evidence import verify_package
    with closing(web.connect()) as conn, ThreadingHTTPServer(("127.0.0.1",0),web.Handler) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            session = requests.Session()
            session.trust_env = False
            health = session.get(url+"/api/health",timeout=10)
            codes = [session.get(url+p,timeout=10).status_code for p in ("/","/app/")]
            t = decision.load_thresholds(require_frozen=True)
            check("pages", codes == [200,200] and health.ok and health.json()["frozen"]
                  and health.json()["thresholds"]["tau_b"] == t.tau_b, f"工作台与复核台 {codes}，状态 {health.status_code}，τB={t.tau_b}")
            models = web.get_models()
            save("device","pass", f"{models.device} · {models.gpu} · DINOv2 指纹 {models.feature_model_sha256}")
            paths = [specimen(i) for i in range(3)]
            def register(name,path):
                return pipeline.register_artwork(conn,models,name,path,"几何合成图","local-test")
            reg = [register("S"+str(i),p) for i,p in enumerate(paths)]
            rejected = []
            for name,path,word in [("S0", paths[1],"作品已存在"),("S9",paths[0],"同一原图")]:
                try:
                    register(name,path)
                except ValueError as exc:
                    rejected.append(word in str(exc))
                else:
                    rejected.append(False)
            archived = all(hashlib.sha256(p.read_bytes()).hexdigest() == r["original"]["sha256"]
                           and (root/r["original"]["path"]).read_bytes()==p.read_bytes() for p,r in zip(paths,reg))
            check("archive", archived, f"三张原图与登记摘要及归档字节一致={archived}")
            check("duplicate_id", rejected[0], f"重复登记 ID 按预期拒绝={rejected[0]}")
            check("duplicate_image", rejected[1], f"重复原图按预期拒绝={rejected[1]}")
            check("reg", archived and rejected == [True,True], f"3 张原图归档核对{'成功' if archived else '失败'}，按预期拒绝 {sum(rejected)}/2 类重复登记")
            pub = root / reg[0]["published"]["path"]
            with pub.open("rb") as f:
                resp = session.post(url+"/api/detect", files={"image":("specimen.png",f,"image/png")},
                                    headers={"Origin":url}, timeout=100)
            if not resp.ok:
                check("upload",False,f"合成发布图上传 HTTP {resp.status_code}")
            else:
                data = resp.json()
                det = data["detection_id"]
                repeat = session.get(url+"/api/detection",params={"id":det},timeout=10)
                check("upload", repeat.ok and repeat.json()["detection_id"] == det and data["input"]["sha256"] == reg[0]["published"]["sha256"],
                      f"上传 HTTP {resp.status_code}，记录回读 HTTP {repeat.status_code}")
                wm = data["watermark"]
                check("wm", data["level"]=="A" and data["registration"]["asset_id"]=="S0" and wm["present"]
                      and wm["schema"]==1 and wm["decoded_payload"]==reg[0]["payload"] and len(wm["decoded_payload"])==61,
                      f"发布图等级 {data['level']}，登记 {data['registration'].get('asset_id')}，载荷长度 {len(wm['decoded_payload'])}")
                original = pipeline.detect(conn,models,paths[0],t)
                samples = [(det, pub), (original["detection_id"], paths[0])]
                expected = [hashlib.sha256(path.read_bytes()).hexdigest() for _,path in samples]
                actual = []
                for identifier,_ in samples:
                    row = conn.execute("SELECT report_json FROM detections WHERE detection_id=?", (identifier,)).fetchone()
                    record = json.loads(row[0]) if row else {}
                    actual.append(record.get("input",{}).get("sha256") if record.get("detection_id")==identifier else None)
                matched = sum(x==y for x,y in zip(expected,actual))
                distinct = samples[0][0]!=samples[1][0] and expected[0]!=expected[1]
                check("bindings", distinct and matched==2, f"发布图与原图输入和记录编号独立={distinct}，持久化记录摘要匹配 {matched}/2")
                visual = original["visual"]
                check("rank", original["decision"]["level"]=="B" and visual["top1"]=="S0" and len(visual["top5"])==3
                      and original["phash"]["top1"]=="S0" and original["phash"]["top1_distance"]==0,
                      f"原图等级 {original['decision']['level']}，DINOv2 首位 {visual['top1']}，pHash 距离 {original['phash']['top1_distance']}")
                pin = registry.fingerprint(registry.read_public_key(root/"keys"))
                pkg = Path(pipeline.export_evidence(conn,"S0",det)["path"])
                result = verify_package(pkg,pin,strict=True,require_capture_signature=True)
                passed = {i["check"] for i in result["items"] if i["status"]=="PASS"}
                check("verify", result["status"]=="PASS" and {"report.capture_signature","report.association","report.input"} <= passed,
                      f"严格校验 {result['status']}，通过 {len(passed)} 项")
                import time
                def benchmark(key, fn, budget):
                    timings = []
                    for _ in range(3):
                        start = time.perf_counter()
                        if not fn():
                            save(key,"unknown","功能未通过，无法比较耗时")
                            return
                        timings.append(time.perf_counter()-start)
                    check(key,max(timings)<budget, f"热态三次 {[round(v,4) for v in timings]} 秒，门槛 < {budget} 秒")
                benchmark("speed",lambda:pipeline.detect(conn,models,pub,t)["decision"]["level"]=="A",5)
                benchmark("verify_speed",lambda:verify_package(pkg,pin,strict=True,require_capture_signature=True)["status"]=="PASS",2)
                bad = cli.tamper_suite(pkg)
                check("integrity", len(bad)==6 and all(x["ok"] for x in bad),f"六类改动检出 {sum(x['ok'] for x in bad)}/6")
            image = pipeline.open_rgb(paths[0])
            box = (61,96,460,384)
            loc = localize.locate(models,image.crop((61,96,521,480)),image)
            overlap = localize.iou(loc["bbox"],box)
            check("crop",overlap >= 0.5, f"轴对齐裁剪真值 {box}，预测 {loc['bbox']}，IoU={overlap:.4f}，门槛 0.5")
            if "--generate" in sys.argv:
                from platform_app.generate import Generator
                prompt = "a small red lighthouse on a rocky coast at sunrise, watercolor"
                result = pipeline.register_generated(conn,models,Generator(),"G1",prompt,seed=42,steps=2)
                gen = json.loads((root/"storage/process/G1/generation.json").read_text("utf8"))
                path = Path(pipeline.export_evidence(conn,"G1",None)["path"])
                vr = verify_package(path,result["public_key_fingerprint"],strict=True)
                ok = any(x["check"]=="credential.generation" and x["status"]=="PASS" for x in vr["items"])
                hashes = [s.get("latent_sha256") for s in gen["step_log"]]
                check("generation", ok and vr["status"]=="PASS" and gen["prompt"]==prompt and gen["seed"]==42 and gen["steps"]==len(hashes)==2
                      and all(h and len(h)==64 for h in hashes),f"SD-Turbo，步数 {len(hashes)}，生成记录凭证绑定 {'通过' if ok else '失败'}，严格校验 {vr['status']}")
        finally:
            server.shutdown()
            if "--resources" in sys.argv:
                import psutil
                info = psutil.Process().memory_info()
                memory = getattr(info,"peak_wset",None)
                stats = {"process_rss_MiB":round(info.rss/2**20,1),
                         "peak_working_set_MiB":round(memory/2**20,1) if memory else None}
                if "models" in locals() and models.device=="cuda":
                    gpu=models.torch.cuda
                    stats["torch_peak_allocated_MiB"]=round(gpu.max_memory_allocated()/2**20,1)
                    stats["gpu_total_MiB"]=round(gpu.get_device_properties(0).total_memory/2**20,1)
                save("resources","observed",json.dumps(stats))

if __name__ == "__main__":
    if "--tests" in sys.argv:
        sys.exit(tests())
    try:
        smoke()
    except Exception as e:
        save("interrupted","unknown",type(e).__name__)
        traceback.print_exc()
        sys.exit(1)



