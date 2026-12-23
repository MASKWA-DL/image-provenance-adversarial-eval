"""Regression tests for false claims, unsupported deductions and truncated review output."""
import json
import sys
import unittest
from pathlib import Path
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from course import check_bundle,select_snapshot
from ds_api import ReviewError,parse_json
from deepseek import packet,expand_review
from scenario import scenario
from support import check_references,require_supported,reconcile,role_gap,coverage


def finding(status,*refs):
    return dict(status=status,refs=list(refs),why="离线回归记录")


class EvidenceChecks(unittest.TestCase):
    def setUp(self):
        self.task=packet(scenario(),"ABCDEFGH")

    def test_single_source_is_not_a_comparison(self):
        for refs in (["HISTORY"],["S07_2"],["HISTORY","S09_1"]):
            with self.assertRaises(ReviewError):
                require_supported({"D10":finding("PASS",*refs)},self.task)
        require_supported({"D10":finding("PASS","HISTORY","S07_2")},self.task)

    def test_conflict_outcome_follows_observation_not_prior_or_answer_key(self):
        evidence=self.task["evidence"]
        for observed,expected in (("REVIEW","PASS"),("A","FAIL"),("B","FAIL")):
            evidence["RUN_level"]["内容"]=json.dumps(["observed","冲突样例返回 "+observed])
            votes={"A12":finding("FAIL" if expected=="PASS" else "PASS","RUN_level")}
            final,audit=reconcile(votes,votes,self.task)
            self.assertEqual(final["A12"]["status"],expected)
            self.assertEqual(audit["overruled_agreements"],["A12"])
            self.assertNotEqual(final["A12"]["status"],votes["A12"]["status"])
            require_supported(final,self.task)
        evidence["RUN_level"]["来源"]="target_claim"
        self.assertFalse(check_references(votes,self.task))

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_conflict_test_requires_matching_case_and_successful_exit(self):
        task=packet(check_bundle(select_snapshot(None)),"ABCDEFGH")
        card=task["evidence"]["UNIT"]
        full=json.loads(card["内容"])
        name=task["evidence"]["CODE_CONFLICT"]["位置"].split(" · ")[-1]
        votes={"A12":finding("PASS","CODE_CONFLICT","UNIT")}
        require_supported(votes,task)
        for case,code in [({"unrelated":"pass"},0),({name:"fail"},0),({name:"pass"},1)]:
            card["内容"]=json.dumps({**full,"用例":case,"进程退出码":{"unit":code}})
            final,_=reconcile(votes,votes,task)
            self.assertEqual(final["A12"]["status"],"INSUFFICIENT_EVIDENCE")
            require_supported(final,task)

    def test_count_preview_never_assigns_missing_roles(self):
        e=self.task["evidence"]
        self.assertIsNone(coverage(e)["角色清单唯一编号数"])
        run=json.loads(e["HISTORY"]["内容"])["汇总运行号"]
        e["QUERY_ROLES"]={"来源":"static_inspection","内容":json.dumps({"run":run,
            "rows":[["q01","positive"],["q01 ","negative"],["q02","excluded","对照"]]})}
        self.assertEqual(coverage(e)["角色清单唯一编号数"],2)
        self.assertIn("重复",role_gap(e))
        e["QUERY_ROLES"]["内容"]=json.dumps({"run":"unrelated","rows":[]})
        self.assertIsNone(coverage(e)["角色清单唯一编号数"])

    def test_cannot_invent_a_move_or_infer_missing_logic(self):
        rows={"A19":finding("FAIL","S10_5"),"A20":finding("PASS","S10_6","UNIT")}
        self.assertEqual(set(check_references(rows,self.task)),set(rows))
        for row in rows.values():
            row["status"]="INSUFFICIENT_EVIDENCE"
        require_supported(rows,self.task)

    def test_no_assertion_requires_complete_body(self):
        rows={"E4":finding("INSUFFICIENT_EVIDENCE","S13_2"),"E6":finding("PASS","UNIT")}
        self.assertEqual(set(check_references(rows,self.task)),set(rows))
        self.task["evidence"]["S13_2"]["位置"]="tests/test_levels.py L11–12 节选"
        self.task["evidence"]["S13_4"]["内容"]+="\n    assert verdict is False"
        self.assertFalse(check_references(rows,self.task))

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_real_snapshot_has_direct_proof(self):
        original=check_bundle(select_snapshot(None))
        task=packet(original,"ABCDEFGH")
        rows={"A19":finding("PASS","CODE_EXPORT"),"A20":finding("PASS","UNIT","CODE_MOVE"),
              "E4":finding("PASS","CODE_TIE"),"E6":finding("PASS","CODE_CHAIN")}
        require_supported(rows,task)
        for card in ("CODE_TIE","CODE_CHAIN","CODE_EXPORT","CODE_MOVE"):
            self.assertEqual(task["evidence"][card]["层级"],"STATIC")
        task["evidence"]["UNIT"]["内容"]=json.dumps({"用例":{"unrelated":"pass"}})
        self.assertEqual(set(check_references(rows,task)),{"A20"})

    def test_review_must_not_overwrite_conflicts(self):
        with self.assertRaisesRegex(ValueError,"重复 JSON 字段 A20"):
            parse_json('{"A20":1,"A20":0}')
        task={"items":[{"id":"A20"}]}
        for bad in [[],[["A20","PASS"],["A20","PASS"]],[["A20","FAIL"]],[["bad","PASS"]]]:
            with self.assertRaises(ValueError):
                expand_review({"review":bad},task)
        with self.assertRaises(ValueError):
            expand_review({"review":[["A20","PASS"]]},task)
        old=deepcopy(task)
        out=expand_review({"review":[["A20","INSUFFICIENT_EVIDENCE","只见普通导出",["S10_6"],"移动后验证"]]},task)
        self.assertEqual(task,old)
        self.assertEqual(out["A20"]["status"],"INSUFFICIENT_EVIDENCE")

    def test_unmapped_queries_neither_a_pass_nor_a_defect(self):
        for status in ("PASS","FAIL"):
            raw={"D6":finding(status,"HISTORY","S07_3")}
            final,audit=reconcile(raw,raw,self.task)
            self.assertEqual(final["D6"]["status"],"INSUFFICIENT_EVIDENCE")
            self.assertEqual(audit["resolution"]["D6"]["source"],"evidence_gap")
            self.assertEqual(raw["D6"]["status"],status)
            require_supported(final,self.task)

    def test_mapping_must_be_unique_complete_and_same_run(self):
        evidence=self.task["evidence"]
        run=json.loads(evidence["HISTORY"]["内容"])["汇总运行号"]
        rows=[[str(i),"positive" if i<4 else "negative"] for i in range(8)]
        rows+=[["8","excluded","独立对照"],["9","excluded","独立对照"]]
        def install(r,values):
            evidence["QUERY_ROLES"]={"来源":"static_inspection","位置":"清单",
                "内容":json.dumps({"run":r,"rows":values})}
        install(run,rows)
        self.assertEqual(role_gap(evidence),"")
        verdict={"D6":finding("PASS","HISTORY","QUERY_ROLES")}
        require_supported(verdict,self.task)
        self.assertIn("D6",check_references({"D6":finding("PASS","HISTORY")},self.task))
        for r,values in [(run,rows[:-1]),(run,rows[:-1]+[rows[-2]]),("old",rows),
                         (run,rows[:-1]+[["9","excluded",""]]),(run,rows[:-1]+[["9","negative"]])]:
            install(r,values)
            self.assertIn("D6",check_references(verdict,self.task))

    def test_function_name_alone_is_neither_a_pass_nor_a_defect(self):
        for status in ("PASS","FAIL"):
            raw={"B12":finding(status,"S11_4")}
            final,_=reconcile(raw,raw,self.task)
            self.assertEqual(final["B12"]["status"],"INSUFFICIENT_EVIDENCE")

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_frozen_run_has_partial_roles_and_verified_rebuild(self):
        task=packet(check_bundle(select_snapshot(None)),"ABCDEFGH")
        raw={"B12":finding("PASS","S13_3","S27_3"),"D6":finding("PASS","HISTORY","S12_1")}
        final,audit=reconcile(raw,raw,task)
        self.assertEqual(final["B12"]["refs"],["CODE_REBUILD"])
        self.assertEqual(final["B12"]["status"],"PASS")
        self.assertIn("models.feature(image)",task["evidence"]["CODE_REBUILD"]["内容"])
        self.assertEqual(final["D6"]["status"],"INSUFFICIENT_EVIDENCE")
        self.assertIn("35",final["D6"]["why"])
        self.assertFalse(audit["final"])
        require_supported(final,task)

    def test_unsupported_blind_vote_does_not_override_supported_specialist(self):
        first={"D10":finding("PASS","HISTORY","S07_2")}
        other={"D10":finding("FAIL","HISTORY")}
        final,audit=reconcile(first,other,self.task)
        self.assertEqual(final,first)
        self.assertEqual(audit["disagreements"],["D10"])
        self.assertEqual(audit["resolution"]["D10"]["source"],"specialist")

if __name__=="__main__":
    unittest.main()
