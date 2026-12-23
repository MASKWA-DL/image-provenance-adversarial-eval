"""Run offline. Exercises the provider boundary and routing without paid requests."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from ds_api import DeepSeek, ReviewError, parse_json
from ds_evidence import clean, rubric, ROOT, constraints_for, reality, dump
from ds_audit import flags
from deepseek import evaluate, packet, publish, validate, totals, check_bundle, ROLES


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.data={"items":rubric(),"time":"2026-01-01T00:00:00Z",
                   "cards":{"UNIT":{"source":"单测","scope":"ABCDEFGH","text":"测试"},
                            "HISTORY":{"source":"历史数据","scope":"CD","text":"{}"}},
                   "constraints":{"F10":{"outcome":"unknown","required_ref":"UNIT"},
                                  "C12":{"outcome":"fail","required_ref":"HISTORY"}}}
        self.task=packet(self.data,"ABCDEFGH")
        self.votes={r["id"]:{"status":"PASS","why":"模拟用例通过","refs":["UNIT"]} for r in self.data["items"]}
        self.votes["F10"].update(status="INSUFFICIENT_EVIDENCE",why="缺少开发集实测",next_check="运行原版开发集")
        self.votes["C12"].update(status="FAIL",refs=["HISTORY"],why="组级误接受超过目标",next_check="复算分组指标")

    @unittest.skipUnless((ROOT/"docs/evaluation/20261214T110543Z-c6022cf5/test-run-summary.json").is_file(), "需要项目历史材料或本地采集快照")
    def test_historical_consistency(self):
        h=reality(ROOT)
        self.assertEqual(h["按连续编号假设未见"],[5,10,15,20,40])
        self.assertEqual(h["按候选重算pHash唯一首位"],20)
        self.assertEqual(h["验收复算"]["far"][0],"fail")

    def test_scopes_and_full_routing(self):
        self.votes["C1"]["why"]="<script>测试文字</script>"
        calls=[]
        def answer(role,system,task):
            calls.append(role)
            if role=="交叉复核":
                self.assertNotIn("初审",task)
                self.assertNotIn("证据检查",task)
                return json.dumps({"review":[[k,r["status"],r["why"],r["refs"],r.get("next_check","")] for k,r in self.votes.items()]})
            else:
                self.assertTrue(all(r["id"][0] in ROLES[role][0] for r in task["items"]))
            return json.dumps({r["id"]:self.votes[r["id"]] for r in task["items"]})
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)
            dump(out/"evidence.json",self.data)
            first,final=evaluate(SimpleNamespace(complete=answer),self.data,out)
            self.assertEqual(len(set(calls)),5)
            self.assertEqual(calls[-1],"交叉复核")
            publish(self.data,first,final,[],out)
            final["C1"]["why"]="篡改终审内容"
            with self.assertRaisesRegex(ReviewError,"无法复算"):
                publish(self.data,first,final,[],out)
            html=(out/"report.html").read_text("utf8")
            self.assertNotIn("<script>测试文字",html)
            self.assertEqual(html.count("<details "),100)
            report=json.loads((out/"report.json").read_bytes())
            self.assertEqual(report["totals"]["满分"],100)
            self.assertEqual(report["totals"]["得分"],sum(r["weight"] for r in report["items"] if r["status"]=="PASS"))
            self.assertLess(report["totals"]["得分"],93.5)
            self.assertIn("D13",report["overruled_agreements"])
            self.assertIn("G1",report["overruled_agreements"])
            for suffix in ("html","json","md"):
                text=(out/("report."+suffix)).read_text("utf8")
                for token in ("pending","待核","总分区间","待签署"):
                    self.assertNotIn(token,text)
            self.assertIn("证据不足",html)
            self.assertIn("未通过",html)

    def test_invalid_model_outputs(self):
        for k,prop,val in [("F10","status","PASS"),("C12","status","PASS"),("A1","score",True),
                           ("G2","pending",0),("G4","refs",["INVENTED"]),("C1","why",""),
                           ("A1","status","NOT_APPLICABLE"),("H1","why","需要人工复核"),
                           ("D5","why","已经看到运行号"),("D2","why","确认造假无疑"),
                           ("C1","why","这项扣0.5分")]:
            votes={x:dict(y) for x,y in self.votes.items()}
            votes[k][prop]=val
            with self.assertRaises(ValueError):
                validate(votes,self.task)
        self.votes.pop("H2")
        with self.assertRaises(ValueError):
            validate(self.votes,self.task)
        with self.assertRaises(ValueError):
            parse_json('{"A1":{},"A1":{}}')

    def test_optional_followup_preserves_judgment(self):
        from deepseek import complete_checks
        before=self.votes["F10"].copy()
        del self.votes["F10"]["next_check"]
        self.assertEqual(complete_checks(self.votes,self.task),["F10"])
        validate(self.votes,self.task)
        for key in ("status","why","refs"):
            self.assertEqual(self.votes["F10"][key],before[key])
        self.votes["F10"]["refs"]=["INVENTED"]
        with self.assertRaises(ValueError):
            validate(self.votes,self.task)

    def test_no_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)
            with self.assertRaises(ReviewError):
                evaluate(SimpleNamespace(complete=lambda *args:"{}"),self.data,out)
            self.assertFalse((out/"report.json").exists())

    def test_credentials_never_in_body(self):
        synthetic="sk-"+"x"*32
        client=DeepSeek(synthetic)
        with self.assertRaises(ReviewError):
            client.request("/chat/completions",{"unsafe":synthetic})
        with self.assertRaises(ReviewError):
            client.request("/other")
        self.assertNotIn(synthetic,clean("bearer "+synthetic))

    def test_api_format(self):
        client=DeepSeek("sk-"+"y"*32)
        response={"model":"deepseek-flash","id":"test","choices":[{"finish_reason":"stop","message":{"content":"{}"}}]}
        with patch.object(client,"request",return_value=response) as fake:
            self.assertEqual(client.complete("评审","JSON",{}),"{}")
            path,req=fake.call_args.args
            self.assertEqual(path,"/chat/completions")
            self.assertEqual(req["response_format"]["type"],"json_object")
            self.assertNotIn("Bearer",json.dumps(req))
            self.assertEqual(len(client.trace),1)

    def test_constraints(self):
        cards={"HISTORY":{"text":json.dumps({"验收复算":{"far":["fail","1/5"]}})},
               "RUN_dev":{"text":json.dumps(["unknown","缺少材料"])}}
        limits=constraints_for([r for r in rubric() if r["id"] in ("C12","F10")],cards)
        self.assertEqual(limits["C12"]["outcome"],"fail")
        self.assertEqual(limits["F10"]["outcome"],"unknown")
        self.data["cards"]["HISTORY"]["text"]=json.dumps({"汇总查询":40,"明细正例":20,"明细负例":15})
        self.assertIn("不能证明虚构",flags(self.data)[0])

    def test_automatic_correction(self):
        from deepseek import ask
        responses=iter(["{}",json.dumps(self.votes)])
        def reply(role,system,payload):
            if "纠正要求" in payload:
                self.assertIn("须完整返回",payload["纠正要求"])
            return next(responses)
        self.assertEqual(ask(SimpleNamespace(complete=reply),"测试","逐项判断",self.task),self.votes)

    def test_incomplete_formal_response_diagnosed_without_publishing(self):
        from deepseek import ask
        partial=dict(self.votes)
        del partial["H5"]
        def reply(role,system,payload):
            self.assertLess(list(payload).index("evidence"), list(payload).index("items"))
            self.assertIn("H5",payload["输出要求"])
            return json.dumps(partial)
        client=SimpleNamespace(complete=reply,validation_attempts=1)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)
            with self.assertRaisesRegex(ReviewError,"缺少 H5"):
                ask(client,"专项","逐项判断",self.task,out=path)
            self.assertEqual(json.loads((path/"response-专项.json").read_bytes()),partial)
            self.assertFalse((path/"report.json").exists())
            partial["A1"]={"why":"sk-"+"x"*24}
            with self.assertRaises(ReviewError):
                ask(client,"其他组","逐项判断",self.task,out=path)
            self.assertFalse((path/"response-其他组.json").exists())

    def test_review_changes_and_empty_support(self):
        final={k:{**v,"status":"INSUFFICIENT_EVIDENCE","why":"没有充分记录","next_check":"补充原始运行记录"} for k,v in self.votes.items()}
        final["C12"]=self.votes["C12"]
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)
            dump(out/"evidence.json",self.data)
            publish(self.data,self.votes,final,[],out)
            result=json.loads((out/"report.json").read_bytes())
            self.assertEqual(result["totals"]["得分"],0)
            self.assertEqual(len(result["changed"]),98)
            self.assertNotIn("F10",result["changed"])

if __name__=="__main__":
    unittest.main()
