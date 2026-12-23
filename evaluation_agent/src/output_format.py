"""Limited punctuation recovery. No quoting, field inference or answer synthesis."""
import json
import re
from ds_api import parse_json


def decode_opinions(raw):
    """Permit a missing separator only at the boundary between two complete answers."""
    fixes=[]
    while True:
        try:
            return parse_json(raw),fixes
        except json.JSONDecodeError as exc:
            if len(fixes)>=3 or exc.msg!="Expecting ',' delimiter":
                raise
            i=exc.pos
            left=raw[:i].rstrip()
            right=raw[i:]
            if not ((left.endswith("}") and re.match(r'"[A-H]\d{1,2}"\s*:\s*\{',right))
                    or (left.endswith("]") and re.match(r'\[\s*"[A-H]\d{1,2}"\s*,',right))):
                raise
            fixes.append(i-len(fixes))
            raw=raw[:i]+","+raw[i:]


def complete_checks(result,task):
    """Supply only missing follow-up text. Never repair a verdict, reason or reference."""
    supplied=[]
    if isinstance(result,dict):
        items={row["id"]:row for row in task["items"]}
        for k,v in result.items():
            if not isinstance(v,dict) or k not in items:
                continue
            step=v.get("next_check")
            if v.get("status") in ("FAIL","INSUFFICIENT_EVIDENCE"):
                if step is None or (isinstance(step,str) and not step.strip()):
                    v["next_check"]="核对「"+items[k]["评审要求"]+"」所对应的原始记录与引用，逐项比对预期和实际。"
                    supplied.append(k)
            elif "next_check" in v and (step is None or step==""):
                del v["next_check"]
    return supplied

