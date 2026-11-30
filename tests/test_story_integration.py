"""End-to-end four-turn integration, synthetic host decisions, no model oracle."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from npr_gm.lab_pipeline import LabPipeline,NPCSpec,NPCDecision
from npr_gm.memory_index import Anchor,GENESIS
from npr_gm.memory_projection import Fact,Snapshot,ProjectionError
from npr_gm.episode_memory import Event,Delivery,RelationChange
from npr_gm.npc_planning import Goal,Option,Intent,RelationshipRequirement
from npr_gm.narrative_agenda import Thread,Ending,Consequence
from npr_gm.narrative_state import NarrativeSpec,EndingBasis,ThreadDecision
from npr_gm.context_assembly import Grants,Budget
from npr_gm.sandbox import Outcome

class StoryIntegrationTests(unittest.TestCase):
    def test_four_turns_relationship_deadline_delayed_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"private_data"/"story.sqlite"
            with LabPipeline(path,player_id="player",initial_resources=8) as lab:
                count=lambda m:sum(len(x["content"]) for x in m)//3+1
                request="#наблюдаю за площадью#"
                def resolve(anchor,minutes,**kw):
                    args=dict(request=request,sources=(),
                        outcomes=(Outcome("observe",1,minutes,(),"Осмотр площади завершён."),),
                        selected_outcome="observe",outcome_kind="observation",topics=("square",))
                    return lab.resolve(anchor,**(args|kw))
                def prepare(r,**kw):
                    args=dict(request=request,scene="Площадь",grants=Grants(),
                        budget=Budget(4096,384),count=count,topics=("square",))
                    return lab.prepare(r,**(args|kw))
                def generate(p):
                    return lab.generate(p,count=count,max_tokens=384,public_labels={"square":"Площадь"})
                topic="workshop"
                spec=NarrativeSpec(Thread("SECRET_WORKSHOP","PRIVATE QUESTION",1,1,4,
                    (Ending("yes","resolved","PRIVATE APPROVAL"),Ending("no","failed","PRIVATE REFUSAL"),
                    Ending("none","nothing","PRIVATE EXPIRY"))),
                    tuple(EndingBasis(k,topic,v) for k,v in (("yes","approved"),("no","refused"),("none","expired"))))
                # Turn 1: the keeper has a private, source-bound positive relationship.
                r1=resolve(Anchor(0,0,GENESIS),1,new_threads=(spec,),records=(
                    Event("first-event",1,1,"PRIVATE FIRST","fixture"),
                    Delivery("first-account","first-event","keeper",1,1,"witness",
                        "The keeper witnessed a fulfilled undertaking.","observation",("player",),("trust",)),
                    RelationChange("first-trust","keeper","player","trust","trusted","PRIVATE FIRST REASON",1,1,"first-account")))
                self.assertEqual((r1.anchor.revision,r1.anchor.minute,r1.resources),(1,1,7))
                p1=prepare(r1)
                self.assertEqual(generate(p1).mode,"fallback")
                # OOC has no game receipt, clock or resource effect.
                with patch("npr_gm.lab_pipeline.Sandbox") as engine:
                    self.assertEqual(lab.intake("Мастеру: уточни порядок.").kind,"ooc")
                    with self.assertRaisesRegex(ProjectionError,"intake_not_played"):
                        resolve(r1.anchor,1,request="Мастеру: уточни порядок.")
                    engine.assert_not_called()
                self.assertEqual(lab.current_receipt(),r1)
                # Turn 2: new private experience changes admissible behavior.
                r2=resolve(r1.anchor,1,records=(
                    Event("second-event",2,2,"PRIVATE SECOND","fixture"),
                    Delivery("second-account","second-event","keeper",2,2,"witness",
                        "The keeper witnessed a broken undertaking.","observation",("player",),("trust",)),
                    RelationChange("second-trust","keeper","player","trust","wary","PRIVATE SECOND REASON",2,2,"second-account")))
                self.assertEqual((r2.anchor.revision,r2.anchor.minute,r2.resources),(2,2,6))
                with self.assertRaisesRegex(ProjectionError,"lab_stale_scene"):generate(p1)
                opts=(Option("approve","keeper",(),(("duty",2),),"PRIVATE MOTIVE",
                        (RelationshipRequirement("player","trust","trusted"),)),
                      Option("refuse","keeper",(),(("duty",1),),"PRIVATE REFUSAL MOTIVE",
                        (RelationshipRequirement("player","trust","wary"),)))
                npc=NPCSpec("keeper",(Goal("duty",1),),opts,("approve","refuse"),("first-account","second-account"))
                intent=Intent("workshop-decision","keeper",4,"refuse")
                decision=NPCDecision(intent.id,"resolve",(
                    Fact("decision-fact",topic,"refused",4,3,"host fixture"),
                    Event("decision-event",4,3,"PRIVATE DECISION","fixture"),
                    Delivery("keeper-decision","decision-event","keeper",4,3,"witness",
                        "PRIVATE ACCOUNT","observation",("keeper",),(topic,))))
                # Turn 3: invalid cross-component attempts must leave the entire receipt unchanged.
                with self.assertRaisesRegex(ProjectionError,"lab_npc_not_ready"):
                    resolve(r2.anchor,2,npcs=(npc,),intents=(Intent(intent.id,"keeper",4,"approve"),),
                        decisions=(decision,),thread_decisions=(ThreadDecision(spec.thread.id,"no","fixture"),))
                with self.assertRaisesRegex(ProjectionError,"narrative_due_or_closed"):
                    resolve(r2.anchor,2,npcs=(npc,),intents=(intent,),decisions=(decision,))
                with self.assertRaisesRegex(ProjectionError,"narrative_basis_unconfirmed"):
                    resolve(r2.anchor,2,npcs=(npc,),intents=(intent,),decisions=(decision,),
                        thread_decisions=(ThreadDecision(spec.thread.id,"yes","wrong predicate"),))
                self.assertEqual(lab.current_receipt(),r2)
                self.assertEqual(lab.narrative_state()[1],())
                r3=resolve(r2.anchor,2,npcs=(npc,),intents=(intent,),decisions=(decision,),
                    thread_decisions=(ThreadDecision(spec.thread.id,"no","host-confirmed refusal"),))
                self.assertEqual((r3.anchor.revision,r3.anchor.minute,r3.resources),(3,4,5))
                self.assertEqual(r3.completed_intents,(intent.id,))
                specs,closures=lab.narrative_state()
                self.assertEqual(specs[0].thread.status,"closed")
                self.assertEqual(closures[0].fact_ids,("decision-fact",))
                p3=prepare(r3,grants=Grants(episodes=("first-account","second-account","keeper-decision")))
                for s in ("PRIVATE","SECRET_WORKSHOP","refused","decision-fact"):
                    self.assertNotIn(s,p3.context.bound.packet.messages()[1]["content"])
                    self.assertNotIn(s,generate(p3).fallback_text)
            # Turn 4: reopen from disk, then deliver news through a public channel.
            with LabPipeline(path,player_id="player",initial_resources=999) as lab:
                self.assertEqual(lab.current_receipt(),r3)
                self.assertEqual(lab.narrative_state(),(specs,closures))
                # The previously closed line must not force another event.
                account="Глашатай сообщил, что мастерская отклонила предложение."
                r4=resolve(r3.anchor,1,records=(
                    Delivery("public-news","decision-event","player",5,4,"herald",account,"report",("keeper",),(topic,)),))
                self.assertEqual((r4.anchor.revision,r4.anchor.minute,r4.resources),(4,5,4))
                self.assertEqual(lab.narrative_state(),(specs,closures))
                c=Consequence("public-consequence",spec.thread.id,"public-news","closure",(topic,))
                p4=prepare(r4,grants=Grants(episodes=("public-news",)),consequences=(c,))
                self.assertIn("public-news",p4.context.required_episodes)
                self.assertNotIn(spec.thread.id,p4.context.bound.packet.messages()[1]["content"])
                fallback=generate(p4).fallback_text
                self.assertIn(account,fallback)
                self.assertIn("Полученное сообщение",fallback)
                self.assertNotIn("PRIVATE",fallback)
                self.assertEqual(lab.current_receipt(),r4)
                with self.assertRaisesRegex(ProjectionError,"scene_consequence_unavailable"):
                    prepare(r4,grants=Grants(episodes=("public-news",)),consequences=(c,),already_shown=("public-news",))
                # As-of access must not leak the later report.
                _,ep=lab.index.projection(r4.anchor,Snapshot(3,4))
                self.assertNotIn("public-news",{d.id for d in ep.visible_deliveries("player",Snapshot(3,4))})
                self.assertEqual(lab.current_receipt(),r4)
