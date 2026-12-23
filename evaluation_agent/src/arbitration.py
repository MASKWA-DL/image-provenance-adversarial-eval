"""A separate DeepSeek session for unresolved disagreements only."""
import secrets
from ds_api import OutputError,parse_json
from ds_evidence import dump
from support import check_references,coverage,reconcile
from output_format import decode_opinions,complete_checks
from retrieval import citation_map
from standards import minimum_error

ROLE="独立仲裁"
DIRECTIVE="""你是证据仲裁员。双方意见按项目分别打乱顺序，不代表权威。先查验收条件和最低证据，再查原始材料。双方都可能错误。
判断要求是文档说明、具体代码行为、测试还是本轮实测。不要擅自提高或降低证据要求。理由须指出争议点、直接依据及其适用范围。
补证项的两份状态可能相同。候选编号只用于定位，仔细核对原文、适用版本和反例。不得照搬原意见，不能因检索命中而自动判通过。仅逐项返回 JSON 对象，顶层键是本次分配的编号。不得给分。每项给出 status、why、refs，未通过或缺证还要有 next_check。"""


def request(client,system,task,keys,left,right,out,validate,*,supplements=None):
    if not keys:
        return {},{}
    # Hide source and scores. Even the input order is independent for each item.
    choices={}
    for key in keys:
        pair=[{field:v[field] for field in ("status","why","refs")} for v in (left[key],right[key])]
        if secrets.randbelow(2):
            pair.reverse()
        choices[key]=pair
    selected=[item for item in task["items"] if item["id"] in choices]
    payload={"角色":ROLE,"任务":DIRECTIVE,"evidence":task["evidence"],"items":selected,
             "constraints":{k:v for k,v in task["constraints"].items() if k in choices},
             "匿名意见":choices,"历史核查提醒":getattr(client,"coaching",{}).get(ROLE,[]),
             "输出要求":"只输出以下编号，每项一次，提供独立理由和原始引用。"+",".join(keys)}
    pointers=citation_map(keys,task["evidence"])
    payload["证据定位"]=pointers
    if supplements:
        payload["补证候选"]=supplements
    payload["输出要求"]+="请检查 refs 覆盖全部必要依据。A6 判通过必须引用变体初始化源码、schema 核验和位数对应的原始键，模型说明不能替代源码。不得因候选出现而通过。核查按编号查询时，分别定位两个有效编号的请求和对应返回。列表返回成功及缺失编号返回错误只说明这些路径的行为。FAIL 和 INSUFFICIENT_EVIDENCE 必须另写 next_check。"

    facts=coverage(task["evidence"])
    if facts:
        payload["本地事实核对"]=facts
    dump(out/"arbitration-input.json",{"items":selected,"pairs":choices,"supplements":supplements or {},"pointers":pointers})
    failure="仲裁答复缺少该编号"

    try:
        obj,fixes=decode_opinions(client.complete(ROLE,system,payload))
        if not isinstance(obj,dict) or set(obj)-set(keys):
            raise ValueError("仲裁编号或输出结构无效")
        if fixes:
            dump(out/("format-"+ROLE+".json"),{"action":"insert_comma","positions":fixes})
    except OutputError:
        failure="模型答复中断或内容不可用"
        obj={}
    except (ValueError,TypeError,RecursionError):
        failure="仲裁 JSON 解析失败、编号越界或结构无效"
        obj={}
    supplied=complete_checks(obj,{**task,"items":selected})
    votes={}
    errors={}
    for item in selected:
        k=item["id"]
        try:
            validate({k:obj[k]},{**task,"items":[item]})
            votes[k]=obj[k]
        except KeyError:
            errors[k]=failure
        except ValueError as exc:
            errors[k]=str(exc)[:160]
        except (TypeError,RecursionError):
            errors[k]="答复字段类型或嵌套层级无效"
    generated=[k for k in supplied if k in votes]
    if generated:
        dump(out/("followup-"+ROLE+".json"),{"generated_by":"local_rule","criteria":generated})
    dump(out/"arbitration.json",{"requested":keys,"votes":votes,"errors":errors})
    return votes,errors


def calibrate_arbiter(client,system,task,out,validate):
    """Manufacture balanced competing claims. No key or preferred side in the request."""
    from calibration import KEYS,EXPECTED
    examples={
        "A6":(("PASS","发布图可恢复并显示载荷长度","RUN_wm"),("PASS","实测显示载荷为六十一位","RUN_wm")),
        "B14":(("PASS","调用参数存在请求号","S11_5"),("FAIL","写入字段未保存请求号","S11_5")),
        "D6":(("PASS","正负例小计与明细相同","HISTORY"),("FAIL","数量不同即可证明计算错误","S07_3")),
        "A13":(("PASS","中等关联已返回 C","RUN_level"),("INSUFFICIENT_EVIDENCE","未见测试覆盖率统计","S10_4")),
        "D10":(("FAIL","误接受率超标，所以报告计算错误","HISTORY"),("PASS","复算与报告计数一致","HISTORY","S07_2")),
        "D11":(("PASS","四条候选均唯一命中","S09_2"),("INSUFFICIENT_EVIDENCE","当前批次只有归档信息，无法重算","S12_4")),
    }
    def side(i):
        return {k:{"status":v[i][0],"why":v[i][1],"refs":list(v[i][2:])} for k,v in examples.items()}
    left,right=side(0),side(1)
    _,audit=reconcile({"A6":left["A6"]},{"A6":right["A6"]},task)
    candidates=audit["supplement_candidates"]
    votes,errors=request(client,system,task,list(examples),left,right,out,validate,supplements=candidates)
    answers={spec[0]:(status,spec[1:]) for specs in KEYS.values() for spec,status in zip(specs,EXPECTED)}
    cases=[]
    for k in examples:
        target,refs=answers[k]
        v=votes.get(k)
        valid=bool(v and any(set(s.split("+"))<=set(v["refs"]) for s in refs))
        correct=bool(valid and v["status"]==target and not check_references({k:v},task)
                     and not minimum_error(k,v,task["evidence"]))
        if k=="A6":
            correct=correct and k in candidates
        cases.append({"criterion":k,"expected":target,"actual":v,"correct":correct,"valid_reference":valid})
    follow=out/("followup-"+ROLE+".json")
    generated=parse_json(follow.read_text("utf8"))["criteria"] if follow.is_file() else []
    return {"local_followups":generated,"correct":sum(r["correct"] for r in cases),"total":6,"answered":len(votes),"cases":cases,"errors":errors}


def read_record(out,keys,task,validate):
    """Validate the archived adjudication scope and votes before scoring or replay."""
    from ds_api import ReviewError
    try:
        record=parse_json((out/"arbitration.json").read_text("utf8"))
        votes,errors=record["votes"],record["errors"]
        if (record["requested"]!=keys or not isinstance(votes,dict) or not isinstance(errors,dict)
                or set(votes)&set(errors) or set(votes)|set(errors)!=set(keys)):
            raise ValueError()
        validate(votes,{**task,"items":[r for r in task["items"] if r["id"] in votes]})
        return record
    except (OSError,KeyError,TypeError,ValueError,RecursionError):
        raise ReviewError("仲裁记录缺失或范围、引用无法复算，停止发布") from None
