import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from npr_gm.compact_pair import load,blocked_strings
from npr_gm.compact_scene import compact_messages,propose_compact_scene
from npr_gm.semantic_pair import prepare
from npr_gm.memory_index import MemoryIndex,Anchor
from npr_gm.memory_projection import ProjectionError
from npr_gm.runtime_context import COUNT
from npr_gm.admission import public_blocklist
from npr_gm.corpus import normalized

def count(messages):
    return sum(len(m["content"]) for m in messages)//3+1

class CompactSceneTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.index=MemoryIndex(Path(tmp.name)/"private_data"/"test.sqlite","compact")
        self.addCleanup(self.index.close)
        self.case=load()[0][0]
        self.anchor,self.context,self.args,_,self.body=prepare(self.index,self.case,count)
    def candidate(self):
        return json.dumps({"schema":"npr-gm-epistemic-candidate/1",
            "facts_used":self.body["epistemic_contract"]["required_facts"],
            "episodes_used":self.body["scene_contract"]["required_episodes"],
            "scene_draft":"Непроверенный черновик."})
    def response(self,content=None):
        _,n=compact_messages(self.index,self.context,**self.args)
        return {"usage":{"prompt_tokens":n,"completion_tokens":12},
          "choices":[{"finish_reason":"stop","message":{"role":"assistant",
                      "content":self.candidate() if content is None else content}}]}
    def test_source_equivalence_all_new_cases(self):
        for c in load()[0]:
            with self.subTest(case=c["id"]),tempfile.TemporaryDirectory() as tmp:
                with MemoryIndex(Path(tmp)/"private_data"/"test.sqlite","compact") as idx:
                    anchor,ctx,args,_,body=prepare(idx,c,count)
                    messages,n=compact_messages(idx,ctx,**args)
                    data=json.loads(messages[1]["content"])
                    self.assertEqual(data["сцена"],body["scene"])
                    self.assertEqual(data["заявка"],body["request"])
                    self.assertEqual(data["минута"],body["minute"])
                    actual={r[0]:r[-1] for g in data["свидетельства"] for r in g["источники"]}
                    expected={r["id"]:r["value"] for g in body["evidence"] for r in g["records"]}
                    self.assertEqual(actual,expected)
                    self.assertEqual({e["сведения"][0]:e["сведения"][-1] for e in data["эпизоды"]},
                                     {e["id"]:e["account"] for e in body["episodes"]})
                    self.assertEqual({e["сведения"][0] for e in data["эпизоды"] if e["обязательно"]},
                                     set(body["scene_contract"]["required_episodes"]))
                    self.assertNotIn("PRIVATE_",str(messages))
                    self.assertNotIn(c["criteria"],str(messages))
                    self.assertNotIn("epistemic_contract",messages[1]["content"])
                    self.assertEqual(n,count(messages))
                    self.assertEqual(idx.head(),anchor)
    @patch("npr_gm.runtime_context._post")
    def test_same_schema_same_validator_no_commit(self,post):
        messages,n=compact_messages(self.index,self.context,**self.args)
        post.side_effect=[{"input_tokens":n},self.response()]
        _,draft=propose_compact_scene(self.index,self.context,model="local",**self.args)
        self.assertTrue(draft.semantic_review_required)
        a,b=[c.args for c in post.call_args_list]
        self.assertEqual(a[2],b[2])
        payload=json.loads(a[2])
        self.assertEqual(payload["messages"],messages)
        self.assertEqual(set(payload["response_format"]["schema"]["required"]),
                         {"schema","facts_used","episodes_used","scene_draft"})
        self.assertEqual(self.index.head(),self.anchor)
    @patch("npr_gm.runtime_context._post")
    def test_missing_fact_rejected(self,post):
        _,n=compact_messages(self.index,self.context,**self.args)
        candidate=json.loads(self.candidate());candidate["facts_used"]=[]
        post.side_effect=[{"input_tokens":n},self.response(json.dumps(candidate))]
        with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_facts"):
            propose_compact_scene(self.index,self.context,model="local",**self.args)
    @patch("npr_gm.runtime_context._post")
    def test_stale_during_count(self,post):
        _,n=compact_messages(self.index,self.context,**self.args)
        def advance(*a):
            self.index.append(Anchor(3,self.anchor.minute+1,"c"*40),self.anchor.blob,[])
            return {"input_tokens":n}
        post.side_effect=advance
        with self.assertRaises(ProjectionError):
            propose_compact_scene(self.index,self.context,model="local",**self.args)
        self.assertEqual(post.call_count,1)
    @patch("npr_gm.runtime_context._post")
    def test_stale_during_generation(self,post):
        _,n=compact_messages(self.index,self.context,**self.args)
        response=self.response()
        def advance(_,url,*a):
            if url.endswith(COUNT):return {"input_tokens":n}
            self.index.append(Anchor(3,self.anchor.minute+1,"c"*40),self.anchor.blob,[])
            return response
        post.side_effect=advance
        with self.assertRaises(ProjectionError):
            propose_compact_scene(self.index,self.context,model="local",**self.args)
        self.assertEqual(post.call_count,2)
    def test_blocked_from_training(self):
        self.assertTrue(all(normalized(s) in public_blocklist() for s in blocked_strings()))
