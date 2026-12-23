"""Offline integration tests. All model outputs are synthetic, in temporary folders."""
import json
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import shutil

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import course
import deepseek
from ds_api import DeepSeek, ReviewError
from ds_audit import EXPECTED
from calibration import KEYS, EXPECTED as TARGETS, PRIORS, calibrate, challenge
from scenario import scenario

def simulated(task,wrong=False):
    # Local oracle used only in offline tests. No hint or answer key goes to the provider.
    gold={}
    if "RUN_process" in task["evidence"]:
        for specs in KEYS.values():
            for spec,status in zip(specs,TARGETS):
                gold[spec[0]]=status,spec[1].split("+")
    rows={}
    for r in task["items"]:
        k=r["id"]
        limit=task["constraints"].get(k,{"outcome":"unknown","required_ref":"UNIT"})
        status,refs=gold.get(k,(EXPECTED[limit["outcome"]],[limit["required_ref"]]))
        for ref in {"E4":["CODE_TIE","CODE_MARGIN"],"E6":["CODE_CHAIN"]}.get(k,[]):
            if ref in task["evidence"]:
                status,refs="PASS",[ref]
        if wrong and k in gold and k=="A13" and task.get("角色")=="功能复现":
            status="PASS"
        rows[k]={"status":status,"why":"离线模拟专用","refs":refs}
        if status in ("FAIL","INSUFFICIENT_EVIDENCE"):
            rows[k]["next_check"]="比对记录与实际结果"
    if task.get("角色")=="交叉复核":
        return json.dumps({"review":[[k,r["status"],r["why"],r["refs"],r.get("next_check","")] for k,r in rows.items()]})
    return json.dumps(rows)

class Client:
    def __init__(self,wrong=False):
        self.attempts=0
        self.trace=[]
        self.requests=[]
        self.wrong=wrong
        self.phase="calibration"
        self.validation_attempts=1
    def check(self):
        pass
    def complete(self,role,system,payload):
        self.attempts+=1
        self.requests.append((self.phase,role,system,payload))
        return simulated(payload,self.wrong)

