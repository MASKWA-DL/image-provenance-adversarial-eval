"""Offline regression for missed citations, calibration isolation and repeatable results."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import course
import deepseek as ds
import replay
import test_course
from ds_api import ReviewError
from output_format import decode_opinions
from scenario import scenario
from support import reconcile,require_supported
from standards import minimum_error
from test_arbitration import vote,GAP


class RecoveryChecks(unittest.TestCase):
    def setUp(self):
        self.task=ds.packet(scenario(),"ABCDEFGH")

    def test_missed_source_is_not_a_free_pass(self):
        for status in ("PASS",GAP):
            side={"A6":vote(status,"RUN_wm")}
            before,log=reconcile(side,side,self.task)
            self.assertEqual(log["supplement_candidates"],{"A6":["S10_2"]})
            self.assertEqual(log["needs_arbitration"],["A6"])
            self.assertEqual(before["A6"]["status"],GAP)
            self.assertEqual(log["disagreements"],[])
            invalid,log=reconcile(side,side,self.task,{"A6":vote("PASS","RUN_wm")})
            self.assertEqual(invalid["A6"]["status"],GAP)
            self.assertEqual(log["resolution"]["A6"]["source"],"rejected_arbitration")
            final,log=reconcile(side,side,self.task,{"A6":vote("PASS","S10_2")})
            self.assertEqual(final["A6"]["status"],"PASS")
            self.assertEqual(log["resolution"]["A6"]["source"],"supplement")
            require_supported(final,self.task)
            self.assertEqual(side["A6"]["refs"],["RUN_wm"])

    def test_wrong_variant_and_self_report_not_used(self):
        e=self.task["evidence"]
        side={"A6":vote("PASS","RUN_wm")}
        e["S10_2"]["内容"]='encoder = TrustMarkX(schema=1); assert len(bits)==61 # TrustMarkQ(schema=1)'
        e["S01_1"]["内容"]="encoder = TrustMarkQ(schema=1); assert len(bits)==61"
        final,audit=reconcile(side,side,self.task)
        self.assertEqual(final["A6"]["status"],GAP)
        self.assertEqual(audit["supplement_candidates"],{})
        self.assertTrue(minimum_error("A6",vote("PASS","S10_2","S01_1"),e))

    def test_claim_only_is_never_a_final_basis(self):
        weak={"B2":vote("PASS","S02_1")}
        good={"B2":vote("PASS","S03_3")}
        task={**self.task,"items":[x for x in self.task["items"] if x["id"]=="B2"]}
        ds.validate(weak,task,preliminary=True)
        with self.assertRaises(ValueError):
            ds.validate(weak,task)
        with self.assertRaises(ReviewError):
            require_supported(weak,task)
        for a,b in ((weak,good),(good,weak)):
            final,audit=reconcile(a,b,task)
            self.assertEqual(final,good)
            self.assertFalse(audit["needs_arbitration"])
        with self.assertRaises(ValueError):
            ds.validate({"B2":vote("PASS","MADE_UP")},task,preliminary=True)

    def test_missing_commas_only_between_complete_answers(self):
        for obj in ({"A1":vote("PASS","X"),"A2":vote("PASS","Y")},
                    {"review":[["A1","PASS","示例",["X"],""],["A2","PASS","示例",["Y"],""]]}):
            raw=json.dumps(obj)
            damaged=raw.replace('}, "A2"', '} "A2"').replace('], ["A2"', '] ["A2"')
            fixed,positions=decode_opinions(damaged)
            self.assertEqual(fixed,obj)
            self.assertEqual(len(positions),1)
        for bad in ('{"A1":{} "A1":{}}','{"A1":{"refs":["X" "Y"]}}',
                    '{"A1":{"status":"PASS" "why":"错"}}','{"A1":{}','{"A1":{},}'):
            with self.assertRaises(ValueError):
                decode_opinions(bad)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_broken_calibration_does_not_skip_blind_or_poison_replay(self):
        class Broken(test_course.Client):
            def complete(self,role,system,payload):
                raw=super().complete(role,system,payload)
                if self.phase=="calibration" and role=="测试文档":
                    return '{"E1":{"status":'
                return raw
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            client=Broken()
            out=test_course.CourseTests().simulate_run(root,client)
            calibration=json.loads((out/"calibration.json").read_bytes())
            self.assertEqual((calibration["total"],calibration["rechecked"]),(24,24))
            self.assertEqual(calibration["arbiter"]["correct"],6)
            self.assertFalse(calibration["passed"])
            self.assertIn("测试文档",calibration["error"])
            with patch.object(replay,"REPORTS",root):
                self.assertTrue(replay.replay(out.name,ds.packet,ds.validate).exists())

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_repaired_separator_logged(self):
        class Repair(test_course.Client):
            def complete(self,role,system,payload):
                raw=super().complete(role,system,payload)
                if role=="测试文档":
                    return raw.replace('}, "E2"', '} "E2"')
                return raw
        with tempfile.TemporaryDirectory() as td:
            out=test_course.CourseTests().simulate_run(Path(td),Repair())
            for name in ("report.json","calibration.json"):
                data=json.loads((out/name).read_bytes())
                self.assertEqual(len(data["format_repairs"]["format-测试文档"]["positions"]),1)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_recovery_on_snapshot_and_replay(self):
        class Missed(test_course.Client):
            def complete(self,role,system,payload):
                raw=super().complete(role,system,payload)
                if self.phase!="project":
                    return raw
                data=json.loads(raw)
                if role=="功能复现":
                    data["A6"]=vote("PASS","S20_3","S19_2","RUN_wm")
                if role=="工程质量":
                    data["B2"]=vote("PASS","S13_1","S16_1","S22_1")
                if role=="交叉复核":
                    for row in data["review"]:
                        if row[0]=="A6":
                            row[:]=["A6","PASS","仅引部分证据",["RUN_wm","S20_3"],""]
                        if row[0]=="B2":
                            row[:]=["B2","PASS","仅有架构文档",["S06_2"],""]
                if role=="独立仲裁":
                    data["A6"]=vote("PASS",*payload["补证候选"]["A6"])
                return json.dumps(data)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            client=Missed()
            out=test_course.CourseTests().simulate_run(root,client)
            r=json.loads((out/"report.json").read_bytes())
            self.assertEqual(client.attempts,12)
            self.assertEqual(r["arbitration"]["requested"],["A6"])
            self.assertIn("S13_2",r["supplement_candidates"]["A6"])
            self.assertEqual(r["resolution"]["A6"]["source"],"supplement")
            self.assertEqual(r["resolution"]["B2"]["source"],"specialist")
            self.assertEqual(r["disagreements"],[])
            self.assertIn("检索候选",(out/"report.html").read_text("utf8"))
            with patch.object(replay,"REPORTS",root):
                path=replay.replay(out.name,ds.packet,ds.validate)
                self.assertEqual(r["automatic_score"],json.loads(path.with_suffix(".json").read_bytes())["weighted_after_checks"])

    def test_page_http_success_alone_does_not_show_configuration(self):
        e=self.task["evidence"]
        row=vote("PASS","RUN_pages","S07_1")
        self.assertTrue(minimum_error("C10",row,e))
        e["RUN_pages"]["内容"]='["pass","HTTP 200，τB=0.91"]'
        e["S07_1"]["内容"]="冻结工作点为 0.91"
        self.assertIsNone(minimum_error("C10",row,e))
        e["S07_1"]["内容"]="冻结工作点为 0.919"
        self.assertTrue(minimum_error("C10",row,e))


    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_c10_pinned_pair_strict_match_and_mismatch(self):
        from retrieval import verified_threshold
        task=ds.packet(course.check_bundle(course.select_snapshot(None)),"ABCDEFGH")
        e=task["evidence"]
        a={"C10":vote("PASS","RUN_pages")}
        b={"C10":vote(GAP,"RUN_pages")}
        pair=verified_threshold(e)
        self.assertEqual(pair[0],pair[1])
        for sides in ((a,b),(b,a)):
            final,log=reconcile(*sides,task)
            self.assertEqual(log["resolution"]["C10"]["source"],"threshold_comparison")
            self.assertEqual(final["C10"]["status"],"PASS")
            self.assertEqual(final["C10"]["refs"],["RUN_pages","HISTORY"])
            require_supported(final,task)
        hist=json.loads(e["HISTORY"]["内容"])
        hist["阈值"]=0.91
        e["HISTORY"]["内容"]=json.dumps(hist)
        final,log=reconcile(a,a,task)
        self.assertEqual(final["C10"]["status"],"FAIL")
        require_supported(final,task)
        hist["明细运行号"]="wrong"
        e["HISTORY"]["内容"]=json.dumps(hist)
        self.assertIsNone(verified_threshold(e))

    def test_original_references_never_evicted_by_keywords(self):
        from retrieval import candidates
        e=self.task["evidence"]
        e["RUN_pages"]["内容"]='["pass","τB=0.91"]'
        e["S07_1"]["内容"]="冻结工作点为 0.91"
        for n in range(30):
            e["extra"+str(n)]={**e["S07_1"],"内容":"平台加载的工作点与冻结实验配置一致"}
        row=vote("PASS","RUN_pages")
        item=next(x for x in self.task["items"] if x["id"]=="C10")
        refs=candidates("C10",item,e,row,row,minimum_error)
        self.assertEqual(set(refs),{"RUN_pages","S07_1"})

    def test_arbitrator_can_only_repair_followup(self):
        from types import SimpleNamespace
        import arbitration
        answer={"A13":vote("FAIL","RUN_level"),"B14":vote("FAIL","INVENTED")}
        del answer["A13"]["next_check"]
        client=SimpleNamespace(complete=lambda *args:json.dumps(answer))
        with tempfile.TemporaryDirectory() as td:
            votes,errors=arbitration.request(client,"",self.task,list(answer),answer,answer,Path(td),ds.validate)
            self.assertIn("next_check",votes["A13"])
            self.assertEqual(votes["A13"]["refs"],["RUN_level"])
            self.assertNotIn("B14",votes)
            self.assertIn("证据键",errors["B14"])
            log=json.loads((Path(td)/"followup-独立仲裁.json").read_bytes())
            self.assertEqual(log["criteria"],["A13"])

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_role_pointers_come_from_supplied_sources(self):
        from retrieval import citation_map
        task=ds.packet(course.check_bundle(course.select_snapshot(None)),"ABCDEFGH")
        e=task["evidence"]
        pointers=citation_map(["A6"],e)
        self.assertEqual(pointers["A6"]["变体初始化源码"],["S13_2"])
        self.assertEqual(pointers["A6"]["载荷位数"],["RUN_wm"])
        del e["S13_2"]
        self.assertEqual(citation_map(["A6"],e)["A6"]["变体初始化源码"],[])

    def test_missed_call_path_coaching_has_no_key_or_model_answer(self):
        from experience import extract,plan
        case={"role":"工程质量","case":"K5","criterion":"B12","correct":False,
              "actual":{"why":"EXAMPLE_UNTRUSTED"}}
        events=extract({"cases":[case],"regressions":[{**case,"role":"交叉复核回查"}]})
        self.assertIn(("工程质量","call_path"),events)
        self.assertIn(("交叉复核","call_path"),events)
        hints=plan({"test":events})["hints"]
        for forbidden in ("B12","EXAMPLE_UNTRUSTED","K5"):
            self.assertNotIn(forbidden,str(hints))
        self.assertFalse(hints["测试文档"])
        self.assertIn("被调用函数",str(hints["工程质量"]))
