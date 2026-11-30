import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
from npr_gm.memory_index import MemoryIndex,Anchor,GENESIS
from npr_gm.memory_projection import Snapshot,ProjectionError,Evidence
from npr_gm.episode_memory import Event,Delivery
from npr_gm.narrative_agenda import Consequence
from npr_gm.context_assembly import Grants,Budget
from npr_gm.scene_plan import build_scene,validate_scene,propose_scene,fallback_scene,review_scene,present_scene
from npr_gm.semantic_presentation import Finding,DIMENSIONS
from npr_gm.runtime_context import RuntimeCandidate

class ScenePlanTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=MemoryIndex(Path(tmp.name)/"private_data"/"mem.sqlite","demo")
        self.addCleanup(self.db.close)
        self.a=Anchor(1,10,"a"*40);self.b=Anchor(2,20,"b"*40)
        self.db.append(self.a,GENESIS,[
            Event("ev1",5,1,"INTERNAL_ONE","fixture"),
            Delivery("old","ev1","player",10,1,"letter","Раньше обещали привезти масло","report",("npc",),("mill",)),
            Delivery("shown","ev1","player",10,1,"letter","ALREADY_SHOWN","report",("npc",),("mill",))])
        self.db.append(self.b,self.a.blob,[
            Event("ev2",12,2,"INTERNAL_TWO","fixture"),
            Delivery("fresh","ev2","player",20,2,"letter","Сообщили, что воз не прибыл","report",("npc",),("mill",)),
            Delivery("private","ev2","npc",20,2,"letter","PRIVATE","report",("npc",),("mill",)),
            Delivery("optional","ev2","player",20,2,"witness","На столе лежит квитанция","observation",("npc",),("mill",)),
            Evidence("e","player","mill","Дым из трубы","observation",20,2,"fixture","witness")])
        self.grants=Grants(("e",),(),("old","fresh","private","optional","shown"),(),("mill",))
        self.consequences=(Consequence("c-new","HIDDEN_THREAD","fresh","consequence"),
                           Consequence("c-old","HIDDEN_OTHER","old","revelation"))
        self.count=lambda m:sum(len(x["content"]) for x in m)//3+1
        self.ctx=self.build()
    def build(self,**kw):
        args=dict(player_id="player",grants=self.grants,budget=Budget(4096,512),
                  count=self.count,scene="Сцена",request="Заявка",topics=("mill",),
                  consequences=self.consequences,already_shown=("shown",))
        return build_scene(self.db,self.b,Snapshot(2,20),**(args|kw))
    def args(self,**kw):
        return dict(current_anchor=self.b,player_id="player",grants=self.grants,
            count=self.count,max_tokens=384,topics=("mill",),consequences=self.consequences,
            already_shown=("shown",))|kw
    def raw(self,**kw):
        return json.dumps({"schema":"npr-gm-epistemic-candidate/1","facts_used":["e"],
            "episodes_used":["old","fresh"],"scene_draft":"Непроверенный текст."}|kw,ensure_ascii=False)
    def test_contract_mandatory_order_and_privacy(self):
        packet=self.ctx.bound.packet
        body=json.loads(packet.messages()[1]["content"])
        self.assertEqual(body["scene_contract"]["obligations"],
            [{"delivery_id":"old","timing":"recall"},{"delivery_id":"fresh","timing":"fresh_delivery"}])
        self.assertEqual(body["scene_contract"]["required_episodes"],["fresh","old"])
        self.assertEqual(packet.input_tokens,self.count(packet.messages()))
        for s in ("HIDDEN_THREAD","HIDDEN_OTHER","c-new","c-old","PRIVATE","INTERNAL","ALREADY_SHOWN"):
            self.assertNotIn(s,packet.messages()[1]["content"])
    def test_granted_but_private_unavailable(self):
        for i in ("private","absent","shown"):
            with self.assertRaisesRegex(ProjectionError,"scene_consequence_unavailable"):
                self.build(consequences=(Consequence("x","t",i,"closure"),))
    def test_ungranted_visible_unavailable(self):
        with self.assertRaisesRegex(ProjectionError,"scene_consequence_unavailable"):
            self.build(grants=replace(self.grants,episodes=("old",)))
    def test_duplicate_links_rejected(self):
        for c in (self.consequences+(self.consequences[0],),
                  self.consequences+(Consequence("x","t","fresh","closure"),)):
            with self.assertRaisesRegex(ProjectionError,"duplicate_scene_consequence"):
                self.build(consequences=c)
    def test_obligations_fit_atomically(self):
        with self.assertRaisesRegex(ProjectionError,"mandatory_context_budget"):
            self.build(budget=Budget(4096,512,2))
    def test_required_citations_not_optional(self):
        for ids in ([],["fresh"],["old"]):
            with self.assertRaisesRegex(ProjectionError,"scene_required_episode_missing"):
                validate_scene(self.db,self.ctx,self.raw(episodes_used=ids),**self.args())
        with self.assertRaisesRegex(ProjectionError,"epistemic_candidate_episodes"):
            validate_scene(self.db,self.ctx,self.raw(episodes_used=["old","fresh","private"]),**self.args())
    def test_other_mandatory_delivery_kept(self):
        g=replace(self.grants,required_episodes=("optional",))
        c=self.build(grants=g)
        with self.assertRaisesRegex(ProjectionError,"scene_required_episode_missing"):
            validate_scene(self.db,c,self.raw(),**self.args(grants=g))
        r=validate_scene(self.db,c,self.raw(episodes_used=["old","fresh","optional"]),**self.args(grants=g))
        self.assertTrue(r.semantic_review_required)
    def test_changed_plan_rejected(self):
        with self.assertRaisesRegex(ProjectionError,"scene_plan_changed"):
            validate_scene(self.db,self.ctx,self.raw(),**self.args(consequences=self.consequences[:1]))
    def test_stale_context_rejected(self):
        self.db.append(Anchor(3,30,"c"*40),self.b.blob,[])
        with self.assertRaisesRegex(ProjectionError,"stale_scene_plan"):
            validate_scene(self.db,self.ctx,self.raw(),**self.args())
    def test_fallback_keeps_all_consequences_with_timing(self):
        r=fallback_scene(self.db,self.ctx,public_labels={"mill":"Мельница"},**self.args())
        self.assertIn('Полученное сообщение: "Сообщили, что воз не прибыл"',r.text)
        self.assertIn('Воспоминание о сообщении: "Раньше обещали привезти масло"',r.text)
        self.assertNotIn("квитанция",r.text)
        self.assertFalse(r.committed);self.assertEqual(self.db.head(),self.b)
    def test_fallback_obligation_order_and_fresh_mandatory(self):
        g=replace(self.grants,required_episodes=("optional",))
        c=self.build(grants=g)
        r=fallback_scene(self.db,c,public_labels={"mill":"Мельница"},**self.args(grants=g))
        self.assertLess(r.text.index("Раньше обещали"),r.text.index("Сообщили, что"))
        self.assertIn('Полученное наблюдение: "На столе лежит квитанция"',r.text)
    def test_review_bound_to_scene_contract(self):
        f=tuple(Finding(d,"pass","fixture only") for d in DIMENSIONS)
        r=review_scene(self.db,self.ctx,self.raw(),reviewer="human",generator="model",findings=f,**self.args())
        p=present_scene(self.db,self.ctx,self.raw(),review=r,authorized_reviewer="human",generator="model",**self.args())
        self.assertEqual(p.text,"Непроверенный текст.");self.assertFalse(p.committed)
        c=self.build(consequences=self.consequences[:1])
        with self.assertRaisesRegex(ProjectionError,"semantic_review_binding_changed"):
            present_scene(self.db,c,self.raw(),review=r,authorized_reviewer="human",generator="model",
                          **self.args(consequences=self.consequences[:1]))
    @patch("npr_gm.scene_plan.runtime_exchange")
    def test_propose_actual_candidate_must_cover_obligations(self,send):
        send.return_value=RuntimeCandidate(self.raw(),self.ctx.bound.packet.input_tokens,50,"stop")
        raw,d=propose_scene(self.db,self.ctx,model="local",**self.args())
        self.assertEqual(raw,self.raw());self.assertTrue(d.semantic_review_required)
        self.assertEqual(send.call_count,1)
        send.return_value=RuntimeCandidate(self.raw(episodes_used=[]),self.ctx.bound.packet.input_tokens,50,"stop")
        with self.assertRaisesRegex(ProjectionError,"scene_required_episode_missing"):
            propose_scene(self.db,self.ctx,model="local",**self.args())
