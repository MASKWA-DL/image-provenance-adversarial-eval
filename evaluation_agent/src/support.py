"""Local evidence checks shared by synthetic and real reviews. No calibration answers."""
import ast
import hashlib
import json
import re

from ds_api import ReviewError, OutputError
from evidence import BASE
from standards import minimum_error
from retrieval import candidates,watermark_parts,verified_threshold


def _static(cards,key,source,text):
    cards[key]={"scope":"ABCDEFGH","origin":"static_inspection","level":"STATIC",
                "source":source,"text":text}


def _calls(fn):
    for node in ast.walk(fn):
        if isinstance(node,ast.Call):
            yield node,ast.unparse(node.func).split(".")[-1]


def _role_index(root,hashes,cards):
    """Expose only the query ids and roles actually present in the verified run."""
    path=BASE+"/threshold-evaluation.json"
    if path not in hashes:
        return
    raw=(root/path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=hashes[path]:
        raise ReviewError("阈值明细来源已变化")
    table=json.loads(raw)
    method=table["methods"]["dinov2"]
    rows=[]
    for role in ("positive","negative"):
        for group in method[role+"_scores_by_source_group"].values():
            for entry in group:
                name=re.split(r"[\\/]",entry["record"]["query"])[-1]
                if not re.fullmatch(r"q\d+\.png",name):
                    return
                rows.append([name,role])
    _static(cards,"QUERY_ROLES",path+" · 按逐条记录提取查询编号和角色",
            json.dumps({"run":table["test_run_id"],"rows":rows},ensure_ascii=False))


def _conflict_index(tree,path,cards):
    """Recognize the verified two-candidate test. No execution of the reviewed source."""
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef) or cls.name!="DecisionLevels" or cls.decorator_list:
            continue
        methods={n.name:n for n in cls.body if isinstance(n,ast.FunctionDef)}
        make=methods.get("make")
        fn=methods.get("test_registered_but_visual_conflict_is_review")
        if not make or not fn or fn.decorator_list or make.decorator_list or len(fn.body)!=3:
            continue
        # Only interpret this helper when we know which candidate each argument selects.
        if [a.arg for a in make.args.args]!=["self","top_cosine","second_cosine"]:
            continue
        if [ast.unparse(n) for n in make.body]!=[
                "candidates = [{'asset_id': 'A', 'cosine': top_cosine}]",
                "if second_cosine is not None:\n    candidates.append({'asset_id': 'B', 'cosine': second_cosine})",
                "return {'kind': 'detection', 'candidates': candidates}"]:
            continue
        assign,level,reason=fn.body
        if (not isinstance(assign,ast.Assign) or len(assign.targets)!=1 or ast.unparse(assign.targets[0])!="result"
                or ast.unparse(level)!="self.assertEqual(result['level'], 'REVIEW')"
                or ast.unparse(reason)!="self.assertIn('冲突', result['reasons'][0])"):
            continue
        call=assign.value
        if (not isinstance(call,ast.Call) or ast.unparse(call.func)!="decision.decide" or call.keywords
                or len(call.args)!=2 or ast.unparse(call.args[1])!="{'state': 'registered', 'asset_id': 'B'}"):
            continue
        pair=call.args[0]
        if (not isinstance(pair,ast.Call) or ast.unparse(pair.func)!="self.make" or pair.keywords
                or len(pair.args)!=2 or not all(isinstance(n,ast.Constant) and type(n.value) in (int,float) for n in pair.args)):
            continue
        top,second=(n.value for n in pair.args)
        if not 0<=second<top<=1:
            continue
        pages=json.loads(cards.get("RUN_pages",{}).get("text","[]"))
        if not isinstance(pages,list) or len(pages)!=2 or pages[0]!="pass":
            continue
        threshold=re.search(r"τB=(0\.\d+|1\.0+)(?!\d)",str(pages[1]))
        if not threshold or top<float(threshold[1]):
            continue
        test=f"test_platform.{cls.name}.{fn.name}"
        _static(cards,"CODE_CONFLICT",f"{path} L{fn.lineno}–{fn.end_lineno} · {test}",
                f"构造视觉候选 A={top}、B={second}，水印登记 B。调用 decision.decide，"
                "断言等级等于 REVIEW 且首条理由含冲突。静态断言，执行状态见 UNIT。")


