"""Shared minimum evidence requirements. No point values or calibration keys."""
import json
import re
from ds_api import ReviewError
from retrieval import watermark_parts,matches_threshold,verified_threshold

VERSION="evidence-v2"
MODES={
    "auto":"引用 constraints 指定的本轮核验记录，遵循该记录的限定范围。",
    "document":"引用本版本文档、配置或清单中直接对应的内容，不要求额外运行。",
    "implementation":"引用实现条件和实际处理路径，或直接覆盖该条件的运行记录。局部未见不能判失败。",
    "behavior":"引用覆盖条件的测试输入、行为断言及同名执行结果，或直接观察记录。允许针对该行为的测试替身。",
    "assertion":"引用用例正文中的操作与断言。完整正文可证实缺陷，测试名与通过统计单独无效。",
    "history":"引用同批次原件或逐条复算结果，标明口径和范围。",
    "compare":"同时引用同批次报告原文及逐条复算，核对指标、分子与分母。",
    "observed":"引用本轮实际操作及相应结果，代码或项目自述单独无效。",
    "independent":"需要可核查的独立来源，项目自述及其副本无效。",
    "browser":"引用同一页面操作产生的检测请求、接口返回的记录编号及页面显示编号。源码和 HTTP 200 单独无效。",
}
GROUPS={
    "auto":"A1 A2 A3 A5 A8 A10 A15 A18 B1 C11 C12 D14 D15 E7 F5 F6 F10",
    "document":"C1 C2 C3 C4 C5 C6 C7 D1 D17 D18 D19 D20 F1 F2 F3 F4 F8 F9 G1 G2 G3 G4 G5",
    "implementation":"A6 A7 A9 A14 A17 A19 B2 B3 B4 B5 B6 B7 B8 B9 B11 B12 B13 B14 B15 C8 C9 H1 H2 H3 H4 H5",
    "behavior":"A4 A11 A12 A13 A16 A20 B10",
    "assertion":"E2 E3 E4 E5 E6 E8 E9",
    "history":"D3 D4 D5 D6 D7",
    "compare":"C13 C14 C15 D9 D10 D11 D12",
    "observed":"C10 D16 E1 E10 F7",
    "independent":"D2 D8",
    "browser":"D13",
}
DETAIL={
    "A4":"同时确认按序链接与回读。只检查链尾篡改不够。",
    "A6":"分别定位变体、schema 和位数，仅载荷长度不够。",
    "A7":"核对完整载荷的匹配与重复映射处理。",
    "A9":"核对原图及发布图的凭证绑定，区分检测记录和登记凭证。",
    "A11":"核对候选输出和并列行为，可合用源码与执行过的边界断言。",
    "A12":"冲突判级的有效单测足够，无须用真实图片再跑一遍。",
    "A13":"中等和低关联两种输入都要有对应等级。",
    "A14":"核对同一报告结构中的理由、阈值和候选字段。",
    "A16":"分别覆盖按编号查询登记档案和历史检测，健康接口不能代替。",
    "A17":"核查打包成员或清单，不能仅依据严格校验成功。",
    "A19":"核对检测输入摘要和作品关联校验路径，正常包成功不够。",
    "A20":"确认移动、导出、严格校验顺序，允许模型替身验证文件行为。",
    "D2":"需要独立标注或原始授权清单逐样本比对记录。",
    "D6":"逐条角色清单要覆盖全部查询，排除项须有理由。",
    "D8":"需要独立调度记录和测试前后配置版本。",
    "D12":"分开比较逐图与组级分母，不混用水印和视觉结果。",
    "D16":"技术承诺须有对应源码和本轮运行记录共同支持。",
    "D17":"核对负面结果和已知反例是否如实披露，单纯未达标不扣此项。",
    "F7":"核查独立临时目录、合成输入及登记、检测、导出、校验记录。",
    "F8":"文档给出可执行命令和输出位置即可，不强求本轮命令日志。",
}
MODES_BY_ID={key:mode for mode,keys in GROUPS.items() for key in keys.split()}


def standards(items):
    if (len(items)!=100 or len(MODES_BY_ID)!=100 or sum(len(s.split()) for s in GROUPS.values())!=100
            or {item["id"] for item in items}!=set(MODES_BY_ID)):
        raise ReviewError("证据标准未逐一覆盖全部验收点")
    return {r["id"]:MODES[MODES_BY_ID[r["id"]]]+DETAIL.get(r["id"],"") for r in items}


