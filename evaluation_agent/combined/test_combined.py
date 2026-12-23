import unittest
from combine import HERE, read, evaluate, merge, percent

class CombinedTests(unittest.TestCase):
    def setUp(self):
        self.rules=read(HERE/"rules.json")
        self.t=dict(tau_b=.94,margin_b=.01,tie_epsilon=1e-6,beta=.9,alpha=0)
        self.rows=[]
        for g in "OJSCN":
            for i in range(1,201 if g=="N" else 101):
                key=("N" if g=="N" else "G")+f"{i:03}"
                self.rows.append(dict(case=f"100-{g}-{key}",photo=key,group=g,size=100,
                    expected_id="" if g=="N" else key,top="G001" if g=="N" else key,
                    cosine=.7 if g=="N" else .94,margin=.01,level="C" if g=="N" else "B"))

    def score(self):
        return evaluate(self.rows,self.t,self.rules)

    def test_threshold_equality_and_margin(self):
        self.assertEqual(self.score()["C11"]["count"],100)
        self.rows[0]["margin"]=.009999
        self.rows[1]["top"]="G003"
        self.assertEqual(self.score()["C11"]["count"],98)

    def test_same_work_counts_once(self):
        for r in self.rows:
            if r["group"]!="N" and int(r["photo"][1:])<=10:
                r["cosine"]=.91
        self.assertTrue(self.score()["C11"]["passed"])
        self.rows[10]["cosine"]=.91
        self.assertFalse(self.score()["C11"]["passed"])

    def test_strong_similarity_separate_from_registration(self):
        self.assertTrue(self.score()["C12"]["passed"])
        self.rows[-1].update(cosine=.94,level="B")
        m=self.score()["C12"]
        self.assertEqual((m["count"],m["passed"],m["registered"]),(1,False,[]))

    def test_incomplete_and_duplicate(self):
        lost=self.rows.pop()
        with self.assertRaises(ValueError):self.score()
        self.rows.extend([lost,lost])
        with self.assertRaises(ValueError):self.score()

    def test_smaller_gallery_excluded(self):
        self.rows.append(dict(self.rows[-1], size=25,cosine=1))
        self.assertTrue(self.score()["C12"]["passed"])

    def test_no_double_deduction(self):
        items=[dict(id=k,评审要求=k,status="PASS" if s else "FAIL",满分=w,score=s,finding="")
               for k,w,s in [("other",90,82.5),("C11",5,5),("C12",5,0)]]
        m=self.score()
        self.assertEqual(percent(merge(dict(items=items),m,self.rules)),90)
        m["C11"]["passed"]=m["C12"]["passed"]=False
        self.assertEqual(percent(merge(dict(items=items),m,self.rules)),85)
        self.assertEqual(percent(items),87.5)