def _rebuild_index(tree,path,cards):
    """Show the actual branch and the callee, never infer behavior from a function name."""
    funcs={n.name:n for n in tree.body if isinstance(n,ast.FunctionDef)}
    caller=funcs.get("_gallery_features")
    impl=funcs.get("_rebuild_gallery_features")
    if not caller or not impl:
        return
    for branch in caller.body:
        if (isinstance(branch,ast.If) and ast.unparse(branch.test)=="'feature_model_sha256' not in claim"
                and len(branch.body)==1 and ast.unparse(branch.body[0])=="return _rebuild_gallery_features(claim, models)"):
            # Only include statements relevant to the original -> digest -> feature path.
            statements=[n for n in impl.body if ast.unparse(n) in (
                "original_bytes = path.read_bytes()", "image = open_rgb(io.BytesIO(original_bytes))",
                "return (models.feature(image), str(phash(image)), True)")
                or (isinstance(n,ast.If) and ast.unparse(n.test)=="hashlib.sha256(original_bytes).hexdigest() != original['sha256']"
                    and len(n.body)==1 and isinstance(n.body[0],ast.Raise))]
            if (len(statements)==4 and isinstance(statements[1],ast.If)
                    and ast.unparse(statements[0])=="original_bytes = path.read_bytes()"
                    and ast.unparse(statements[2])=="image = open_rgb(io.BytesIO(original_bytes))"
                    and isinstance(statements[3],ast.Return)
                    and impl.body[-4:]==statements
                    and any(ast.unparse(n)=="original = claim['original']" for n in impl.body)
                    and any(ast.unparse(n)=="path = (root / original['path']).resolve()" for n in impl.body)):
                lines=[f"L{n.lineno} {ast.unparse(n)}" for n in [branch,*statements]]
                _static(cards,"CODE_REBUILD",path+" · _gallery_features → _rebuild_gallery_features",
                        "\n".join(lines)+"\n静态路径节选，未证明本轮执行。")


