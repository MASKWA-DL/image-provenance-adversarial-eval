"""Read only the specified course documents, source and frozen historical evidence."""
import hashlib
import json
import re

RUN = "20261214T110543Z-c6022cf5"
BASE = f"docs/evaluation/{RUN}"
PINS = {
    f"{BASE}/test-run-summary.json":"77d0a2352ffecca1788c1366ad16bae3fb6feb00ea159311e0e7dd403d03be5f",
    f"{BASE}/threshold-evaluation.json":"14b7fd611ff2983eaa07cc8ad3bbaec69e60b32f12b1a6a6ee52c6be3ac49130",
    "experiments/thresholds/thresholds-v1.json":"a542692072cdf8291a780c06a9dc2c1ebc747b9dcfededd9efbdba7a0e252a6d",
    "thresholds/platform-thresholds.json":"9ee351239855fb4a96d7f26b6ff562f0e93d01e76329148f56eaf3388a4e79e5",
}
REQ = r"REQ-[A-Z]+-\d+"

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def binary(ok, text):
    return ("pass" if ok else "fail", text)

def fraction(n, d, label):
    return (n/d if d else "unknown",f"{label} {n}/{d}")

def history(root):
    conflicts = [f for f,h in PINS.items() if not (root/f).is_file() or digest(root/f) != h]
    if conflicts:
        return {k:("unknown","原件缺失或摘要不符 "+", ".join(conflicts)) for k in ("payload","top","tpr","far","negative")}
    summary,report,original,config = [json.loads((root/f).read_bytes()) for f in PINS]
    method = report["methods"]["dinov2"]
    threshold = method["threshold"]
    groups = lambda kind: [[x["record"] for x in rows] for rows in method[kind+"_scores_by_source_group"].values()]
    pos,neg = groups("positive"),groups("negative")
    def rank(r):
        return sorted(r["candidates"],key=lambda c:c["cosine"], reverse=True)
    def hit(r):
        first,second,*_ = rank(r)
        return first["asset_id"] == r["expected_gallery"] and first["cosine"]>second["cosine"]
    positives = sum(pos,[])
    negatives = sum(neg,[])
    n = len(positives)
    payload = sum(r["watermark_present"] and r["expected_payload"]==r["decoded_payload"] for r in positives)
    top = sum(map(hit, positives))
    fp = sum(r["watermark_present"] for r in negatives)
    accepted = sum(all(hit(r) and rank(r)[0]["cosine"]>=threshold for r in group) for group in pos)
    wrong = sum(any(rank(r)[0]["cosine"]>=threshold for r in group) for group in neg)
    misses = [f"{r['source_asset_id']} → {rank(r)[0]['asset_id']} ({rank(r)[0]['cosine']:.6f})"
              for r in negatives if rank(r)[0]["cosine"]>=threshold]
    counts = method["test_counts"]
    if not (summary["run_id"] == report["test_run_id"] == RUN and report["source_groups_disjoint"]
            and config["tau_b"] == threshold and config["frozen"] and original["frozen"]
            and report["thresholds_sha256"] == PINS["experiments/thresholds/thresholds-v1.json"]
            and summary["negative_count"] == len(negatives) and summary["negative_watermark_detections"] == fp
            and n == sum(x["count"] for x in summary["by_transform"].values())
            and payload == sum(x["exact_payload_recovered"] for x in summary["by_transform"].values())
            and top == sum(x["dino_top1_checks"]["PASS"] for x in summary["by_transform"].values())
            and accepted==counts["true_accept"] and wrong==counts["false_accept"]
            and len(pos)==counts["positive_source_groups"] and len(neg)==counts["negative_source_groups"]
            and original["alpha"]==config["alpha"]==report["alpha"] and original["beta"]==config["beta"]==report["beta"]):
        raise ValueError("独立记录口径冲突")
    return {
        "payload":fraction(payload,n,"正例恢复"),
        "top":fraction(top,n,"正例唯一首位"),
        "negative":fraction(len(negatives)-fp,len(negatives),"负例未检出水印"),
        "tpr":binary(accepted/len(pos)>=report["beta"],f"正确接受 {accepted}/{len(pos)}，目标 ≥ {report['beta']:.0%}"),
        "far":binary(wrong/len(neg)<=report["alpha"],f"错误接受 {wrong}/{len(neg)} = {wrong/len(neg):.0%}，上限 {report['alpha']:.0%}。"+", ".join(misses)),
    }

