"""Offline checks of symmetric resolution, calibration and archived judgments."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import arbitration
import course
import deepseek
import replay
from ds_api import ReviewError
from scenario import scenario
from standards import standards,minimum_error
from support import reconcile
from test_course import Client
import test_course

GAP="INSUFFICIENT_EVIDENCE"


def vote(status,*refs):
    row={"status":status,"why":"离线模拟的依据","refs":list(refs)}
    if status in ("FAIL",GAP):
        row["next_check"]="检查原始材料"
    return row


class DisputeClient(Client):
    def complete(self,role,system,payload):
        result=json.loads(super().complete(role,system,payload))
        if self.phase=="project" and role in ("测试文档",arbitration.ROLE):
            result["G1"]=vote("PASS","S04_1","S04_2")
        return json.dumps(result)


class ArbitrationTests(unittest.TestCase):
    def setUp(self):
        self.fixture=scenario()
        self.task=deepseek.packet(self.fixture,"ABCDEFGH")

    def test_same_cards_and_minimum_for_every_role(self):
        expected=standards(self.fixture["items"])
        self.assertEqual(len(expected),100)
        for scope,_ in deepseek.ROLES.values():
            packet=deepseek.packet(self.fixture,scope)
            self.assertEqual(packet["evidence"],self.task["evidence"])
            for item in packet["items"]:
                self.assertTrue(item["最低证据"])
                self.assertEqual(item["最低证据"],expected[item["id"]])
                self.assertNotIn("满分",item)
        with self.assertRaises(ReviewError):
            standards(self.fixture["items"][:-1])

    def test_neither_side_is_preferred(self):
        for a,b in (("PASS",GAP),("FAIL",GAP),("PASS","FAIL")):
            one,two=({"G1":vote(x,"S13_1")} for x in (a,b))
            for left,right in ((one,two),(two,one)):
                final,audit=reconcile(left,right,self.task)
                self.assertEqual(audit["needs_arbitration"],["G1"])
                self.assertEqual(final["G1"]["status"],GAP)
                for status in ("PASS","FAIL",GAP):
                    judge={"G1":vote(status,"S13_1")}
                    final,audit=reconcile(left,right,self.task,judge)
                    self.assertEqual(final,judge)
                    self.assertEqual(audit["resolution"]["G1"]["source"],"arbitrator")
                final,audit=reconcile(left,right,self.task,{"G1":vote("PASS","UNIT")})
                self.assertEqual(final["G1"]["status"],GAP)
                self.assertEqual(audit["resolution"]["G1"]["source"],"rejected_arbitration")
                with self.assertRaises(ReviewError):
                    reconcile(left,right,self.task,{"G2":vote("PASS","S13_1")})

    def test_browser_needs_matching_observation(self):
        e=self.task["evidence"]
        for status in ("PASS","FAIL"):
            rows={"D13":vote(status,"RUN_pages","S05_1")}
            self.assertEqual(reconcile(rows,rows,self.task)[0]["D13"]["status"],GAP)
        record={"kind":"browser_detection","route":"/api/detection","operation_id":"one",
                "request_id":"d1","response_id":"d1","displayed_id":"d1"}
        for display,expected in (("d1","PASS"),("d2","FAIL")):
            e["RUN_browser"]={"层级":"OBSERVED","来源":"peer_runner","位置":"浏览器",
                "内容":json.dumps({**record,"displayed_id":display})}
            for status in ("PASS","FAIL"):
                rows={"D13":vote(status,"RUN_browser")}
                final,_=reconcile(rows,rows,self.task)
                self.assertEqual(final["D13"]["status"],expected if status==expected else GAP)

    def test_irrelevant_observation_is_insufficient(self):
        for key,ref in (("A4","RUN_pages"),("A6","RUN_wm"),("A13","RUN_upload"),
                        ("A16","RUN_pages"),("A17","RUN_verify"),("F7","RUN_verify"),("F8","UNIT")):
            self.assertTrue(minimum_error(key,vote("PASS",ref),self.task["evidence"]),key)

    def test_anonymity_partial_and_invalid_votes(self):
        keys=["G1","G2"]
        left={k:vote("PASS","S13_1") for k in keys}
        right={k:vote(GAP,"S13_1") for k in keys}
        class Partial:
            def complete(inner,role,system,payload):
                self.assertEqual(set(payload["匿名意见"]),set(keys))
                self.assertEqual([item["id"] for item in payload["items"]],keys)
                for key,pair in payload["匿名意见"].items():
                    self.assertTrue(all(set(v)=={"status","why","refs"} for v in pair))
                    self.assertEqual(pair[0]["status"],GAP if key=="G1" else "PASS")
                return json.dumps({"G1":left["G1"],"G2":vote("PASS","nonexistent")})
        with tempfile.TemporaryDirectory() as td,patch.object(arbitration.secrets,"randbelow",side_effect=[1,0]):
            votes,errors=arbitration.request(Partial(),"",self.task,keys,left,right,Path(td),deepseek.validate)
            self.assertEqual(votes,{"G1":left["G1"]})
            self.assertEqual(set(errors),{"G2"})
            final,audit=reconcile(left,right,self.task,votes)
            self.assertEqual(final["G2"]["status"],GAP)
            self.assertEqual(audit["resolution"]["G2"]["source"],"unresolved_conflict")

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_invalid_arbiter_calibration_is_nonblocking_and_recorded(self):
        class Invalid(DisputeClient):
            def complete(self,role,system,payload):
                answer=super().complete(role,system,payload)
                return "{}" if role==arbitration.ROLE else answer
        with tempfile.TemporaryDirectory() as td:
            client=Invalid()
            out=test_course.CourseTests().simulate_run(Path(td),client)
            r=json.loads((out/"report.json").read_bytes())
            self.assertEqual(r["calibration"]["status"],"incomplete")
            self.assertFalse(r["calibration"]["passed"])
            self.assertEqual(r["calibration"]["arbiter"]["answered"],0)
            self.assertIn({"role":arbitration.ROLE,"rule":"arbitration"},r["experience"]["added"])
            self.assertEqual(r["resolution"]["G1"]["source"],"unresolved_conflict")
            self.assertEqual(next(x for x in r["items"] if x["id"]=="G1")["score"],0)
            self.assertEqual(client.attempts,12)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_formal_arbitration_and_replay(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            client=DisputeClient()
            out=test_course.CourseTests().simulate_run(root,client)
            self.assertEqual(client.attempts,12)
            r=json.loads((out/"report.json").read_bytes())
            self.assertEqual(r["dispute_summary"]["通过 → 证据不足"]["count"],1)
            self.assertEqual(r["arbitration"]["requested"],["G1"])
            self.assertEqual(r["resolution"]["G1"]["source"],"arbitrator")
            self.assertEqual(r["calibration"]["arbiter"]["correct"],6)
            self.assertIn("独立仲裁 · 通过",(out/"report.html").read_text("utf8"))
            for phase,role,system,task in client.requests:
                if role==arbitration.ROLE:
                    self.assertEqual(len(task["items"]),6 if phase=="calibration" else 1)
                    self.assertFalse({"expected","初审","答案","满分"} & set(task))
                    self.assertEqual(set(task["匿名意见"]),{r["id"] for r in task["items"]})
            with patch.object(replay,"REPORTS",root):
                path=replay.replay(out.name,deepseek.packet,deepseek.validate)
                self.assertEqual(json.loads(path.with_suffix(".json").read_bytes())["weighted_after_checks"],r["automatic_score"])
                record=r["arbitration"]
                record["votes"]["G1"]["why"]="改写已存仲裁理由"
                course.dump(out/"arbitration.json",record)
                with self.assertRaisesRegex(ReviewError,"历史仲裁"):
                    replay.replay(out.name,deepseek.packet,deepseek.validate)