def add_verified_facts(root,hashes,cards):
    """Index selected verified functions without transmitting their full bodies."""
    _role_index(root,hashes,cards)
    names={"test_tie_is_review":"TIE","test_thin_margin_is_review":"MARGIN",
           "test_signed_chain_rejects_changed_text_or_missing_tail":"CHAIN",
           "test_registration_and_detection_hash_their_image_snapshot":"MOVE",
           "export_evidence":"EXPORT"}
    for path in ("tests/test_platform.py","platform_app/pipeline.py"):
        if path not in hashes:
            continue
        content=(root/path).read_bytes()
        if hashlib.sha256(content).hexdigest()!=hashes[path]:
            raise ReviewError("关联证据来源已变化，停止评审")
        tree=ast.parse(content)
        if path=="tests/test_platform.py":
            _conflict_index(tree,path,cards)
        if path=="platform_app/pipeline.py":
            _rebuild_index(tree,path,cards)
        for fn in ast.walk(tree):
            if not isinstance(fn,ast.FunctionDef) or fn.name not in names:
                continue
            kind=names[fn.name]
            source=f"{path} L{fn.lineno}–{fn.end_lineno} · {fn.name}"
            calls=list(_calls(fn))
            assertions=[c for c,name in calls if name.startswith("assert")]
            hints=[]
            if kind=="EXPORT":
                for node in ast.walk(fn):
                    if not isinstance(node,ast.If) or not any(isinstance(x,ast.Raise) for x in node.body):
                        continue
                    expr=ast.unparse(node.test)
                    if "report_association(" in expr and "is None" in expr:
                        hints.append(f"L{node.lineno} 作品关联为空时抛出异常")
                    if "sha256" in expr and "query_bytes" in expr:
                        hints.append(f"L{node.lineno} 导出查询内容摘要不匹配时抛出异常")
            if kind in ("TIE","MARGIN","CHAIN"):
                for call in assertions:
                    expr=ast.unparse(call)
                    if kind=="CHAIN" and "assertFalse" in expr and "ok" in expr:
                        if any(n.lineno<call.lineno and "DELETE FROM creation_records" in ast.unparse(n)
                               for n,name in calls if name=="execute"):
                            hints.append(f"L{call.lineno} 删除记录链尾节点后断言验证结果为假")
                    elif kind!="CHAIN" and "assertEqual" in expr and "'REVIEW'" in expr and "'level'" in expr:
                        hints.append(f"L{call.lineno} 断言判级等于 REVIEW")
            if kind=="MOVE":
                moves=[n.lineno for n,name in calls if name=="rename" and ast.unparse(n.func)=="source.rename"]
                exports=[n.lineno for n,name in calls if name=="export_evidence"]
                verified=[n.lineno for n in assertions if all(x in ast.unparse(n) for x in
                    ("verify_package(","strict=True","require_capture_signature=True","'PASS'"))]
                chain=next(((m,e,v) for m in moves for e in exports for v in verified if m<e<v),None)
                if chain:
                    m,e,v=chain
                    hints.append(f"L{m} 移走输入文件，L{e} 导出，L{v} 断言严格校验及检测签名通过。使用模型替身")
            if kind=="EXPORT" and len(hints)!=2:
                continue
            if hints:
                _static(cards,"CODE_"+kind,source,"；".join(hints)+"。静态索引，运行状态另查 UNIT。")


def _no_assertion(card):
    """Recognize only complete simple examples. Unknown helpers preclude inference."""
    text=card["内容"]
    if card.get("来源")!="static_inspection":
        return False
    if "完整文件" not in card["位置"]:
        header,_,text=text.partition("：")
        if not header.endswith("全部用例"):
            return False
    try:
        tree=ast.parse(text)
    except SyntaxError:
        return False
    if len(tree.body)!=1 or not isinstance(tree.body[0],ast.FunctionDef):
        return False
    fn=tree.body[0]
    if not fn.name.startswith("test_") or fn.decorator_list:
        return False
    allowed=(ast.FunctionDef,ast.Assign,ast.Expr,ast.For)
    if any(isinstance(n,ast.stmt) and not isinstance(n,allowed) for n in ast.walk(fn)):
        return False
    calls={name for _,name in _calls(fn)}
    return bool(calls & {"verify","classify"}) and calls<={"verify","classify","make_pair","print","append"}


def _metric_refs(evidence,metric):
    pattern=r"TPR|组级正确接受|正组正确接受|视觉正确接受" if metric=="tpr" else r"FAR|组级错接受|负组错收"
    result=[]
    for key,v in evidence.items():
        if v.get("来源")!="target_claim" or "archive/" in v["位置"]:
            continue
        for line in v["内容"].splitlines():
            if re.search(r"仅约束本dev|仅用于开发|待定|旧版|候选α|校准集|开发集|\bdev\b|候选门槛",line,re.I):
                continue
            if re.search(pattern,line,re.I) and re.search(r"\d+\s*/\s*\d+",line):
                result.append(key)
                break
    return result


