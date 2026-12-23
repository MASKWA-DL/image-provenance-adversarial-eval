"""Offline tests of weights, evidence requirements and report consistency."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import course
import scoring
from ds_api import ReviewError
from ds_evidence import rubric, dump, HERE
from deepseek import packet
from scenario import scenario
from support import reconcile, require_supported


class WeightedTests(unittest.TestCase):
    def setUp(self):
        self.items=rubric()
        self.version=course.contract()[0]["version"]
        self.cfg=scoring.policy(self.items,self.version)
        self.all_pass={r["id"]:{"status":"PASS"} for r in self.items}

    def apply(self,**changes):
        votes={**self.all_pass,**{k:{"status":v} for k,v in changes.items()}}
        return scoring.score(self.items,self.all_pass,votes,self.cfg)

    def test_either_target_has_same_effect_without_double_penalty(self):
        self.assertEqual(self.apply()[2],100)
        for key in ("C11","C12"):
            rows,_,pct,counts=self.apply(**{key:"FAIL"})
            self.assertEqual(pct,95)
            self.assertEqual(counts["FAIL"],{"count":1,"weight":5})
            self.assertTrue(all(r["score"]==r["满分"] for r in rows if r["id"].startswith("D")))
        self.assertEqual(self.apply(C11="FAIL",C12="FAIL")[2],90)

    def test_weighted_denominator_and_gap(self):
        rows,t,pct,b=self.apply(C12="FAIL",F10="NOT_APPLICABLE",D2="INSUFFICIENT_EVIDENCE")
        self.assertEqual(t,{"满分":98.5,"得分":92,"失分":6.5})
        self.assertEqual(pct,93.4)
        self.assertEqual(b["INSUFFICIENT_EVIDENCE"]["weight"],1.5)
        self.assertEqual(next(r for r in rows if r["id"]=="F10")["满分"],0)
        with self.assertRaises(ReviewError):
            self.apply(**{k:"NOT_APPLICABLE" for k in self.all_pass})

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_reject_invalid_or_changed_policy(self):
        data=course.check_bundle(course.select_snapshot(None))
        folder=course.select_snapshot(None)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            path=out/"test.json"
            frozen=course.freeze(folder,out,data,"",{})
            with patch.object(scoring,"POLICY",path):
                for value in (True,-1,0,0.4,1.5):
                    dump(path,{**self.cfg,"weights":{**self.cfg["weights"],"A1":value}})
                    with self.assertRaises(ReviewError):
                        scoring.policy(self.items,self.version)
                dump(path,{**self.cfg,"weights":{**self.cfg["weights"],"A1":0.5,"A2":1}})
                self.assertTrue(scoring.policy(self.items,self.version))
                with self.assertRaises(ReviewError):
                    course.verify_freeze(folder,out,frozen)

    def test_public_table_matches_frozen_weights(self):
        html=(HERE/"docs/评价表与计分规则.html").read_text("utf8")
        weights=re.findall(r"<td><b>([A-H]\d+)</b></td><td>.*?</td><td>([0-9.]+)</td>",html)
        self.assertEqual(len(weights),100)
        self.assertEqual({k:float(v) for k,v in weights},self.cfg["weights"])

    def test_same_run_counts_verify_accuracy_separately_from_goal(self):
        task=packet(scenario(),"ABCDEFGH")
        raw={"D10":{"status":"PASS","why":"两者数字相同","refs":["HISTORY","S07_2"]}}
        self.assertEqual(reconcile(raw,raw,task)[0],raw)
        card=task["evidence"]["S07_2"]
        card["内容"]=card["内容"].replace("50% (2/4)","25% (1/4)")
        final,audit=reconcile(raw,raw,task)
        self.assertEqual(final["D10"]["status"],"FAIL")
        self.assertEqual(audit["resolution"]["D10"]["source"],"count_comparison")
        require_supported(final,task)

    def test_different_judgments_require_supported_resolution(self):
        task=packet(scenario(),"ABCDEFGH")
        for a,b in (("PASS","FAIL"),("FAIL","PASS")):
            left={"G1":{"status":a,"refs":["S13_1"]}}
            right={"G1":{"status":b,"refs":["S13_1"]}}
            final,log=reconcile(left,right,task)
            self.assertEqual(final["G1"]["status"],"INSUFFICIENT_EVIDENCE")
            self.assertEqual(log["resolution"]["G1"]["source"],"unresolved_conflict")

    def test_self_report_cannot_establish_external_verification(self):
        task=packet(scenario(),"ABCDEFGH")
        for key,ref in (("D2","S12_1"),("D8","S12_2")):
            for status in ("PASS","FAIL"):
                votes={key:{"status":status,"refs":[ref,"HISTORY"]}}
                final,_=reconcile(votes,votes,task)
                self.assertEqual(final[key]["status"],"INSUFFICIENT_EVIDENCE")