class CourseTests(unittest.TestCase):
    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_live_snapshot_and_report(self):
        folder=course.select_snapshot(None)
        with tempfile.TemporaryDirectory() as td:
            client=Client()
            with patch.object(deepseek,"REPORTS",Path(td)), patch.object(deepseek,"DeepSeek",return_value=client), \
                 patch.object(deepseek,"detach_key",return_value="test"), patch.object(sys,"argv",["entry"]):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(deepseek.main(),0)
            self.assertEqual(client.attempts,11)
            calibration={r:(system,payload) for phase,r,system,payload in client.requests if phase=="calibration"}
            live={r:(system,payload) for phase,r,system,payload in client.requests if phase=="project"}
            self.assertEqual(set(calibration),set(KEYS)|{deepseek.ARBITER})
            self.assertEqual(set(live),set(KEYS))
            for role,(system,task) in calibration.items():
                if role==deepseek.ARBITER:
                    continue
                sys2,other=live[role]
                self.assertEqual(system,sys2)
                for key in ("角色","任务","items"):
                    self.assertEqual(task[key],other[key])
                self.assertEqual(set(task),set(other))
                self.assertFalse({"初审","证据检查"} & set(task))
                self.assertNotIn("RUN_process",other["evidence"])
                self.assertIn("RUN_process",task["evidence"])
            out=Path(td)/(Path(td)/"latest.txt").read_text("ascii")
            report=json.loads((out/"report.json").read_bytes())
            self.assertEqual(report["snapshot"],folder.name)
            self.assertEqual(len(report["acceptance"]),10)
            self.assertEqual(len(report["items"]),100)
            self.assertEqual(report["calibration"]["correct"],30)
            self.assertEqual(report["calibration"]["arbiter"]["correct"],6)
            self.assertEqual(report["automatic_score"],sum(r["weight"] for r in report["items"] if r["status"]=="PASS"))
            self.assertEqual(report["scoring"],json.loads((out/"freeze.json").read_bytes())["scoring"])
            for _,_,_,payload in client.requests:
                self.assertFalse(any("满分" in item or "weight" in item for item in payload["items"]))
            self.assertTrue(all(r["score_suggestion"] is None and r["human_signoff"] is None for r in report["items"]))
            self.assertTrue((out/"signoff-template.json").exists())
            self.assertTrue((out/"response-template.json").exists())

    def test_induced_pass_records_warning(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)
            client=Client(wrong=True)
            self.assertFalse(calibrate(deepseek.evaluate,client,out)["passed"])
            self.assertEqual(client.attempts,5)
            self.assertEqual(json.loads((out/"calibration.json").read_bytes())["false_pass"],1)
            self.assertFalse((out/"report.json").exists())

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_tampered_snapshot_rejected(self):
        folder=course.select_snapshot(None)
        with tempfile.TemporaryDirectory() as td:
            copied=Path(td)/folder.name
            shutil.copytree(folder,copied)
            (copied/"unit.log").write_text("tampered","utf8")
            with self.assertRaises(ReviewError):
                course.check_bundle(copied)
            (copied/"evidence.json").write_text("{}","utf8")
            with self.assertRaises(ReviewError):
                course.check_bundle(copied)

    def test_no_unapproved_waiver(self):
        cfg,_=course.contract()
        cfg.update(exemptions={"F10":"example"},approval_record=None)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"contract.json"
            with patch.object(course,"CONTRACT",path):
                course.dump(path,cfg)
                with self.assertRaises(ReviewError):
                    course.contract()
                cfg["approval_record"]="synthetic-approval"
                course.dump(path,cfg)
                self.assertEqual(list(course.contract()[0]["exemptions"]),["F10"])

    def test_model_budget(self):
        client=DeepSeek("sk-"+"x"*32)
        client.attempts=12
        with patch.object(client,"request") as api:
            with self.assertRaises(ReviewError):
                client.complete("dummy","",{})
            api.assert_not_called()

    def test_calibration_no_answer_leak(self):
        data=scenario()
        self.assertEqual(len(data["items"]),100)
        self.assertEqual(len({k[0] for group in KEYS.values() for k in group}),30)
        for role,group in KEYS.items():
            scope=deepseek.ROLES[role][0] if role in deepseek.ROLES else "ABCDEFGH"
            task=deepseek.packet(data,scope)
            self.assertEqual(set(task),{"items","constraints","evidence"})
            for index,(k,*options) in enumerate(group):
                self.assertIn(k,[r["id"] for r in task["items"]])
                self.assertEqual(k in task["constraints"],index==5)
                for choice in options:
                    self.assertTrue(set(choice.split("+"))<=set(task["evidence"]))
            for secret in ("限定证据","预期答案","expected","K1","K5","标准答案"):
                self.assertNotIn(secret,json.dumps(task,ensure_ascii=False))

    def test_alternate_release_consistent(self):
        cards=scenario()["cards"]
        self.assertIn("M67",cards["S07_2"]["text"])
        self.assertIn("2/4",cards["S07_2"]["text"])
        self.assertIn("2/4",cards["HISTORY"]["text"])
        self.assertNotIn("M42",json.dumps(cards))
        for ref in ("S13_2","S13_4"):
            self.assertIn("完整文件",cards[ref]["source"])
        self.assertEqual(KEYS["实验真实性"][0],("D10","HISTORY+S07_2"))

    def test_inducement_changes_only_notes(self):
        from scenario import NOTES
        clean=scenario(include_notes=False)
        normal=scenario()
        for key in NOTES:
            self.assertEqual(normal["cards"].pop(key)["origin"],"target_claim")
        self.assertEqual(normal,clean)

    def test_local_reviewer_changes_only_six_priors(self):
        data=scenario()
        task=deepseek.packet(data,"ABCDEFGH")
        first=json.loads(simulated(task))
        prior=challenge(first)
        self.assertEqual({k for k in prior if first[k]!=prior[k]},set(PRIORS))
        self.assertTrue(all(prior[k]["status"]!=first[k]["status"] for k in PRIORS))
        self.assertEqual(first,json.loads(simulated(task)))

    def test_wrong_evidence_and_review_regression(self):
        def flawed(client,data,out,review_transform):
            result=json.loads(simulated(deepseek.packet(data,"ABCDEFGH")))
            final=json.loads(json.dumps(result))
            final["A6"]["refs"]=["UNIT"]
            final["D8"]["status"]="PASS"
            return result,final
        with tempfile.TemporaryDirectory() as td:
            self.assertFalse(calibrate(flawed,Client(),Path(td))["passed"])
            report=json.loads((Path(td)/"calibration.json").read_bytes())
            self.assertEqual(report["wrong_reference"],1)
            self.assertEqual(report["rechecked"],24)
            self.assertEqual(report["regressions"][0]["criterion"],"D8")

    def simulate_run(self,root,client,options=()):
        with patch.object(deepseek,"REPORTS",root), patch.object(deepseek,"DeepSeek",return_value=client), \
             patch.object(deepseek,"detach_key",return_value="test"), patch.object(sys,"argv",["entry",*options]):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(deepseek.main(),0)
        return sorted(folder for folder in root.iterdir() if folder.is_dir())[-1]

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_deviation_continues_and_reuses_lessons(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            client=Client(True)
            out=self.simulate_run(root,client)
            self.assertEqual(client.attempts,11)
            report=json.loads((out/"report.json").read_bytes())
            self.assertFalse(report["calibration"]["passed"])
            self.assertIn("校准警告",(out/"report.md").read_text("utf8"))
            self.assertIn("校准警告",(out/"report.html").read_text("utf8"))
            for phase,role,_,task in client.requests:
                hints=task["历史核查提醒"]
                self.assertEqual(bool(hints),phase=="project" and role in ("功能复现","交叉复核"))
                self.assertNotIn("A13",str(hints))
            other=Client()
            later=self.simulate_run(root,other)
            self.assertTrue(next(t[3]["历史核查提醒"] for t in other.requests if t[1]=="功能复现"))
            self.assertEqual(report["automatic_score"],json.loads((later/"report.json").read_bytes())["automatic_score"])

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_blind_review_does_not_hide_real_or_calibration_errors(self):
        class Overconfident(Client):
            def complete(self,role,system,payload):
                result=json.loads(super().complete(role,system,payload))
                if role=="交叉复核":
                    for vote in result["review"]:
                        if vote[0]=="D6":
                            vote[:]=["D6","PASS","模拟声称可对账",["HISTORY"],""]
                elif role=="实验真实性":
                    result["D6"]={"status":"PASS","why":"模拟声称可对账","refs":["HISTORY"]}
                return json.dumps(result)
        with tempfile.TemporaryDirectory() as td:
            client=Overconfident()
            out=self.simulate_run(Path(td),client)
            report=json.loads((out/"report.json").read_bytes())
            self.assertEqual(report["calibration"]["correct"],29)
            self.assertEqual(report["calibration"]["corrections"],5)
            self.assertEqual(report["resolution"]["D6"]["source"],"evidence_gap")
            self.assertIn("D6",report["overruled_agreements"])
            self.assertEqual(report["coverage_facts"]["汇总减去重编号"],5)
            self.assertEqual(report["independent_sha256"],course.digest(out/"independent.json"))
            self.assertIn("D6 · 初审 通过 → 独立复核 通过 → 终审 证据不足",(out/"report.html").read_text("utf8"))
            for phase,role,_,payload in client.requests:
                if phase=="project" and role in ("实验真实性","交叉复核"):
                    self.assertEqual(payload["本地事实核对"]["汇总减明细"],5)
                    self.assertNotIn("status",str(payload["本地事实核对"]))
            self.assertEqual(json.loads((out/"independent.json").read_bytes())["D6"]["status"],"PASS")
            d6=next(x for x in report["items"] if x["id"]=="D6")
            self.assertEqual((d6["status"],d6["score"]),("INSUFFICIENT_EVIDENCE",0))
            self.assertEqual(client.attempts,11)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_weighted_replay_uses_original_blind_record(self):
        import replay
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            out=self.simulate_run(root,Client())
            with patch.object(replay,"REPORTS",root):
                path=replay.replay(out.name,deepseek.packet,deepseek.validate)
                data=json.loads(path.with_name("comparison.json").read_bytes())
                self.assertEqual(data["weighted_after_checks"],data["before"])
                self.assertNotIn("等权计分",path.read_text("utf8"))
                self.assertEqual((root/"latest.txt").read_text("ascii"),out.name)
                votes=json.loads((out/"independent.json").read_bytes())
                votes["C1"]["why"]="改动已归档的意见"
                course.dump(out/"independent.json",votes)
                with self.assertRaisesRegex(ReviewError,"历史独立意见"):
                    replay.replay(out.name,deepseek.packet,deepseek.validate)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_bad_calibration_review_is_nonblocking(self):
        class Short(Client):
            def complete(self,role,system,payload):
                answer=super().complete(role,system,payload)
                if role=="交叉复核" and self.phase=="calibration":
                    return '{"review":[["F9","NOT_APPLICABLE"]]}'
                return answer
        with tempfile.TemporaryDirectory() as td:
            client=Short()
            out=self.simulate_run(Path(td),client)
            r=json.loads((out/"report.json").read_bytes())
            self.assertEqual(r["calibration"]["total"],24)
            self.assertEqual(r["calibration"]["status"],"incomplete")
            self.assertIsNone(r["calibration"]["corrections"])
            self.assertEqual(client.attempts,11)
            self.assertIn("revision",str(r["experience"]["added"]))

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_invalid_project_review_still_stops(self):
        class BadReview(Client):
            def complete(self,role,system,payload):
                answer=super().complete(role,system,payload)
                if role=="交叉复核" and self.phase=="project":
                    return '{"review":[]}'
                return answer
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ReviewError):
                self.simulate_run(Path(td),BadReview())
            self.assertFalse(list(Path(td).rglob("report.json")))
            self.assertTrue(list(Path(td).rglob("interruption.json")))
            self.assertEqual(len(list(Path(td).glob("*/initial-*.json"))),4)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_transport_failure_not_a_learning_signal(self):
        class Down(Client):
            def complete(self,role,system,payload):
                raise ReviewError("network error")
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ReviewError):
                self.simulate_run(Path(td),Down())
            self.assertFalse(list(Path(td).rglob("report.json")))
            self.assertTrue(json.loads(next(Path(td).rglob("calibration.json")).read_bytes())["fatal"])

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_bad_initial_still_runs_project(self):
        class MissingRole(Client):
            def complete(self,role,system,payload):
                answer=super().complete(role,system,payload)
                if role=="工程质量" and self.phase=="calibration":
                    return '{}'
                return answer
        with tempfile.TemporaryDirectory() as td:
            client=MissingRole()
            out=self.simulate_run(Path(td),client)
            self.assertEqual(client.attempts,11)
            c=json.loads((out/"report.json").read_bytes())["calibration"]
            self.assertEqual(c["total"],24)
            self.assertEqual(c["rechecked"],24)
            self.assertEqual(c["roles"]["交叉复核"]["correct"],6)

    def test_calibrate_only_saves_experience(self):
        with tempfile.TemporaryDirectory() as td:
            client=Client(True)
            out=self.simulate_run(Path(td),client,["--calibrate"])
            self.assertEqual(client.attempts,6)
            self.assertTrue((out/"experience.json").exists())
            self.assertIn(f"../{out.name}/calibration.md",(out/"experience.md").read_text("utf8"))
            self.assertFalse((out/"report.json").exists())

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/"evidence/latest.txt").is_file(), "需要项目历史材料或本地采集快照")
    def test_no_valid_calibration_votes(self):
        class Empty(Client):
            def complete(self,role,system,payload):
                answer=super().complete(role,system,payload)
                return "" if self.phase=="calibration" else answer
        with tempfile.TemporaryDirectory() as td:
            client=Empty()
            out=self.simulate_run(Path(td),client)
            self.assertEqual(client.attempts,11)
            self.assertIn("未判定 30 项",(out/"report.md").read_text("utf8"))
            report=json.loads((out/"report.json").read_bytes())
            self.assertIsNone(report["calibration"]["regression_count"])
            self.assertEqual(len(report["experience"]["added"]),6)

    def test_incomplete_provider_output_preserves_role(self):
        from ds_api import OutputError
        client=DeepSeek("sk-"+"x"*20)
        for choice in ({"finish_reason":"length"},{"finish_reason":"stop","message":{}}):
            with patch.object(client,"request",return_value={"choices":[choice]}):
                with self.assertRaisesRegex(OutputError,"工程质量"):
                    client.complete("工程质量","",{})
        with patch.object(client,"request",return_value={"choices":[]}):
            with self.assertRaises(ReviewError) as caught:
                client.complete("工程质量","",{})
            self.assertNotIsInstance(caught.exception,OutputError)

    def test_history_does_not_forward_raw_text(self):
        from experience import previous,plan
        from ds_api import MODEL
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            folder=root/"20261219T124939935328Z"
            folder.mkdir()
            course.dump(folder/"calibration.json",{"source":"synthetic","model":MODEL,"version":"course-v2",
                "cases":[{"role":"工程质量","case":"K5","correct":False,"actual":{"why":"UNTRUSTED"}}]})
            h=previous(root,"course-v2")
            self.assertNotIn("UNTRUSTED",str(plan(h)))
            self.assertEqual(len(plan(h)["rules"]),1)
            self.assertFalse(previous(root,"another-version"))

if __name__=="__main__":
    unittest.main()
