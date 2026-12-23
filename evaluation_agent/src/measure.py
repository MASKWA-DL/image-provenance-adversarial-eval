"""Local measurements for an explicitly trusted target."""
import ast
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from evidence import binary, digest

HERE=Path(__file__).resolve().parent

def environment(root):
    versions={"Python":sys.version.split()[0]}
    matches=int(sys.version_info[:2]==(3,11))
    issues=[] if matches else ["Python 需 3.11"]
    for line in (root/"requirements-platform.txt").read_text("utf8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name,op,want=re.fullmatch(r"([\w-]+)(==|>=)([\d.]+)",line.strip()).groups()
        try:
            ver=metadata.version(name)
            current=ver.split("+")[0]
            ok=current==want if op=="==" else tuple(map(int,current.split(".")))>=tuple(map(int,want.split(".")))
        except metadata.PackageNotFoundError:
            ver,ok="缺失",False
        versions[name]=ver
        matches+=int(ok)
        if not ok:
            issues.append(f"{name} {ver}，要求 {op}{want}")
    return (matches/len(versions),f"Python 和直接依赖匹配 {matches}/{len(versions)}" + ("。差异包括 " + "，".join(issues) if issues else "")),versions

def reuse(root):
    wanted={"pipeline.detect","pipeline.register_generated","verify_package"}
    missing={}
    for file in ["cli.py","web.py"]:
        path=root/"platform_app"/file
        if not path.is_file():
            return ("unknown",str(file)+" 缺失")
        calls={ast.unparse(n.func) for n in ast.walk(ast.parse(path.read_text("utf8"))) if isinstance(n,ast.Call)}
        missing[file]=sorted(wanted-calls)
    return binary(not any(missing.values()),"AST 调用检查，缺少 "+str(missing) if any(missing.values()) else "cli.py 与 web.py 均调用 pipeline.detect、pipeline.register_generated 和 verify_package")

def run_local(root,out,args):
    checks,tests,runs={},{},{}
    env=dict(os.environ, PYTHONUTF8="1",HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",
             PACKAGE_ROOT=str(args.package),GEN_MODEL=str(args.gen))
    for name in ("DEEPSEEK_API_KEY","DS_API_KEY","OPENAI_API_KEY"):
        env.pop(name,None)
    with tempfile.TemporaryDirectory(prefix="review-") as tmp:
        sandbox=Path(tmp)
        def execute(name,cmd,cwd=root,timeout=300):
            print("运行",name,flush=True)
            log=out/(name+".log")
            with log.open("wb") as f:
                try:
                    code=subprocess.run([sys.executable,"-X","utf8",*map(str,cmd)],cwd=cwd,env=env,
                                        stdout=f,stderr=subprocess.STDOUT,timeout=timeout).returncode
                except subprocess.TimeoutExpired:
                    code="timeout"
            runs[name]={"exit":code,"log":log.name,"sha256":digest(log),"command":["python","-X","utf8",*[Path(x).name if isinstance(x,Path) else x for x in cmd]]}
            return code
        def setup(name):
            dest=sandbox/name
            dest.mkdir()
            env["PLATFORM_ROOT"]=str(dest)
            shutil.copyfile(root/"verify_evidence.py",dest/"verify_evidence.py")
            return dest
        run=setup("unit")
        execute("unit",[HERE/"probe.py","--tests"])
        if (run/"tests.json").exists():
            tests=json.loads((run/"tests.json").read_bytes())
        run=setup("smoke")
        ready=all((args.gen/f.split("/",1)[1]).is_file() for f in json.loads((HERE.parent/"config/models.json").read_bytes())
                  if f.startswith("sd-turbo/"))
        if not ready or args.no_generation:
            checks["generation"]=("unknown","未找到完整本地 SD-Turbo 或未启用生成")
        execute("smoke",[HERE/"probe.py",*(["--resources"] if getattr(args,"resources",False) else []),*(["--generate"] if ready and not args.no_generation else [])],timeout=900)
        if (run/"checks.json").exists():
            checks.update(json.loads((run/"checks.json").read_bytes()))
        if args.dev:
            setup("dev")
            if not all((args.package/f).is_file() for f in ("verify_package.py","data/dev/manifest.dev.csv","PACKAGE-CHECKSUMS.json")):
                checks["dev"]=("unknown","缺少原开发集、清单或包校验器")
            elif execute("package",["verify_package.py"],args.package,900)!=0:
                checks["dev"]=("unknown","复现包未通过完整性检查，停止 demo")
            else:
                code=execute("demo",["-m","platform_app.cli","demo","--device","cuda"],timeout=1200)
                log=(out/"demo.log").read_text("utf8",errors="replace")
                if re.search(r'"demo_ok":\s*(true|false)',log):
                    checks["dev"]=binary(code==0 and bool(re.search(r'"demo_ok":\s*true',log)),f"开发集 demo 退出码 {code}")
                else:
                    checks["dev"]=("unknown","demo 未产出结论")
    return checks,tests,runs



