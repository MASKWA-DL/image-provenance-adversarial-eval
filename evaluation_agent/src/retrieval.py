"""Find possible missing citations in the same packet. Never assign a verdict."""
import re
import json
from decimal import Decimal
from itertools import combinations


def watermark_parts(card):
    """Look for a concrete implementation or observation, not requirements wording."""
    content=card["内容"]
    if card.get("来源")=="static_inspection" and card.get("层级")=="STATIC":
        path=card["位置"].split(" ")[0].replace("\\","/")
        if not path.endswith(".py") or path.startswith(("tests/","archive/")):
            return set()
        lines=[re.sub(r"^\s*(?:\d+\s+)?","",s).split("#",1)[0] for s in content.splitlines()]
        content="\n".join(lines)
        parts=set()
        if re.search(r"""(?:Local)?TrustMark\([^)\n]*\bmodel_type\s*=\s*["']Q["']|TrustMarkQ\(""",content):
            parts.add("variant")
        if re.search(r"""(?:\bschema\s*=(?!=)|\bwatermark_schema["']?\)?\s*(?:!=|==))\s*1\b""",content):
            parts.add("schema")
        if re.search(r"(?:len\(\w+\)\s*==|PAYLOAD_BITS\s*=)\s*61\b",content):
            parts.add("length")
        return parts
    if card.get("来源") in ("peer_runner","fixture_demo") and card.get("层级") in ("OBSERVED","REPRODUCED"):
        if re.search(r"(?:载荷长度\s*61\b|发布图恢复\s*61\s*位|61\s*(?:bits?\b|位二进制载荷))",content,re.I):
            return {"length"}
    return set()


def verified_threshold(evidence):
    """Only compare a successful frozen health probe with the pinned same-run configuration."""
    pages=evidence.get("RUN_pages",{})
    archive=evidence.get("HISTORY",{})
    if (pages.get("来源")!="fixture_demo" or pages.get("层级")!="OBSERVED"
            or archive.get("来源")!="static_inspection" or archive.get("层级")!="STATIC"):
        return None
    try:
        probe=json.loads(pages["内容"])
        history=json.loads(archive["内容"],parse_float=Decimal)
    except (KeyError,ValueError,TypeError):
        return None
    if (not isinstance(probe,list) or len(probe)!=2 or probe[0]!="pass" or not isinstance(probe[1],str)
            or not isinstance(history,dict) or history.get("状态")!="4 份原件摘要一致且汇总已复算，未重新运行独立集"
            or not history.get("汇总运行号") or history.get("汇总运行号")!=history.get("明细运行号")):
        return None
    match=re.fullmatch(r"工作台与复核台 \[200, 200\]，状态 200，τB=(0\.\d+|1\.0+)",probe[1])
    expected=history.get("阈值")
    if not match or type(expected) not in (int,Decimal) or not 0<=expected<=1:
        return None
    return Decimal(match[1]),expected


def citation_map(keys,evidence):
    """Give the same source pointers to every role, without inferring a verdict."""
    result={}
    if "A6" in keys:
        parts={"variant":"变体初始化源码","schema":"格式检查源码","length":"载荷位数"}
        result["A6"]={label:sorted(k for k,c in evidence.items() if part in watermark_parts(c))
                      for part,label in parts.items()}
    if "C10" in keys:
        result["C10"]={"核对配置与实际值":[k for k in ("RUN_config","RUN_pages","HISTORY") if k in evidence]}
    return result


def matches_threshold(cards):
    """A page availability check counts only when it includes the actual working point."""
    values=[]
    for c in cards:
        if c.get("来源")=="fixture_demo" and c.get("层级")=="OBSERVED":
            values.extend(re.findall(r"τB=(0\.\d+|1\.0+)(?!\d)",c["内容"]))
    return len(values)==1 and any(
        c.get("来源")=="target_claim" and "工作点" in c["内容"] and "冻结" in c["内容"]
        and re.search(r"(?<![\d.])"+re.escape(values[0])+r"(?!\d)",c["内容"])
        for c in cards)


def terms(text):
    words=set(re.findall(r"[a-zA-Z][a-zA-Z0-9_]{2,}",text.lower()))
    for run in re.findall(r"[\u4e00-\u9fff]+",text):
        words.update(run[i:i+2] for i in range(len(run)-1))
    return words


def candidates(key,item,evidence,left,right,screen,*,prior_pool=False):
    """Return a small citation set for inspection, never add it to a model vote."""
    cited=set(left["refs"]+right["refs"])
    if key=="A6":
        parts={k:watermark_parts(v) for k,v in evidence.items()}
        refs=sorted((k for k in parts if parts[k]),key=lambda k:(k not in cited,k))
        need={"schema","variant","length"}
        # At most three distinct components, avoid enumerating arbitrary card subsets.
        selected=[]
        while need:
            best=max(refs,key=lambda k:len(parts[k]&need),default=None)
            if best is None or not parts[best]&need:
                return []
            selected.append(best)
            need-=parts[best]
        return selected if set(selected)-cited or all(set(selected)-set(v["refs"]) for v in (left,right)) else []
    # A name or keyword match never replaces an observation, a trace or provenance.
    from standards import MODES_BY_ID
    mode=MODES_BY_ID[key]
    if mode not in ("document","implementation","assertion","compare","history","observed","behavior"):
        return []
    query=terms(item["评审要求"])
    extra={"B2":("register_artwork","decide","build_package","export_evidence"),
           "A16":("get_artwork","get_detection","lookup_artwork","lookup_detection"),
           "C10":("工作点","τB=")}
    ranked=[]
    for ref,card in evidence.items():
        content=card["内容"]
        if not content.strip() or content.strip() in ("{}","[]","null"):
            continue
        rank=len(query & terms(content))+3*sum(term in content for term in extra.get(key,()))
        if rank>=2 or ref in cited or (ref=="HISTORY" and mode in ("history","compare")):
            ranked.append((rank,ref))
    pool=[k for _,k in sorted(ranked,key=lambda x:(-x[0],x[1]))[:10]]
    if not prior_pool:
        # The ten lexical hits are additions, never a limit on the original citations.
        anchors=set(cited)
        if key=="C10" and "RUN_pages" in evidence:
            anchors.add("RUN_pages")
            anchors.update(k for k,c in evidence.items() if matches_threshold([evidence["RUN_pages"],c]))
        pool=list(dict.fromkeys([*sorted(anchors),*pool]))
    if mode=="behavior" and "UNIT" in evidence and "UNIT" not in pool:
        pool.append("UNIT")
    for size in (1,2,3):
        for refs in combinations(pool,size):
            if not set(refs)-cited and any(set(refs)<=set(v["refs"]) for v in (left,right)):
                continue
            if not screen(key,{"status":left["status"],"refs":refs},evidence):
                return list(refs)
    return []
