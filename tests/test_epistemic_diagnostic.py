import json
import unittest
from npr_gm.epistemic_diagnostic import run,load,blocked_strings
from npr_gm.epistemic_context import validate_draft
from npr_gm.admission import public_blocklist
from npr_gm.corpus import normalized

def count(m):return sum(len(x["content"]) for x in m)//3+1

class EpistemicDiagnosticTests(unittest.TestCase):
    def test_exact_exclusion(self):
        cases,sha=load()
        self.assertEqual(len(sha),64)
        self.assertEqual(len(cases),5)
        self.assertTrue(all(normalized(s) in public_blocklist() for s in blocked_strings()))
    def test_all_host_frames_and_fake_exchange(self):
        def fake(index,bound,**kw):
            body=json.loads(bound.packet.messages()[1]["content"])
            raw=json.dumps({"schema":"npr-gm-epistemic-candidate/1",
                "facts_used":body["epistemic_contract"]["required_facts"],
                "episodes_used":[],"scene_draft":"Fixture"})
            return validate_draft(index,bound,raw,**kw)
        r=run(count,fake)
        self.assertEqual(r["accepted"],5)
        self.assertEqual(r["n"],5)
        self.assertTrue(all(x["index_unchanged"] for x in r["rows"]))
        self.assertFalse(r["semantic_review"])
    def test_negative_receipt_retained(self):
        def fake(index,bound,**kw):
            return validate_draft(index,bound,"{}",**kw)
        r=run(count,fake)
        self.assertEqual(r["accepted"],0)
        self.assertTrue(all(x["error"]=="epistemic_candidate_schema" for x in r["rows"]))