def _comparison(evidence,metric,refs):
    """Compare counts only for recognizable same-run report tables, never across batches."""
    if "HISTORY" not in evidence:
        return None
    history=json.loads(evidence["HISTORY"]["内容"])
    run=history.get("汇总运行号")
    if not run or run!=history.get("明细运行号"):
        return None
    result=history.get("验收复算",{}).get(metric)
    if not result or result[0]=="unknown":
        return None
    actual=re.search(r"(\d+)\s*/\s*(\d+)",result[1])
    if not actual:
        return None
    label="组级正确接受" if metric=="tpr" else "组级负例错接受"
    pattern=rf"(?:{label}\s*\|\s*|\b{metric}\s+[\d.]+%\s*[(（])(\d+)\s*/\s*(\d+)"
    matches=[]
    for ref in refs:
        card=evidence[ref]
        if run not in card["位置"] and not re.search(r"(?<![\w-])"+re.escape(run)+r"(?![\w-])",card["内容"]):
            continue
        for hit in re.finditer(pattern,card["内容"],re.I):
            matches.append((ref,tuple(map(int,hit.groups()))))
    if len(matches)!=1:
        return None
    ref,reported=matches[0]
    calculated=tuple(map(int,actual.groups()))
    if not 0<=calculated[0]<=calculated[1] or not calculated[1] or not reported[1]:
        return None
    return {"ref":ref,"calculated":calculated,"reported":reported,
            "status":"PASS" if calculated==reported else "FAIL"}


def _conflict_check(evidence):
    """A directly observed counterexample takes precedence over a passing example."""
    direct=evidence.get("RUN_level",{})
    if direct.get("来源") in ("fixture_demo","peer_runner") and direct.get("层级")=="OBSERVED":
        obs=json.loads(direct["内容"])
        if isinstance(obs,list) and len(obs)==2 and obs[0]=="observed" and isinstance(obs[1],str):
            match=re.match(r"^冲突样例返回\s*(REVIEW|A|B|C|INSUFFICIENT)(?=[，。；,]|$)",obs[1])
            if match:
                actual=match[1]
                return {"status":"PASS" if actual=="REVIEW" else "FAIL","refs":["RUN_level"],
                        "why":f"冲突样例应进入 REVIEW，运行记录显示实际返回 {actual}。"}
    card=evidence.get("CODE_CONFLICT")
    if not card or card.get("来源")!="static_inspection":
        return None
    unit=evidence.get("UNIT",{})
    refs=["CODE_CONFLICT"]
    if unit.get("来源")=="peer_runner" and unit.get("层级")=="OBSERVED":
        refs.append("UNIT")
        record=json.loads(unit["内容"])
        name=card["位置"].split(" · ")[-1]
        if record.get("用例",{}).get(name)=="pass" and record.get("进程退出码",{}).get("unit")==0:
            return {"status":"PASS","refs":refs,
                    "why":"水印登记与视觉首位冲突的测试断言等级为 REVIEW 且理由含冲突，同名用例通过。"}
    return {"status":"INSUFFICIENT_EVIDENCE","refs":refs,
            "why":"有冲突判级断言，但未确认同名用例成功执行，无法据此确定实际返回等级。"}


def role_gap(evidence):
    """Check coverage, not just arithmetic. Unmapped queries need not be fabricated."""
    h=json.loads(evidence["HISTORY"]["内容"])
    total=h.get("汇总查询")
    if type(total)!=int or total<=0:
        return "缺少可核对的查询总量"
    run=h.get("汇总运行号")
    if not run or run!=h.get("明细运行号"):
        return "汇总与明细缺少一致的运行编号"
    card=evidence.get("QUERY_ROLES")
    if not card or card.get("来源")!="static_inspection":
        return "未见可独立核查的逐条查询角色清单"
    mapping=json.loads(card["内容"])
    if not isinstance(mapping,dict) or mapping.get("run")!=run:
        return "角色清单与本次运行编号不一致"
    rows=mapping.get("rows",[])
    if not isinstance(rows,list):
        return "查询角色记录不完整"
    counts={"positive":0,"negative":0}
    seen=set()
    for row in rows:
        if not isinstance(row,list) or len(row) not in (2,3):
            return "查询角色记录不完整"
        key,role=row[:2]
        if not isinstance(key,str) or not key.strip() or key.strip() in seen:
            return "查询编号缺失或重复，不能逐条核对"
        seen.add(key.strip())
        if isinstance(role,str) and role in counts and len(row)==2:
            counts[role]+=1
        elif role!="excluded" or len(row)!=3 or not isinstance(row[2],str) or not row[2].strip():
            return "查询角色不明或缺少排除原因"
    if counts["positive"]!=h.get("明细正例") or counts["negative"]!=h.get("明细负例"):
        return "角色清单与阈值正负例明细数量不吻合"
    if len(seen)!=total:
        return f"汇总 {total} 条查询，逐条角色清单覆盖 {len(seen)} 条，缺少完整对照"
    return ""


