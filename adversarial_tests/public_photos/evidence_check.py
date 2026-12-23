"""Local record consistency checks. No service calls and no private key access."""
import sys, re
from pathlib import PurePosixPath
from experiment import ROOT,PROJECT,read,sha,check
from prepare import save

def review(out):
    base=ROOT.parents[1]/"evaluation_agent"/"evidence"/"20261219T115645582834Z"
    env=read(out/"environment.json")
    baseline=read(base/"manifest.json")
    scope={p:h for p,h in baseline["target"].items() if p.startswith(("platform_app/","tests/")) or p=="verify_evidence.py"}
    matched=[p for p,h in scope.items() if (PROJECT/p).is_file() and sha(PROJECT/p)==h and
             (p.startswith("tests/") or env["sources"].get(p)==h)]
    lines=(base/"unit.log").read_text("utf8").splitlines()
    tested=["external_host_and_origin_rejected_before_work","generation_size_and_payload_are_bounded",
            "private_key_path_is_outside_media_boundary","failures_are_correlated_without_sensitive_content",
            "strict_mode_rejects_unsigned_members_and_requires_trust","commit_failure_discards_file_and_allows_retry",
            "recovery_after_process_exit_before_and_after_commit","recovery_of_interrupted_registrations"]
    logrefs={case:[i for i,line in enumerate(lines,1) if line.startswith("test_"+case+" (") and line.endswith("... ok")] for case in tested}
    records=list((out/"records").glob("*.json"))
    snapshots=set()
    nonrelative=[]
    sensitive=[]
    mismatches=[]
    for f in records:
        r=read(f)
        name=r["input"]["path"]
        snapshots.add(r["detection_id"])
        if PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts or ":" in name or "\\" in name:
            nonrelative.append(f.stem)
        if bool(r["registration"].get("asset_id")) and r["registration"]["state"]!="registered":
            mismatches.append(f.stem)
    for f in out.rglob("*"):
        if f.suffix in {".json",".csv",".md",".hex"}:
            if re.search(r"-----BEGIN [^-]*PRIVATE KEY-----|[a-zA-Z]:[\\/]|/Users/|/home/",f.read_text("utf8")):
                sensitive.append(f.name)
    result=dict(run=out.name,baseline=base.name,source_files=len(scope),matches=len(matched),
                missing_or_changed=sorted(set(scope)-set(matched)),unit_log_lines=logrefs,records=len(records),
                distinct_ids=len(snapshots),nonrelative_paths=nonrelative,paths_or_private_key_markers=sensitive,
                inconsistent_registration_id=mismatches,threshold_sha256=env["sources"]["thresholds/platform-thresholds.json"])
    print(result)
    save(out/"defensive_checks.json",result)
    check(len(records)==len(snapshots)==1025 and not(nonrelative or sensitive or mismatches),"record checks")
    check(len(matched)==len(scope) and all(logrefs.values()),"baseline differs")
if __name__=="__main__":
    review(ROOT/"runs"/sys.argv[1] if len(sys.argv)>1 else max((ROOT/"runs").iterdir()))
