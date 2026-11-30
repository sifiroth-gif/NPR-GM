import json
import tempfile
import unittest
from pathlib import Path
from npr_gm.semantic_pair import load,prepare,run,blocked_strings
from npr_gm.memory_index import MemoryIndex
from npr_gm.scene_plan import validate_scene
from npr_gm.admission import public_blocklist
from npr_gm.corpus import normalized

def count(messages):
    return sum(len(m["content"]) for m in messages)//3+1

class SemanticPairTests(unittest.TestCase):
    def test_equal_source_information(self):
        rows,_=load()
        for c in rows:
            with self.subTest(case=c["id"]),tempfile.TemporaryDirectory() as tmp:
                with MemoryIndex(Path(tmp)/"private_data"/"test.sqlite","pair") as index:
                    anchor,context,args,legacy,body=prepare(index,c,count)
                    for r in c["evidence"]+c["accounts"]:
                        self.assertIn(r["value"],legacy["context"])
                        self.assertIn(r["value"],context.bound.packet.messages()[1]["content"])
                    self.assertNotIn("PRIVATE_",legacy["context"])
                    self.assertNotIn("PRIVATE_",context.bound.packet.messages()[1]["content"])
                    self.assertNotIn(c["criteria"],legacy["context"])
                    self.assertNotIn(c["criteria"],context.bound.packet.messages()[1]["content"])
                    for obligation in body["scene_contract"]["obligations"]:
                        if obligation["timing"]=="recall":
                            delivery=next(d for d in body["episodes"] if d["id"]==obligation["delivery_id"])
                            self.assertEqual(anchor.minute-delivery["delivered"],180)
                    self.assertEqual(index.head(),anchor)
                    raw=json.dumps({"schema":"npr-gm-epistemic-candidate/1",
                         "facts_used":body["epistemic_contract"]["required_facts"],
                         "episodes_used":body["scene_contract"]["required_episodes"],
                         "scene_draft":"Синтетический черновик."})
                    self.assertTrue(validate_scene(index,context,raw,**args).semantic_review_required)
    def test_reviewer_packet_and_rejections(self):
        review,key,receipt=run(count,lambda c:(None,["schema"],1),
            lambda *a:("Черновик.",[],2))
        self.assertEqual(receipt["accepted"],{"flat":0,"bound":6})
        self.assertEqual(len(review),12)
        self.assertEqual({r["review_id"] for r in review},{r["review_id"] for r in key})
        self.assertEqual(len({r["review_id"] for r in review}),12)
        for row in review:
            self.assertNotIn("arm",row);self.assertNotIn("errors",row);self.assertNotIn("seconds",row)
        self.assertEqual(sum(r["scene"] is None for r in review),6)
        self.assertFalse(receipt["semantic_review"])
    def test_frozen_strings_excluded_from_training(self):
        blocked=public_blocklist()
        self.assertTrue(all(normalized(s) in blocked for s in blocked_strings()))
