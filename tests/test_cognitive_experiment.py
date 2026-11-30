import json
import unittest
from npr_gm.cognitive_experiment import load,prompts,check,experiment,blocked_strings
from npr_gm.admission import public_blocklist
from npr_gm.corpus import normalized

def count(messages):return sum(len(x["content"]) for x in messages)//3+10

class CognitiveExperimentTests(unittest.TestCase):
    def test_six_frozen_cases_and_no_training(self):
        rows,h=load()
        self.assertEqual(len(rows),6);self.assertEqual(len(h),64)
        self.assertTrue(all(normalized(s) in public_blocklist() for s in blocked_strings()))
    def test_same_prompt_except_retrieval(self):
        for c in load()[0]:
            p=prompts(c,count)
            a,b=(json.loads(p[k][1]["content"]) for k in ("full","selected"))
            self.assertEqual(p["full"][0],p["selected"][0])
            self.assertEqual({k:v for k,v in a.items() if k!="episodes"},{k:v for k,v in b.items() if k!="episodes"})
            self.assertGreater(len(a["episodes"]),len(b["episodes"]))
            self.assertTrue(set(c["required"])<={r["id"] for x in b["evidence"] for r in x["records"]}|{r["id"] for r in b["episodes"]})
    def test_exact_gate(self):
        c=load()[0][0];p=prompts(c,count)["selected"]
        raw=json.dumps({"status":c["status"],"answer":c["answer"],"facts_used":c["required"],"scene":"Реплика."},ensure_ascii=False)
        self.assertEqual(check(c,raw,p),[])
        self.assertEqual(check(c,"{}",p),["schema"])
        self.assertIn("forbidden_marker",check(c,raw.replace("Реплика.",c["forbidden"][0]),p))
    def test_fake_exchange_only_harness(self):
        cases=load()[0]
        def send(messages):
            body=json.loads(messages[1]["content"])
            c=next(c for c in cases if c["request"]==body["request"])
            return json.dumps({"status":c["status"],"answer":c["answer"],"facts_used":c["required"],"scene":"Fixture"}),{"prompt_tokens":count(messages),"completion_tokens":12},1
        r=experiment(count,send)
        self.assertEqual(r["pairs"],{"both":6})
        self.assertEqual(r["summary"]["selected"]["token_parity"],6)
        self.assertFalse(r["training"])