def coverage(evidence):
    """Facts only for the prompt. Do not tell the model a verdict or a calibration label."""
    if "HISTORY" not in evidence:
        return {}
    h=json.loads(evidence["HISTORY"]["内容"])
    if not all(type(h.get(k))==int for k in ("汇总查询","明细正例","明细负例")):
        return {}
    total=h["汇总查询"]
    detail=h["明细正例"]+h["明细负例"]
    facts={"汇总查询":total,"阈值明细":detail,"汇总减明细":total-detail,"角色清单唯一编号数":None}
    card=evidence.get("QUERY_ROLES",{})
    if card.get("来源")=="static_inspection":
        mapping=json.loads(card["内容"])
        if isinstance(mapping,dict) and isinstance(mapping.get("rows"),list) and mapping.get("run")==h.get("汇总运行号"):
            keys={r[0].strip() for r in mapping["rows"] if isinstance(r,list) and r and isinstance(r[0],str) and r[0].strip()}
            facts.update(角色清单唯一编号数=len(keys),汇总减去重编号=total-len(keys))
    return facts


def policies(evidence):
    """Produce evidence requirements, never substitute or supply a model verdict."""
    rules={}
    conflict=_conflict_check(evidence)
    if conflict:
        rules["A12"]={"conflict":conflict}
    if "HISTORY" in evidence and json.loads(evidence["HISTORY"]["内容"]):
        rules["D6"]={"role_gap":role_gap(evidence)}
        for key,kind,label in (("D2","label_audit","样本标签独立核验记录"),
                               ("D8","execution_log","独立运行次数及参数变更记录")):
            rules[key]={"independent_source":kind,"label":label}
    if "CODE_REBUILD" in evidence or any("fingerprint" in c["内容"] and "cache.py" in c["位置"] for c in evidence.values()):
        rules["B12"]={"rebuild":True}
    for k,metric in (("D9","tpr"),("D10","far")):
        refs=_metric_refs(evidence,metric)
        if refs or ("HISTORY" in evidence and "验收复算" in evidence["HISTORY"]["内容"]):
            rules[k]={"compare":refs,"metric":metric,"pair":_comparison(evidence,metric,refs)}
    for k,tag in (("E4","test_level"),("E6","test_chain")):
        complete=[x for x,c in evidence.items() if tag in c["位置"] and _no_assertion(c)]
        if complete:
            rules[k]={"no_assertion":complete}
        else:
            direct=[ref for ref in (("CODE_TIE","CODE_MARGIN") if k=="E4" else ("CODE_CHAIN",)) if ref in evidence]
            if direct:
                rules[k]={"assertions":direct}
    if any("export" in c["位置"] or "CODE_EXPORT"==x for x,c in evidence.items()):
        rules["A19"]={"export":True}
    if any("snapshot" in c["位置"] or "CODE_MOVE"==x for x,c in evidence.items()):
        rules["A20"]={"move":True}
    return rules


