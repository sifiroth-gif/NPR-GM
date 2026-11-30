import json
import unittest
from npr_gm.scene_diagnostic import run,load,blocked_strings
from npr_gm.scene_plan import validate_scene
from npr_gm.admission import public_blocklist
from npr_gm.corpus import normalized

def count(m):return sum(len(x["content"]) for x in m)//3+1

class SceneDiagnosticTests(unittest.TestCase):
    def test_exclusion(self):
        cases,sha=load()
        self.assertEqual(len(cases),3);self.assertEqual(len(sha),64)
        self.assertTrue(all(normalized(s) in public_blocklist() for s in blocked_strings()))
    def test_fake_exchange(self):
        def fake(index,context,**kw):
            body=json.loads(context.bound.packet.messages()[1]["content"])
            raw=json.dumps({"schema":"npr-gm-epistemic-candidate/1",
                "facts_used":body["epistemic_contract"]["required_facts"],
                "episodes_used":body["scene_contract"]["required_episodes"],"scene_draft":"Fixture"})
            return raw,validate_scene(index,context,raw,**kw)
        r=run(count,fake)
        self.assertEqual(r["accepted"],3)
        self.assertTrue(all(x["fallback_complete"] and x["index_unchanged"] for x in r["rows"]))
        self.assertFalse(r["semantic_review"])
    def test_negative_coverage(self):
        def fake(index,context,**kw):
            raw=json.dumps({"schema":"npr-gm-epistemic-candidate/1",
                "facts_used":["fact"],"episodes_used":[],"scene_draft":"Fixture"})
            return raw,validate_scene(index,context,raw,**kw)
        r=run(count,fake)
        self.assertEqual(r["accepted"],0)
        self.assertTrue(all(x["error"]=="scene_required_episode_missing" for x in r["rows"]))
