import copy
import json
import hashlib
import tempfile
from pathlib import Path
from unittest.mock import patch
import unittest
from npr_gm.admission import public_candidates,freeze_plan,review_template,admit,HOLDOUT_SHA,load_admitted,strict_json

class AdmissionTests(unittest.TestCase):
    def setUp(self):
        pool=public_candidates()
        self.rows=[copy.deepcopy(r) for r in pool if r["mode"]=="prefetch"][:2]
        self.assign={c["row"]["group_id"]:s for c,s in zip(self.rows,["train","dev"])}
        self.app={c["id"]:["C01","C02","C03","C04","C10"] for c in self.rows}
        self.plan=freeze_plan(self.rows,self.assign,self.app)
        self.sha="a"*64
        self.hold=[{"context":"Unrelated synthetic context for testing only","player":"Unrelated synthetic question","group":"fixture-holdout"}]
        self.reviews=review_template(self.plan,self.sha)
        for r in self.reviews:
            r.update(decision="approve",reviewer_id="fixture-reviewer",independent_of_author=True,
                rights_status="approved_for_training",rights_ref="synthetic test only",
                snapshot_review="verified_as_of_turn",snapshot_ref="synthetic test only",
                hard_results=dict.fromkeys(self.app[r["id"]],"pass"),hard_evidence=dict.fromkeys(self.app[r["id"]],"fixture evidence"),
                soft_scores={"C10":3},soft_reasons={"C10":"fixture reason"},
                leakage_reviewer_id="fixture-leakage",semantic_leakage_review="pass",leakage_reason="fixture only",decision_reason="fixture only")
    def run_admit(self):
        return admit(self.rows,self.plan,self.reviews,self.hold,self.sha,"prefetch")
    def test_public_pool(self):
        rows=public_candidates()
        self.assertEqual(len(rows),47)
        self.assertEqual(sum(r["mode"]=="prefetch" for r in rows),23)
        self.assertTrue(all(r["row"]["train_eligible"] is False for r in rows))
        self.assertFalse({"D009","D020","D021","D022","D023","D024","T016"}&{r["id"] for r in rows})
    def test_only_train_exported(self):
        rows,summary=self.run_admit()
        self.assertEqual((len(rows),summary["approved_dev"]),(1,1))
        self.assertEqual([x["role"] for x in rows[0]["messages"]],["system","user","assistant"])
    def test_stale_content(self):
        self.rows[0]["row"]["spec"]["scene_draft"]+=" Revised."
        with self.assertRaises(ValueError):self.run_admit()
    def test_same_author(self):
        self.reviews[0]["reviewer_id"]=" PROJECT-ASSISTANT-AUTHOR "
        with self.assertRaises(ValueError):self.run_admit()
    def test_same_leakage_reviewer(self):
        self.reviews[0]["leakage_reviewer_id"]=self.reviews[0]["reviewer_id"]
        with self.assertRaises(ValueError):self.run_admit()
    def test_unknown_hard(self):
        self.reviews[0]["hard_results"]["C02"]="unknown"
        with self.assertRaises(ValueError):self.run_admit()
    def test_stale_review(self):
        self.reviews[0]["plan_sha256"]="b"*64
        with self.assertRaises(ValueError):self.run_admit()
    def test_holdout_overlap(self):
        self.hold[0]["player"]=self.rows[0]["row"]["spec"]["player"]
        with self.assertRaises(ValueError):self.run_admit()
    def test_incomplete_review(self):
        self.reviews.pop()
        with self.assertRaises(ValueError):self.run_admit()
    def test_split_change(self):
        self.plan["groups"][self.rows[1]["row"]["group_id"]]="train"
        with self.assertRaises(ValueError):self.run_admit()
    def test_missing_dev_approval(self):
        dev=next(r for r in self.reviews if r["id"]==self.rows[1]["id"])
        dev["decision"]="hold"
        with self.assertRaises(ValueError):self.run_admit()
    def test_no_automatic_approval(self):
        self.reviews=review_template(self.plan,self.sha)
        with self.assertRaises(ValueError):self.run_admit()
    def test_source_cross_group(self):
        self.rows[1]["row"]["source"]=copy.deepcopy(self.rows[0]["row"]["source"])
        with self.assertRaises(ValueError):freeze_plan(self.rows,self.assign,self.app)
    def test_public_exact_overlap(self):
        from npr_gm.prefetch_experiment import CASES
        self.rows[0]["row"]["spec"]["player"]=CASES[0][1]
        with self.assertRaises(ValueError):freeze_plan(self.rows,self.assign,self.app)

    def test_strict_json(self):
        for bad in ('{"x":1,"x":2}', '{"x":NaN}'):
            with self.assertRaises(ValueError):strict_json(bad)
    def test_file_bound_export_and_frozen_holdout(self):
        hold=dict(self.hold[0],id="private-fixture",split="holdout",source="original_synthetic",manual_criteria=["fixture"],allowed_facts=[],required_facts=[],allowed_actions=[],required_actions=[],clock_min=0,clock_max=1,forbidden_text=[])
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"private_data";root.mkdir()
            candidates=root/"pool.jsonl";reviews=root/"reviews.jsonl";plan=root/"plan.json";holdout=root/"holdout.jsonl"
            def write_rows(path,rows):
                path.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows),encoding="utf-8")
            def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
            write_rows(candidates,self.rows);write_rows(holdout,[hold])
            with patch("npr_gm.admission.HOLDOUT_SHA",sha(holdout)):
                newplan=freeze_plan(self.rows,self.assign,self.app)
                plan.write_text(json.dumps(newplan),encoding="utf-8")
                plan_sha=sha(plan)
                for review in self.reviews:
                    review.update(plan_sha256=plan_sha,holdout_sha256=sha(holdout))
                write_rows(reviews,self.reviews)
                out,receipt=load_admitted(candidates,plan,reviews,holdout,plan_sha,"prefetch")
                self.assertEqual(len(out),1)
                self.assertEqual(receipt["candidate_file_sha256"],sha(candidates))
                self.assertEqual(receipt["review_file_sha256"],sha(reviews))
                self.assertEqual(receipt["holdout_sha256"],sha(holdout))
                with self.assertRaises(ValueError):load_admitted(candidates,plan,reviews,holdout,"f"*64,"prefetch")
                holdout.write_text("{}\n",encoding="utf-8")
                with self.assertRaises(ValueError):load_admitted(candidates,plan,reviews,holdout,plan_sha,"prefetch")
