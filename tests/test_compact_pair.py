import unittest
from copy import deepcopy
from npr_gm.compact_pair import run,structural_summary,load
from npr_gm.pair_review import template,freeze,aggregate
from npr_gm.memory_projection import ProjectionError

EXPERIMENT="compact_pair_v1"
class CompactPairTests(unittest.TestCase):
    def setUp(self):
        order=[]
        def generate(arm,*args):
            order.append(arm)
            return ("Непроверенный синтетический текст.",[],2,12) if arm=="compact" else (None,["runtime_incomplete_candidate"],1,None)
        self.rows,self.key,self.receipt=run(lambda m:sum(len(x["content"]) for x in m)//3+1,generate)
        self.order=order
        self.scores=template(self.rows,experiment=EXPERIMENT)
        for s in self.scores:
            s["hard"]={k:"pass" for k in s["hard"]}
            s["soft"]={k:3 for k in s["soft"]}
            s["reasons"]={k:"Fixture only." for k in s["reasons"]}
    def frozen(self):
        return freeze(self.rows,self.scores,review_sha256="a"*64,reviewer="fixture",experiment=EXPERIMENT)
    def test_masking_and_balance(self):
        self.assertEqual(self.order,["bound","compact","compact","bound"]*3)
        self.assertEqual(self.receipt["accepted"],{"bound":0,"compact":6})
        self.assertEqual(self.receipt["dataset_sha256"],load()[1])
        for r in self.rows:
            self.assertNotIn("arm",r)
            self.assertNotIn("prompt_tokens",r)
            self.assertNotIn("completion_tokens",r)
        self.assertFalse(self.receipt["semantic_review"])
        self.assertEqual(len({r["review_id"] for r in self.rows}),12)
    def test_new_review_uses_same_noncompensatory_rule(self):
        self.scores[0]["hard"]["C02"]="unknown"
        self.scores[1]["hard"]["required_outcome"]="fail"
        r=aggregate(self.rows,self.frozen(),self.key,review_sha256="a"*64,experiment=EXPERIMENT)
        self.assertEqual(r["paired"],{"both_pass":0,"bound_only":0,"compact_only":4,"neither":2})
        self.assertEqual(r["arms"]["compact"]["outcomes"],{"pass":4,"hard_fail":1,"unknown":1,"structural_reject":0})
        self.assertEqual(r["arms"]["compact"]["soft"]["C09"],{"n":6,"mean":3})
    def test_old_review_rejects_new_dataset(self):
        with self.assertRaises(ProjectionError):template(self.rows)
    def test_tampering_and_private_outputs(self):
        key=deepcopy(self.key);key[0]["review_sha256"]="0"*64
        with self.assertRaises(ProjectionError):
            aggregate(self.rows,self.frozen(),key,review_sha256="a"*64,experiment=EXPERIMENT)
        rows=deepcopy(self.rows);rows[0]["input"]="changed"
        with self.assertRaises(ProjectionError):template(rows,experiment=EXPERIMENT)
        r=structural_summary(self.key)
        self.assertEqual(r["compact"]["accepted"],6)
        self.assertNotIn("review_id",str(r));self.assertNotIn("review_sha256",str(r))
        self.assertNotIn("Непроверенный",str(r))