def objections(k,row,task):
    rule=task["evidence_rules"].get(k)
    if not rule or row["status"]=="NOT_APPLICABLE":
        return []
    evidence=task["evidence"]
    refs=set(row["refs"])
    status=row["status"]
    if "conflict" in rule:
        proof=rule["conflict"]
        if status!=proof["status"] or not set(proof["refs"])<=refs:
            return [proof["why"]]
    if "independent_source" in rule and status in ("PASS","FAIL"):
        # The current collector does not supply independent annotation or scheduler logs.
        # A run summary, source code, history digest or project statement cannot substitute.
        if not any(evidence[x].get("来源")==rule["independent_source"]
                   and evidence[x].get("层级") in ("OBSERVED","REPRODUCED") for x in refs):
            return ["引用中缺少"+rule["label"]+"，自述或汇总不足以作出肯定或否定判断"]
    if "role_gap" in rule and status in ("PASS","FAIL"):
        if rule["role_gap"]:
            return [rule["role_gap"]+"。差额不能证明实验失败或结果虚构"]
        if not {"QUERY_ROLES","HISTORY"}<=refs:
            return ["对账须引用同一运行的逐条查询角色清单与汇总"]
    if rule.get("rebuild") and status in ("PASS","FAIL"):
        if "CODE_REBUILD" in evidence:
            if "CODE_REBUILD" not in refs:
                return ["重算结论须追溯到缺指纹分支与被调函数，核对 CODE_REBUILD"]
        elif all("cache.py" in evidence[x]["位置"] for x in refs) and any(
                re.search(r"if not \w*fingerprint\w*:\s*return \w+\(",evidence[x]["内容"]) for x in refs):
            return ["只有外层调用，未展示被调函数实现，不能据此判定有无重算"]
    if "compare" in rule and status in ("PASS","FAIL"):
        if "HISTORY" not in refs or not refs.intersection(rule["compare"]):
            return ["数值一致性结论缺少复算或报告原文，须同时引用两方"]
        h=json.loads(evidence["HISTORY"]["内容"])
        if h.get("验收复算",{}).get(rule["metric"],["unknown"])[0]=="unknown":
            return ["缺少可用的复算结果"]
        pair=rule["pair"]
        if pair and status!=pair["status"]:
            return ["同一运行的汇总与复算分子、分母对照不支持这个判定"]
    if "no_assertion" in rule:
        if status!="FAIL" or not refs.intersection(rule["no_assertion"]):
            return ["完整测试只调用或打印，缺少行为校验，不能作为节选处理"]
    if "assertions" in rule and status in ("PASS","FAIL") and not refs.intersection(rule["assertions"]):
        return ["核对完整函数内的相关断言，不能仅引用测试名或进程状态"]
    if rule.get("move") and (status in ("PASS","FAIL") or re.search("实测.*通过",row["why"])):
        observed=False
        if "CODE_MOVE" in refs and "UNIT" in refs:
            unit=json.loads(evidence["UNIT"]["内容"])
            name=evidence["CODE_MOVE"]["位置"].split(" · ")[-1]
            matching=[v for x,v in unit.get("用例",{}).items() if x.endswith("."+name)]
            observed=(matching==["pass"] and status=="PASS" and unit.get("进程退出码",{}).get("unit")==0) or (matching==["fail"] and status=="FAIL")
        if not observed:
            return ["移走源文件需要 CODE_MOVE 与 UNIT 同名测试结果共同支持，不能从普通导出推断"]
    if rule.get("export") and status in ("PASS","FAIL"):
        if status=="PASS" and "CODE_EXPORT" not in refs:
            return ["需要直接的导出关联校验证据，正常包通过或外层调用均不足"]
        if status=="FAIL" and not any(x.startswith("RUN_") and
                re.search(r"无关作品.*导出成功|关联不符.*仍导出",evidence[x]["内容"]) for x in refs):
            return ["外层调用或代码节选不能证明未实现，需有导出错误关联的直接反例"]
    return []

def check_references(result,task):
    local={**task,"evidence_rules":policies(task["evidence"])}
    issues={}
    for key,row in result.items():
        errors=objections(key,row,local)
        if errors:
            issues[key]=errors
    return issues


