import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from npr_gm.memory_index import MemoryIndex,Anchor,GENESIS
from npr_gm.memory_projection import Snapshot,ProjectionError,Evidence
from npr_gm.context_assembly import Grants,Budget
from npr_gm.bound_context import build
from npr_gm.runtime_context import runtime_exchange,CHAT,COUNT

class RuntimeContextTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=MemoryIndex(Path(tmp.name)/"private_data"/"memory.sqlite","demo")
        self.addCleanup(self.db.close)
        self.anchor=Anchor(1,10,"a"*40)
        self.db.append(self.anchor,GENESIS,[Evidence("e","player","gate","open","report",10,1,"host","letter")])
        self.grants=Grants(("e",),("e",))
        self.count=lambda m:sum(len(x["content"]) for x in m)
        self.bound=build(self.db,self.anchor,Snapshot(1,10),player_id="player",grants=self.grants,
            budget=Budget(4096,1024),count=self.count,scene="Сцена",request="Заявка")
        self.n=self.bound.packet.input_tokens
        self.response={"usage":{"prompt_tokens":self.n,"completion_tokens":12},
          "choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"Черновик"}}]}
    def run_exchange(self,**kw):
        args=dict(current_anchor=self.anchor,player_id="player",grants=self.grants,
                  count=self.count,max_tokens=384,model="local")
        return runtime_exchange(self.db,self.bound,**(args|kw))
    def advance(self):
        self.db.append(Anchor(2,20,"b"*40),self.anchor.blob,[])
    @patch("npr_gm.runtime_context._post")
    def test_exact_payload_and_no_commit(self,post):
        post.side_effect=[{"input_tokens":self.n},self.response]
        result=self.run_exchange()
        self.assertEqual(result.draft,"Черновик")
        a,b=[c.args for c in post.call_args_list]
        self.assertTrue(a[1].endswith(COUNT));self.assertTrue(b[1].endswith(CHAT))
        self.assertEqual(a[2],b[2])
        payload=json.loads(a[2]);self.assertEqual(payload["messages"],self.bound.packet.messages())
        self.assertEqual(payload["max_tokens"],384)
        self.assertFalse(payload["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(self.db.head(),self.anchor)
    @patch("npr_gm.runtime_context._post")
    def test_structured_payload_identical_and_opt_in(self,post):
        post.side_effect=[{"input_tokens":self.n},self.response]
        self.run_exchange(structured=True)
        a,b=[c.args for c in post.call_args_list]
        self.assertEqual(a[2],b[2])
        schema=json.loads(a[2])["response_format"]["schema"]
        self.assertEqual(set(schema["required"]),{"schema","facts_used","episodes_used","scene_draft"})
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["schema"]["const"],"npr-gm-epistemic-candidate/1")
        post.reset_mock();post.side_effect=[{"input_tokens":self.n},self.response]
        self.run_exchange()
        self.assertNotIn("response_format",json.loads(post.call_args_list[0].args[2]))
    @patch("npr_gm.runtime_context._post")
    def test_bad_preflight_no_generation(self,post):
        for value in (None,True,self.n+1,str(self.n)):
            post.reset_mock();post.return_value={"input_tokens":value}
            with self.assertRaisesRegex(ProjectionError,"runtime_preflight_count_mismatch"):
                self.run_exchange()
            self.assertEqual(post.call_count,1)
    @patch("npr_gm.runtime_context._post")
    def test_bad_actual_usage(self,post):
        for usage,error in ((None,"runtime_usage_missing"),
            ({"prompt_tokens":self.n-1,"completion_tokens":12},"runtime_actual_count_mismatch"),
            ({"prompt_tokens":self.n,"completion_tokens":385},"runtime_completion_budget"),
            ({"prompt_tokens":self.n,"completion_tokens":True},"runtime_completion_budget")):
            post.side_effect=[{"input_tokens":self.n},self.response|{"usage":usage}]
            with self.assertRaisesRegex(ProjectionError,error):self.run_exchange()
    @patch("npr_gm.runtime_context._post")
    def test_stale_during_count(self,post):
        def answer(*_):
            self.advance();return {"input_tokens":self.n}
        post.side_effect=answer
        with self.assertRaisesRegex(ProjectionError,"stale_bound_context"):self.run_exchange()
        self.assertEqual(post.call_count,1)
    @patch("npr_gm.runtime_context._post")
    def test_stale_during_generation(self,post):
        def answer(_,url,*rest):
            if url.endswith(COUNT):return {"input_tokens":self.n}
            self.advance();return self.response
        post.side_effect=answer
        with self.assertRaisesRegex(ProjectionError,"stale_bound_context"):self.run_exchange()
    @patch("npr_gm.runtime_context._post")
    def test_nonloopback_and_wrong_budget(self,post):
        for endpoint in ("https://127.0.0.1:8080"+CHAT,"http://example.org:8080"+CHAT,
            "http://localhost:8080"+CHAT,"http://127.0.0.1:8080"+CHAT+"?x=1"):
            with self.assertRaisesRegex(ProjectionError,"runtime_loopback_required"):
                self.run_exchange(endpoint=endpoint)
        with self.assertRaisesRegex(ProjectionError,"runtime_invalid_config"):self.run_exchange(max_tokens=1025)
        post.assert_not_called()
    @patch("npr_gm.runtime_context._post")
    def test_incomplete_or_tool_candidate(self,post):
        for choice,error in (({"finish_reason":"length"},"runtime_incomplete_candidate"),
            ({"finish_reason":"stop","message":{"role":"assistant","content":"draft","tool_calls":[{}]}},"runtime_invalid_candidate"),
            ({"finish_reason":"stop","message":{"role":"user","content":"draft"}},"runtime_invalid_candidate")):
            post.side_effect=[{"input_tokens":self.n},self.response|{"choices":[choice]}]
            with self.assertRaisesRegex(ProjectionError,error):self.run_exchange()
