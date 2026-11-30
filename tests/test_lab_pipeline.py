import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from npr_gm.lab_pipeline import LabPipeline,NPCSpec,NPCDecision
from npr_gm.memory_index import Anchor,GENESIS
from npr_gm.memory_projection import Evidence,ProjectionError
from npr_gm.episode_memory import Event,Delivery
from npr_gm.npc_planning import Goal,Option,Requirement,Intent
from npr_gm.sandbox import Source,Outcome,ContractError
from npr_gm.context_assembly import Grants,Budget
from npr_gm.runtime_context import RuntimeCandidate
from npr_gm.narrative_agenda import Consequence
from npr_gm.semantic_presentation import Finding,DIMENSIONS

class LabPipelineTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"private_data"/"lab.sqlite"
        self.lab=LabPipeline(self.path,player_id="player",initial_resources=5)
        self.addCleanup(self.lab.close)
        self.count=lambda m:sum(len(x["content"]) for x in m)//3+1
        self.genesis=Anchor(0,0,GENESIS)
    def resolve(self,expected=None,**kw):
        args=dict(request="Осматриваю мастерскую.",sources=(Source("notice","Табличка"),),
            outcomes=(Outcome("inspect",1,5,("notice",),"Вы обнаружили записку."),),
            selected_outcome="inspect",outcome_kind="observation",topics=("shop",))
        return self.lab.resolve(expected or self.genesis,**(args|kw))
    def prepare(self,r,**kw):
        args=dict(request="Осматриваю мастерскую.",scene="Мастерская",grants=Grants(),
                  budget=Budget(4096,512),count=self.count,topics=("shop",))
        return self.lab.prepare(r,**(args|kw))
    def gen(self,p,**kw):
        return self.lab.generate(p,**(dict(count=self.count,max_tokens=384,public_labels={"shop":"Мастерская"})|kw))
    def raw(self,p,**kw):
        body=json.loads(p.context.bound.packet.messages()[1]["content"])
        return json.dumps({"schema":"npr-gm-epistemic-candidate/1",
            "facts_used":body["epistemic_contract"]["required_facts"],
            "episodes_used":body["scene_contract"]["required_episodes"],"scene_draft":"Черновик."}|kw)
    def test_receipt_reopen_and_mandatory_outcome(self):
        r=self.resolve()
        self.assertEqual((r.resources,r.anchor.minute,r.anchor.revision),(4,5,1))
        p=self.prepare(r);g=self.gen(p)
        self.assertIn("Вы обнаружили записку.",g.fallback_text)
        self.assertFalse(g.published)
        with LabPipeline(self.path,player_id="player",initial_resources=999) as reopened:
            self.assertEqual(reopened.current_receipt(),r)
        self.assertEqual(self.lab.current_receipt(),r)
    def test_no_replay_and_second_turn(self):
        r=self.resolve();p=self.prepare(r)
        with self.assertRaisesRegex(ProjectionError,"lab_stale_receipt"):self.resolve()
        r2=self.resolve(r.anchor)
        self.assertEqual((r2.resources,r2.anchor.minute,r2.anchor.revision),(3,10,2))
        with self.assertRaisesRegex(ProjectionError,"lab_stale_scene"):self.gen(p)
    def test_invalid_budget_can_retry_presentation_not_action(self):
        r=self.resolve()
        with self.assertRaisesRegex(ProjectionError,"mandatory_context_budget"):
            self.prepare(r,budget=Budget(128,127))
        self.assertEqual(self.lab.current_receipt(),r)
        self.assertIn("записку",self.gen(self.prepare(r)).fallback_text)
    def test_mechanics_failure_no_write(self):
        with self.assertRaises(ContractError):
            self.resolve(outcomes=(Outcome("inspect",10,5,(),"Недоступно"),))
        self.assertEqual(self.lab.index.head(),self.genesis)
    def test_npc_decisions_and_recipient_filter(self):
        r=self.resolve(records=(Evidence("npc-e","npc","door","open","observation",5,1,"fixture","witness"),))
        n=NPCSpec("npc",(Goal("g",1),),(Option("move","npc",(Requirement("door","open"),),(("g",1),),"SECRET_REASON"),),("move",))
        i=Intent("intent","npc",8,"move")
        d=NPCDecision("intent","resolve",(
            Event("npc-event",8,2,"SECRET_EVENT","fixture"),
            Delivery("news","npc-event","player",10,2,"letter","Принесли известие.","report",("npc",),("shop",)),
            Delivery("secret","npc-event","npc",10,2,"letter","SECRET_DELIVERY","report",("npc",),("shop",))))
        with self.assertRaisesRegex(ProjectionError,"lab_due_decisions_required"):
            self.resolve(r.anchor,npcs=(n,),intents=(i,))
        r2=self.resolve(r.anchor,npcs=(n,),intents=(i,),decisions=(d,))
        self.assertEqual(r2.completed_intents,("intent",))
        p=self.prepare(r2,grants=Grants(episodes=("news","secret")),consequences=(Consequence("c","SECRET_THREAD","news","consequence"),))
        g=self.gen(p)
        self.assertIn("Принесли известие",g.fallback_text)
        for s in ("SECRET_REASON","SECRET_EVENT","SECRET_DELIVERY","SECRET_THREAD"):
            self.assertNotIn(s,p.context.bound.packet.messages()[1]["content"])
        with self.assertRaisesRegex(ProjectionError,"lab_intent_replay"):
            self.resolve(r2.anchor,npcs=(n,),intents=(i,),decisions=(d,))
    def test_npc_unknown_blocks_resolution(self):
        n=NPCSpec("npc",(Goal("g",1),),(Option("move","npc",(Requirement("door","open"),),(("g",1),),"reason"),),("move",))
        with self.assertRaisesRegex(ProjectionError,"lab_npc_not_ready"):
            self.resolve(npcs=(n,),intents=(Intent("i","npc",4,"move"),),decisions=(NPCDecision("i","resolve"),))
        self.assertEqual(self.lab.index.head(),self.genesis)
    @patch("npr_gm.scene_plan.runtime_exchange")
    def test_invalid_model_falls_back_without_reapplying(self,send):
        r=self.resolve();p=self.prepare(r)
        send.return_value=RuntimeCandidate("not JSON",p.context.bound.packet.input_tokens,10,"stop")
        g=self.gen(p,model="local")
        self.assertEqual((g.mode,g.error),("fallback","epistemic_candidate_schema"))
        self.assertIsNone(g.raw_candidate);self.assertEqual(self.lab.current_receipt(),r)
        self.assertTrue(send.call_args.kwargs["structured"])
    @patch("npr_gm.scene_plan.runtime_exchange")
    def test_valid_model_still_review_required(self,send):
        r=self.resolve();p=self.prepare(r)
        send.return_value=RuntimeCandidate(self.raw(p),p.context.bound.packet.input_tokens,30,"stop")
        g=self.gen(p,model="local")
        self.assertEqual(g.mode,"candidate");self.assertTrue(g.semantic_review_required);self.assertFalse(g.published)
        findings=tuple(Finding(d,"pass","fixture judgment") for d in DIMENSIONS)
        review=self.lab.review(p,g.raw_candidate,count=self.count,max_tokens=384,reviewer="human",generator="model",findings=findings)
        result=self.lab.present(p,g.raw_candidate,count=self.count,max_tokens=384,review=review,authorized_reviewer="human",generator="model")
        self.assertEqual(result.text,"Черновик.");self.assertFalse(result.committed)
    @patch("npr_gm.scene_plan.runtime_exchange")
    def test_stale_not_silently_fallback(self,send):
        r=self.resolve();p=self.prepare(r)
        def advance(*a,**kw):
            self.resolve(r.anchor)
            raise ProjectionError("runtime_actual_count_mismatch")
        send.side_effect=advance
        with self.assertRaisesRegex(ProjectionError,"lab_stale_scene"):
            self.gen(p,model="local")
    def test_wrong_request_cannot_be_substituted(self):
        r=self.resolve()
        with self.assertRaisesRegex(ProjectionError,"lab_stale_scene"):
            self.prepare(r,request="Другая заявка")
