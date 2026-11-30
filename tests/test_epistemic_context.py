import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
from npr_gm.memory_index import MemoryIndex,Anchor,GENESIS,digest
from npr_gm.memory_projection import Snapshot,ProjectionError,Evidence,Fact
from npr_gm.episode_memory import Event,Delivery
from npr_gm.context_assembly import Grants,Budget
from npr_gm.bound_context import checked_messages
from npr_gm.epistemic_context import build_epistemic,validate_draft,propose
from npr_gm.runtime_context import RuntimeCandidate

class EpistemicTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=MemoryIndex(Path(tmp.name)/"private_data"/"mem.sqlite","demo")
        self.addCleanup(self.db.close)
        self.a=Anchor(1,10,"a"*40)
        def e(i,k,v,kind="report",actor="player"):
            return Evidence(i,actor,k,v,kind,10,1,"fixture","letter")
        self.db.append(self.a,GENESIS,[
            Fact("truth","gate","SECRET",10,1,"fixture"),
            e("old","gate","closed"),e("witness","lantern","lit","observation"),
            e("rumor","bridge","safe"),e("rival","bridge","broken"),
            e("guess","route","east","inference"),e("hidden","missing","HIDDEN","report","npc"),
            Event("event",8,1,"INTERNAL","fixture"),
            Delivery("episode","event","player",10,1,"letter","historical account","report",("clerk",),("gate",)),
            Delivery("private","event","npc",10,1,"letter","PRIVATE","report",("clerk",),("gate",))])
        self.b=Anchor(2,20,"b"*40)
        self.db.append(self.b,self.a.blob,[Evidence("new","player","gate","open","report",20,2,"fixture","letter",("old",))])
        self.topics=("gate","lantern","bridge","route","missing")
        self.grants=Grants(("old","new","witness","rumor","rival","guess","hidden"),(),("episode","private"),(),self.topics)
        self.count=lambda m:sum(len(x["content"]) for x in m)//3+1
        self.bound=self.build()
    def build(self,**kw):
        args=dict(player_id="player",grants=self.grants,budget=Budget(4096,512),
                  count=self.count,scene="Сцена",request="Заявка",topics=self.topics)
        return build_epistemic(self.db,self.b,Snapshot(2,20),**(args|kw))
    def args(self,**kw):
        return dict(current_anchor=self.b,player_id="player",grants=self.grants,
                    count=self.count,max_tokens=384,topics=self.topics)|kw
    def body(self,bound=None):
        return json.loads((bound or self.bound).packet.messages()[1]["content"])
    def raw(self,bound=None,**kw):
        c=self.body(bound)["epistemic_contract"]
        return json.dumps({"schema":"npr-gm-epistemic-candidate/1","facts_used":c["required_facts"],
                "episodes_used":["episode"],"scene_draft":"Черновик"}|kw,ensure_ascii=False)
    def test_host_statuses_and_no_canon(self):
        body=self.body();c={c["topic"]:c for c in body["epistemic_contract"]["claims"]}
        self.assertEqual({k:v["status"] for k,v in c.items()},
            {"gate":"reported","lantern":"observed","bridge":"conflict","route":"inferred","missing":"unknown"})
        self.assertEqual(c["gate"]["value"],"open");self.assertIsNone(c["bridge"]["value"])
        self.assertEqual(c["bridge"]["evidence_ids"],["rival","rumor"])
        raw=self.bound.packet.messages()[1]["content"]
        for s in ("SECRET","HIDDEN","PRIVATE","INTERNAL",'"old"','"private"'):
            self.assertNotIn(s,raw)
    def test_partial_grant_is_unknown_without_partial_record(self):
        g=replace(self.grants,evidence=("new","rumor","witness"))
        b=self.build(grants=g);body=self.body(b)
        bridge=next(c for c in body["epistemic_contract"]["claims"] if c["topic"]=="bridge")
        self.assertEqual(bridge,{"topic":"bridge","status":"unknown","value":None,"evidence_ids":[]})
        self.assertNotIn("rumor",body["epistemic_contract"]["required_facts"])
        self.assertFalse(any(x["key"]=="bridge" for x in body["evidence"]))
        result=validate_draft(self.db,b,self.raw(b),**self.args(grants=g))
        self.assertTrue(result.semantic_review_required)
    def test_mandatory_unavailable_rejected(self):
        with self.assertRaisesRegex(ProjectionError,"epistemic_mandatory_unavailable"):
            self.build(grants=replace(self.grants,required_evidence=("old",)))
    def test_complete_conflict_is_mandatory(self):
        with self.assertRaisesRegex(ProjectionError,"mandatory_context_budget"):
            self.build(budget=Budget(4096,512,1))
    def test_budget_counts_contract(self):
        self.assertEqual(self.count(self.bound.packet.messages()),self.bound.packet.input_tokens)
        with self.assertRaisesRegex(ProjectionError,"mandatory_context_budget"):
            self.build(budget=Budget(128,127))
    def test_model_draft_has_host_claims_no_commit(self):
        r=validate_draft(self.db,self.bound,self.raw(),**self.args())
        self.assertEqual(r.facts_used,("guess","new","rival","rumor","witness"))
        self.assertEqual(r.episodes_used,("episode",))
        self.assertTrue(r.semantic_review_required);self.assertEqual(self.db.head(),self.b)
    def test_reject_added_status_and_extra_fields(self):
        for updates in ({"status":"confirmed"},{"answer":"lie"},{"scene_draft":""}):
            with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_schema"):
                validate_draft(self.db,self.bound,self.raw(**updates),**self.args())
    def test_citations_exact_no_hidden_or_duplicate(self):
        facts=self.body()["epistemic_contract"]["required_facts"]
        for bad in (facts[:-1],facts+["hidden"],facts+[facts[0]],["old"],[{}]):
            with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_facts"):
                validate_draft(self.db,self.bound,self.raw(facts_used=bad),**self.args())
    def test_episodes_cannot_be_facts(self):
        facts=self.body()["epistemic_contract"]["required_facts"]
        with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_facts"):
            validate_draft(self.db,self.bound,self.raw(facts_used=facts+["episode"]),**self.args())
        with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_episodes"):
            validate_draft(self.db,self.bound,self.raw(episodes_used=["private"]),**self.args())
    def test_tampered_contract_even_with_redigest(self):
        body=self.body();body["epistemic_contract"]["claims"][0]["status"]="observed"
        packet=replace(self.bound.packet,_user=json.dumps(body,ensure_ascii=False))
        packet=replace(packet,input_tokens=self.count(packet.messages()))
        b=replace(self.bound,packet=packet,prompt_digest=digest(packet.messages()))
        with self.assertRaisesRegex(ProjectionError,"epistemic_contract_changed"):
            validate_draft(self.db,b,self.raw(),**self.args())
    def test_unexpected_prompt_field_rejected_even_with_redigest(self):
        body=self.body();body["extra"]="hidden data"
        packet=replace(self.bound.packet,_user=json.dumps(body,ensure_ascii=False))
        packet=replace(packet,input_tokens=self.count(packet.messages()))
        b=replace(self.bound,packet=packet,prompt_digest=digest(packet.messages()))
        with self.assertRaisesRegex(ProjectionError,"epistemic_context_changed"):
            validate_draft(self.db,b,self.raw(),**self.args())
    def test_stale_and_changed_topics(self):
        with self.assertRaisesRegex(ProjectionError,"epistemic_evidence_changed"):
            validate_draft(self.db,self.bound,self.raw(),**self.args(topics=("gate",)))
        self.db.append(Anchor(3,30,"c"*40),self.b.blob,[])
        with self.assertRaisesRegex(ProjectionError,"stale_bound_context"):
            validate_draft(self.db,self.bound,self.raw(),**self.args())
    @patch("npr_gm.epistemic_context.runtime_exchange")
    def test_propose_validates_actual_draft(self,send):
        send.return_value=RuntimeCandidate(self.raw(),self.bound.packet.input_tokens,50,"stop")
        r=propose(self.db,self.bound,model="local",**self.args())
        self.assertTrue(r.semantic_review_required);self.assertEqual(send.call_count,1)
        send.return_value=RuntimeCandidate(self.raw(facts_used=[]),self.bound.packet.input_tokens,50,"stop")
        with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_facts"):
            propose(self.db,self.bound,model="local",**self.args())
