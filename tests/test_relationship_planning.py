import unittest
import tempfile
from pathlib import Path
from npr_gm.memory_projection import Memory,Snapshot,ProjectionError
from npr_gm.episode_memory import Event,Delivery,RelationChange,EpisodeMemory
from npr_gm.npc_planning import Goal,Option,Intent,RelationshipRequirement,options
from npr_gm.lab_pipeline import LabPipeline,NPCSpec,NPCDecision
from npr_gm.memory_index import Anchor,GENESIS
from npr_gm.sandbox import Outcome

def history():
    e1=Event("event-1",1,1,"internal first","fixture")
    d1=Delivery("d1","event-1","keeper",1,1,"witness","A promise was fulfilled.",
                "observation",("player",),("trust",))
    r1=RelationChange("r1","keeper","player","trust","trusted","PRIVATE_REASON_A",1,1,"d1")
    e2=Event("event-2",2,2,"internal second","fixture")
    d2=Delivery("d2","event-2","keeper",2,2,"witness","A promise was broken.",
                "observation",("player",),("trust",))
    r2=RelationChange("r2","keeper","player","trust","wary","PRIVATE_REASON_B",2,2,"d2")
    other=Delivery("other","event-2","observer",2,2,"witness","An observer heard an account.",
                   "report",("player",),("trust",))
    return (e1,d1,r1),(e2,d2,r2,other)

class RelationshipPlanningTests(unittest.TestCase):
    def setUp(self):
        self.first,self.second=history()
        rows=self.first+self.second
        self.episodes=EpisodeMemory([x for x in rows if type(x) is Event],
            [x for x in rows if type(x) is Delivery],[x for x in rows if type(x) is RelationChange])
        self.opts=(Option("entrust","keeper",(),(("duty",2),),"guarded loan",
                         (RelationshipRequirement("player","trust","trusted"),)),
                   Option("decline","keeper",(),(("duty",1),),"retain responsibility"))
    def call(self,snapshot,grants,**kw):
        args=dict(actor="keeper",player_id="player",goals=(Goal("duty",1),),options=self.opts,
                  authorized=("entrust","decline"),episodes=self.episodes,relationship_evidence=grants)
        return options(Memory([],[]),snapshot,**(args|kw))
    def test_change_with_experience(self):
        first=self.call(Snapshot(1,1),("d1",))
        self.assertEqual(first["top_ids"],("entrust",))
        self.assertEqual(first["ready"][0]["relationship_evidence_ids"],("d1",))
        later=self.call(Snapshot(2,2),("d1","d2"))
        self.assertEqual(later["top_ids"],("decline",))
        self.assertEqual(later["blocked_by_belief"],("entrust",))
        self.assertIsNone(later["selected"])
    def test_no_stale_fallback_or_other_actor_delivery(self):
        for grants in (("d1",),("other",),()):
            r=self.call(Snapshot(2,2),grants)
            self.assertEqual(r["uncertain"],("entrust",))
            self.assertEqual(r["top_ids"],("decline",))
    def test_future_and_unavailable_memory(self):
        r=self.call(Snapshot(1,1),("d2",))
        self.assertEqual(r["uncertain"],("entrust",))
        self.assertEqual(self.call(Snapshot(1,1),("d1",),episodes=None)["uncertain"],("entrust",))
    def test_conflict_is_uncertain(self):
        e,d,r=self.first
        conflict=RelationChange("conflict","keeper","player","trust","wary","reviewed",1,1,"d1")
        mem=EpisodeMemory([e],[d],[r,conflict])
        self.assertEqual(self.call(Snapshot(1,1),("d1",),episodes=mem)["uncertain"],("entrust",))
    def test_physical_authorization_still_required(self):
        self.assertEqual(self.call(Snapshot(1,1),("d1",),authorized=("decline",))["top_ids"],("decline",))
    def test_invalid_self_relationship_rejected(self):
        bad=Option("entrust","keeper",(),(),"bad",(RelationshipRequirement("keeper","trust","trusted"),))
        with self.assertRaisesRegex(ProjectionError,"invalid_relationship_requirements"):
            self.call(Snapshot(1,1),("d1",),options=(bad,),authorized=("entrust",))
    def test_lab_uses_prior_receipt_and_private_relationship_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            with LabPipeline(Path(tmp)/"private_data"/"test.sqlite",player_id="player",initial_resources=5) as lab:
                def resolve(anchor,**kw):
                    args=dict(request="#осматриваю дорогу#",sources=(),outcomes=(Outcome("look",0,1,(),"Осмотр завершён."),),
                              selected_outcome="look",outcome_kind="observation",topics=("road",))
                    return lab.resolve(anchor,**(args|kw))
                first=resolve(Anchor(0,0,GENESIS),records=self.first)
                intent=Intent("loan","keeper",2,"entrust")
                npc=NPCSpec("keeper",(Goal("duty",1),),self.opts,("entrust","decline"),("d1",))
                no_grant=NPCSpec("keeper",npc.goals,npc.options,npc.authorized)
                with self.assertRaisesRegex(ProjectionError,"lab_npc_not_ready"):
                    resolve(first.anchor,npcs=(no_grant,),intents=(intent,),decisions=(NPCDecision("loan","resolve"),))
                self.assertEqual(lab.current_receipt(),first)
                second=resolve(first.anchor,npcs=(npc,),intents=(intent,),decisions=(NPCDecision("loan","resolve"),),
                               records=self.second)
                self.assertEqual(second.completed_intents,("loan",))
                later=Intent("loan2","keeper",3,"entrust")
                with self.assertRaisesRegex(ProjectionError,"lab_npc_not_ready"):
                    resolve(second.anchor,npcs=(npc,),intents=(later,),decisions=(NPCDecision("loan2","resolve"),))
                self.assertEqual(lab.current_receipt(),second)
                from npr_gm.context_assembly import Grants,Budget
                p=lab.prepare(second,request="#осматриваю дорогу#",scene="Дорога",grants=Grants(episodes=("d1","d2","other")),
                              budget=Budget(4096,384),count=lambda m:sum(len(x["content"]) for x in m)//3+1,topics=("road",))
                prompt=p.context.bound.packet.messages()[1]["content"]
                self.assertNotIn("PRIVATE_REASON",prompt)
                self.assertNotIn("A promise was",prompt)