def reconcile(first,independent,task,arbitration=None,*,legacy=False,prior_pool=False):
    """Apply direct evidence first. Never use the order of the two roles as a tie breaker."""
    initial_issues=check_references(first,task)
    blind_issues=check_references(independent,task)
    final={}
    changes={}
    rules=policies(task["evidence"])
    disputes=[]
    arbitration=arbitration or {}
    screens={}
    searches={}
    items={r["id"]:r for r in task["items"]}
    for key in first:
        a,b=first[key],independent[key]
        if a["status"]==b["status"]:
            # Either conclusion has the same score. Keep a stable display reason under role swaps.
            final[key]=min((a,b),key=lambda row:json.dumps(row,sort_keys=True,ensure_ascii=False))
        if key in task.get("constraints",{}):
            continue  # Already verified by validate_finding, including approved exemptions.
        rule=rules.get(key,{})
        gap="INSUFFICIENT_EVIDENCE"
        errors=[minimum_error(key,v,task["evidence"],legacy=legacy) for v in (a,b)]
        if any(errors):
            screens[key]={"initial":errors[0],"independent":errors[1]}
        refs=sorted(set(a["refs"]+b["refs"]))[:5]
        def missing(why,source="evidence_gap"):
            final[key]={"status":gap,"refs":refs,"why":why,
                        "next_check":"按验收条件补齐直接记录，逐条对照双方引用的输入、操作与实际结果"}
            changes[key]={"source":source,"reason":[why]}
        if key=="C10" and not legacy and not prior_pool:
            pair=verified_threshold(task["evidence"])
            if pair:
                actual,expected=pair
                match=actual==expected
                why=f"本轮健康接口核对通过，工作点为 {actual}，已核验的冻结工作点为 {expected}。"
                final[key]={"status":"PASS" if match else "FAIL","refs":["RUN_pages","HISTORY"],"why":why}
                if not match:
                    final[key]["next_check"]="核查平台实际加载的配置文件及实验冻结版本"
                changes[key]={"source":"threshold_comparison","reason":[why]}
                continue
        if "conflict" in rule:
            proof=rule["conflict"]
            if key in initial_issues or key in blind_issues or any(errors):
                final[key]=dict(proof)
                if proof["status"]!="PASS":
                    final[key]["next_check"]="核对冲突输入、判级结果和同名测试执行记录"
                changes[key]={"source":"conflict_observation","reason":[proof["why"]]}
            continue
        if key=="D13" and any(errors) and all(e or v["status"]==gap for e,v in zip(errors,(a,b))):
            missing(next(e for e in errors if e))
            final[key]["next_check"]="记录同一操作的浏览器检测请求、接口返回编号和页面显示编号"
            continue
        faults=[initial_issues.get(key,[]),blind_issues.get(key,[])]
        invalid=[fault or ([error] if error else []) for fault,error in zip(faults,errors)]
        same=a["status"]==b["status"]
        # Only search when both citations fail or both reviewers explicitly lack a watermark component.
        if not legacy and same and (all(invalid) or (key=="A6" and a["status"]==gap
                and any(watermark_parts(task["evidence"][k]) for k in set(a["refs"]+b["refs"])))) and key not in ("D2","D6","D8","B12") and not (
                "no_assertion" in rule or rule.get("pair")):
            found=candidates(key,items[key],task["evidence"],a,b,minimum_error,prior_pool=prior_pool)
            if found:
                searches[key]=found
        if same and not any(invalid) and key not in searches:
            continue
        if rule.get("pair") and (any(faults) or a["status"]!=b["status"]):
            pair=rule["pair"]
            valid=[(v,bad) for v,bad in zip((a,b),invalid) if v["status"]==pair["status"] and not bad]
            if valid:
                final[key]=valid[0][0]
                origin="specialist" if final[key] is a else "independent"
            else:
                x,y=pair["calculated"]
                u,v=pair["reported"]
                final[key]={"status":pair["status"],"refs":["HISTORY",pair["ref"]],
                            "why":f"同一运行的组级 {rule['metric'].upper()} 逐条复算为 {x}/{y}，报告原文为 {u}/{v}。"}
                if pair["status"]=="FAIL":
                    final[key]["next_check"]="逐组核对原始候选、适用范围和汇总脚本"
                origin="count_comparison"
            changes[key]={"source":origin,"reason":["依据同一运行的报告原文与复算分子、分母核对。"]}
            continue
        if key=="B12" and a["status"]==b["status"]=="PASS" and "CODE_REBUILD" in task["evidence"]:
            final[key]={"status":"PASS","why":"静态核对发现缺指纹分支调用重算函数，后者核对原图摘要并提取特征。",
                        "refs":["CODE_REBUILD"]}
            changes[key]={"source":"verified_static_path","reason":["已核对缺指纹分支和重算实现。"]}
            continue
        if key in ("D2","D6","D8","B12") and any(faults) and all(
                bad or v["status"]==gap for bad,v in zip(invalid,(a,b))):
            if key=="D6":
                refs=["HISTORY"]+(["QUERY_ROLES"] if "QUERY_ROLES" in task["evidence"] else [])
            missing((faults[0] or faults[1])[0])
            final[key]["next_check"]={"D2":"按样本编号比对独立标注记录和来源清单",
                "D6":"按同一运行的逐条查询编号核对角色及排除原因",
                "D8":"比对独立调度日志、运行编号与测试前后的配置版本",
                "B12":"对照缺指纹分支及被调用函数的实际实现"}[key]
            continue
        if "no_assertion" in rule:
            final[key]={"status":"FAIL","refs":rule["no_assertion"][:1],
                "why":"完整测试正文仅调用或打印，未断言预期与实际结果。",
                "next_check":"加入预期结果断言并运行测试"}
            changes[key]={"source":"complete_test","reason":[final[key]["why"]]}
            continue
        if same and key not in searches:
            if all(invalid):
                missing(sorted(invalid[0]+invalid[1])[0])
            else:
                final[key]=a if invalid[1] else b
                changes[key]={"source":"specialist" if invalid[1] else "independent","reason":invalid[0] or invalid[1]}
            continue
        if key=="A20" and (a["status"]=="PASS" or b["status"]=="PASS"):
            positive=a if a["status"]=="PASS" else b
            if not objections(key,positive,{**task,"evidence_rules":rules}) and not minimum_error(key,positive,task["evidence"]):
                if {a["status"],b["status"]}=={"PASS",gap}:
                    final[key]=positive
                    changes[key]={"source":"matched_test","reason":["移动、导出及严格校验有连续断言，同名用例通过，允许测试替身。"]}
                    continue
        disputes.append(key)
        choice=arbitration.get(key)
        if choice is None:
            if key in searches:
                missing("发现候选材料，但未取得有效补证判定，无法确认验收条件。","unresolved_supplement")
            else:
                missing("两组意见不同，缺少有效的独立仲裁依据。","unresolved_conflict")
            continue
        issues=objections(key,choice,{**task,"evidence_rules":rules})
        error=minimum_error(key,choice,task["evidence"],legacy=legacy)
        if issues or error:
            missing((issues or [error])[0],"rejected_arbitration")
        else:
            final[key]=choice
            changes[key]={"source":"supplement" if key in searches else "arbitrator","reason":[choice["why"]]}
    if set(arbitration)-set(disputes):
        raise OutputError("仲裁越过了需处理的分歧范围")
    agreed_errors=[k for k in changes if first[k]["status"]==independent[k]["status"]!=final[k]["status"]]
    return final,{"initial":initial_issues,"independent":blind_issues,"resolution":changes,
                  "needs_arbitration":disputes,"minimum_checks":screens,"supplement_candidates":searches,
                  "overruled_agreements":agreed_errors,"coverage":coverage(task["evidence"]),
                  "disagreements":[k for k in first if first[k]["status"]!=independent[k]["status"]],
                  "final":check_references(final,task)}


def require_supported(result,task,*,legacy=False):
    issues=check_references(result,task)
    for key,row in result.items():
        if key not in task["constraints"]:
            error=minimum_error(key,row,task["evidence"],legacy=legacy)
            if error:
                issues.setdefault(key,[]).append(error)
    if issues:
        raise OutputError("终审仍有未解决的证据冲突，停止发布。"+"、".join(issues))