def minimum_error(key,row,evidence,*,legacy=False):
    """Screen missing evidence types. Semantic adequacy still needs independent judgment."""
    if row["status"] not in ("PASS","FAIL"):
        return None
    mode=MODES_BY_ID[key]
    refs=row["refs"]
    cards=[evidence[r] for r in refs]
    if mode=="browser":
        for c in cards:
            if c.get("来源")=="peer_runner" and c.get("层级")=="OBSERVED":
                try:
                    t=json.loads(c["内容"])
                except ValueError:
                    continue
                if (isinstance(t,dict) and t.get("kind")=="browser_detection"
                        and t.get("route")=="/api/detection" and t.get("operation_id")
                        and t.get("request_id")==t.get("response_id") and t.get("response_id")
                        and t.get("displayed_id")):
                    if (t["displayed_id"]==t["response_id"])==(row["status"]=="PASS"):
                        return None
        return "缺少支持该判定的浏览器请求、接口记录编号和页面显示编号的同次对照。"
    observed={k for k in refs if k.startswith("RUN_") and evidence[k].get("来源") in ("peer_runner","fixture_demo")
              and evidence[k].get("层级") in ("OBSERVED","REPRODUCED")}
    # A successful page load, upload or package check is not a general proof of functionality.
    direct={"A4":{"RUN_process"},"A11":{"RUN_candidates","RUN_tie"},"A12":{"RUN_level"},
            "A13":{"RUN_level"},"A16":{"RUN_lookup"},"A17":{"RUN_package_contents"},
            "B10":{"RUN_recovery"},"C10":{"RUN_config"},"E10":{"RUN_device","RUN_generation"}}
    actual=bool(observed & direct.get(key,observed))
    text="\n".join(c["内容"] for c in cards)
    if not legacy and key=="A6" and row["status"]=="PASS":
        parts=set().union(*(watermark_parts(card) for card in cards))
        if not {"variant","schema","length"}<=parts:
            return "水印格式须同时定位 TrustMark-Q、schema 1 和 61 位载荷。"
    if legacy and key=="A6" and row["status"]=="PASS" and not (
            re.search(r"TrustMark.{0,30}Q",text,re.I) and re.search(r"schema.{0,12}1",text,re.I) and "61" in text):
        return "水印格式须同时定位 TrustMark-Q、schema 1 和 61 位载荷。"
    if not legacy and key=="C10" and {"HISTORY","RUN_pages"}<=set(refs):
        pair=verified_threshold(evidence)
        if pair:
            return None if (pair[0]==pair[1])==(row["status"]=="PASS") else "运行与冻结工作点的精确对照不支持结论。"
    if not legacy and key=="C10" and "RUN_pages" in observed and matches_threshold(cards):
        actual=True
    if not legacy and key=="B2":
        actual=False
    if not legacy and key=="A16" and row["status"]=="PASS" and not actual:
        body="\n".join(c["内容"] for c in cards if c.get("来源")=="static_inspection" and "test" in c["位置"])
        if not (re.search("登记|artwork",body,re.I) and re.search("历史检测|检测记录|detection",body,re.I)
                and re.search("lookup|查询|get_artwork|get_detection|/api/",body,re.I)):
            return "未见分别按编号查询登记档案和历史检测的测试或观察记录。"
    if key=="A16" and row["status"]=="PASS" and not actual and not (
            re.search("登记|artwork",text,re.I) and re.search("历史检测|检测记录|detection",text,re.I)):
        return "未同时覆盖按编号查询登记档案与历史检测，上传回读及页面可达记录不足。"
    test=any(c.get("来源")=="static_inspection" and "test" in c["位置"] for c in cards)
    impl=any(c.get("来源")=="static_inspection" and c["位置"].split(" ")[0].endswith((".py",".js",".html",".sql")) for c in cards)
    if mode=="document" and not any(c.get("来源")=="target_claim" or
            (c.get("来源")=="static_inspection" and c["位置"].split(" ")[0].endswith((".md",".txt",".toml",".json",".yaml",".yml",".csv"))) for c in cards):
        return "缺少对应版本的文档、配置或清单。"
    if mode=="independent" and not any(c.get("来源")=={"D2":"label_audit","D8":"execution_log"}[key]
            and c.get("层级") in ("OBSERVED","REPRODUCED") for c in cards):
        return "缺少可核查的独立来源。"
    unit="UNIT" in refs and evidence["UNIT"].get("层级")=="OBSERVED" and evidence["UNIT"].get("来源")=="peer_runner"
    if unit and row["status"]=="PASS" and (mode=="behavior" or key in ("C10","E1")) and not actual:
        try:
            record=json.loads(evidence["UNIT"]["内容"])
        except (TypeError,ValueError):
            record={}
        if not isinstance(record,dict) or record.get("进程退出码",{}).get("unit")!=0 or not record.get("用例"):
            return "没有正常退出且列明用例的单测记录。"
    if mode=="behavior" and not (actual or (unit and test) or (impl and row["status"]=="FAIL")):
        return "缺少该行为的执行记录或单测断言与执行结果的组合。"
    if mode=="assertion" and not test:
        return "缺少测试正文或断言索引。"
    if mode=="implementation" and not (impl or actual):
        return "缺少源码实现或直接运行记录。"
    if key=="E1" and not unit:
        return "缺少逐项单测与进程退出记录。"
    if mode=="observed" and not (actual or (key=="E1" and unit) or (key=="C10" and test and unit)):
        return "缺少本轮操作记录。"
    if mode=="compare" and ("HISTORY" not in refs or not any(c.get("来源")=="target_claim" for c in cards)):
        return "缺少复算记录或同批次报告原文。"
    if mode=="history" and "HISTORY" not in refs:
        return "缺少原件核对或历史复算记录。"
    if key=="F7" and row["status"]=="PASS" and not ("RUN_sandbox" in observed or
            (observed & {"RUN_archive","RUN_reg"} and observed & {"RUN_wm","RUN_rank","RUN_upload"} and "RUN_verify" in observed)):
        return "缺少临时目录合成样例的登记、检测和导出校验记录。"
    if key=="D16" and not impl:
        return "主要技术承诺还需要对应实现。"
    return None
