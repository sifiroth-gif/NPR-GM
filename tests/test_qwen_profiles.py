import unittest
from npr_gm.qwen_profiles import profile
from npr_gm.qwen_profile_preflight import measure
from npr_gm.memory_projection import ProjectionError
from npr_gm.compact_pair import load
from npr_gm.tokenizer_preflight import MODEL,REVISION

class FakeTokenizer:
    def apply_chat_template(self,messages,**kwargs):
        assert kwargs==dict(tokenize=True,add_generation_prompt=True,enable_thinking=False,return_dict=False)
        return [1]*(sum(len(m["content"]) for m in messages)//3+1)

class QwenProfileTests(unittest.TestCase):
    def test_explicit_pinned_profiles(self):
        self.assertEqual((profile("4b").model,profile("4b").revision),(MODEL,REVISION))
        self.assertEqual(profile("9b").model,"Qwen/Qwen3.5-9B")
        self.assertRegex(profile("9b").revision,r"^[0-9a-f]{40}$")
        with self.assertRaises(ProjectionError):profile("main")
    def test_same_six_cases_and_budget(self):
        r=measure(FakeTokenizer())
        self.assertEqual(r["dataset_sha256"],load()[1])
        self.assertEqual([x["case"] for x in r["cases"]],[c["id"] for c in load()[0]])
        self.assertTrue(all(max(x["bound"],x["compact"])+r["completion_reserve"]<=r["window"]
                            for x in r["cases"]))
