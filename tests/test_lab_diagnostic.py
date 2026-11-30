import json
import unittest
from unittest.mock import patch
from npr_gm.lab_diagnostic import run,blocked_strings
from npr_gm.admission import public_blocklist
from npr_gm.corpus import normalized
from npr_gm.runtime_context import RuntimeCandidate

def count(m):return sum(len(x["content"]) for x in m)//3+1

class LabDiagnosticTests(unittest.TestCase):
    def test_exclusion(self):
        self.assertTrue(all(normalized(s) in public_blocklist() for s in blocked_strings()))
    @patch("npr_gm.scene_plan.runtime_exchange")
    def test_paired_sequence_and_reopen(self,send):
        def fake(index,bound,**kw):
            body=json.loads(bound.packet.messages()[1]["content"])
            raw=json.dumps({"schema":"npr-gm-epistemic-candidate/1",
                "facts_used":body["epistemic_contract"]["required_facts"],
                "episodes_used":body["scene_contract"]["required_episodes"],"scene_draft":"fixture"})
            return RuntimeCandidate(raw if kw["structured"] else "not JSON",bound.packet.input_tokens,50,"stop")
        send.side_effect=fake
        r=run(count,lambda lab,p,**kw:lab.generate(p,model="local",**kw))
        self.assertEqual((r["plain_accepted"],r["structured_accepted"]),(0,2))
        self.assertEqual(send.call_count,4)
        self.assertEqual([x["structured"] for x in r["rows"]],[False,True,True,False])
        self.assertTrue(all(x["receipt_unchanged"] and x["fallback_complete"] for x in r["rows"]))
        self.assertEqual([x["minute"] for x in r["rows"]],[5,5,10,10])
        self.assertTrue(r["reopened"]);self.assertFalse(r["published"])
