import unittest
from copy import deepcopy
from npr_gm.semantic_pair import run,structural_summary
from npr_gm.pair_review import template,freeze,aggregate
from npr_gm.memory_projection import ProjectionError

class PairReviewTests(unittest.TestCase):
    def setUp(self):
        count=lambda m:sum(len(x["content"]) for x in m)//3+1
        self.rows,self.key,_=run(count,lambda c:(None,["schema"],1),
                                   lambda *a:("PRIVATE_SYNTHETIC_PROSE",[],2))
        self.scores=template(self.rows)
        for s in self.scores:
            s["hard"]={k:"pass" for k in s["hard"]}
            s["soft"]={k:3 for k in s["soft"]}
            s["reasons"]={k:"Synthetic fixture, not real review." for k in s["reasons"]}
    def frozen(self):
        return freeze(self.rows,self.scores,review_sha256="a"*64,reviewer="fixture")
    def test_paired_aggregation(self):
        r=aggregate(self.rows,self.frozen(),self.key,review_sha256="a"*64)
        self.assertEqual(r["paired"],{"both_pass":0,"flat_only":0,"bound_only":6,"neither":0})
        self.assertEqual(r["arms"]["bound"]["soft"]["C09"],{"n":6,"mean":3})
        self.assertNotIn("PRIVATE_SYNTHETIC_PROSE",str(r))
    def test_unknown_and_fail_noncompensatory(self):
        self.scores[0]["hard"]["C01"]="unknown"
        self.scores[1]["hard"]["required_outcome"]="fail"
        r=aggregate(self.rows,self.frozen(),self.key,review_sha256="a"*64)
        self.assertEqual(r["arms"]["bound"]["outcomes"],{"pass":4,"hard_fail":1,"unknown":1,"structural_reject":0})
    def test_missing_and_invalid_score_rejected(self):
        with self.assertRaises(ProjectionError):
            freeze(self.rows,self.scores[:-1],review_sha256="a"*64,reviewer="fixture")
        self.scores[0]["soft"][next(iter(self.scores[0]["soft"]))]=True
        with self.assertRaises(ProjectionError):self.frozen()
    def test_tampered_mapping_and_sheet(self):
        frozen=self.frozen();key=deepcopy(self.key);key[0]["review_sha256"]="0"*64
        with self.assertRaises(ProjectionError):aggregate(self.rows,frozen,key,review_sha256="a"*64)
        with self.assertRaises(ProjectionError):aggregate(self.rows,frozen,self.key,review_sha256="b"*64)
        rows=deepcopy(self.rows);next(r for r in rows if r["scene"])["scene"]="changed"
        with self.assertRaises(ProjectionError):aggregate(rows,frozen,self.key,review_sha256="a"*64)
    def test_public_structural_summary_no_text_or_review_key(self):
        r=structural_summary(self.key)
        self.assertEqual(r["bound"]["accepted"],6)
        self.assertNotIn("review_id",str(r))
        self.assertNotIn("review_sha256",str(r))
        self.assertNotIn("PRIVATE_SYNTHETIC_PROSE",str(r))
