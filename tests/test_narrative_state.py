import tempfile
import unittest
from pathlib import Path
from npr_gm.lab_pipeline import LabPipeline
from npr_gm.memory_index import Anchor,GENESIS
from npr_gm.memory_projection import Fact,Evidence,ProjectionError
from npr_gm.narrative_agenda import Thread,Ending
from npr_gm.narrative_state import NarrativeSpec,EndingBasis,ThreadDecision,KEY
from npr_gm.sandbox import Outcome
from npr_gm.context_assembly import Grants,Budget

class NarrativeStateTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"private_data"/"story.sqlite"
        self.lab=LabPipeline(self.path,player_id="player",initial_resources=5)
        self.addCleanup(self.lab.close)
        self.genesis=Anchor(0,0,GENESIS)
        self.spec=NarrativeSpec(Thread("SECRET_LINE","PRIVATE QUESTION",1,1,3,
                (Ending("yes","resolved","PRIVATE SUCCESS"),Ending("no","failed","PRIVATE FAILURE"),
                 Ending("none","nothing","PRIVATE NO CHANGE"))),
                tuple(EndingBasis(k,"contract",v) for k,v in (("yes","signed"),("no","refused"),("none","expired"))))
    def resolve(self,anchor,minutes=1,**kw):
        args=dict(request="#осматриваю двор#",sources=(),outcomes=(Outcome("look",0,minutes,(),"Двор осмотрен."),),
                  selected_outcome="look",outcome_kind="observation",topics=("yard",))
        return self.lab.resolve(anchor,**(args|kw))
    def open(self):
        return self.resolve(self.genesis,new_threads=(self.spec,))
    def test_deadline_requires_evidence_and_explicit_choice(self):
        r=self.open()
        with self.assertRaisesRegex(ProjectionError,"narrative_due_or_closed"):
            self.resolve(r.anchor,minutes=2)
        with self.assertRaisesRegex(ProjectionError,"narrative_basis_unconfirmed"):
            self.resolve(r.anchor,minutes=2,thread_decisions=(ThreadDecision("SECRET_LINE","none","deadline only"),))
        self.assertEqual(self.lab.current_receipt(),r)
    def test_same_receipt_fact_closure_and_reopen(self):
        r=self.open()
        r2=self.resolve(r.anchor,minutes=2,records=(Fact("f","contract","expired",3,2,"host"),),
                        thread_decisions=(ThreadDecision("SECRET_LINE","none","confirmed expiry"),))
        specs,closures=self.lab.narrative_state()
        self.assertEqual(specs[0].thread.status,"closed")
        self.assertEqual((closures[0].fact_ids,closures[0].ending_id),(("f",),"none"))
        with LabPipeline(self.path,player_id="player",initial_resources=999) as reopened:
            self.assertEqual(reopened.narrative_state(),(specs,closures))
        with self.assertRaisesRegex(ProjectionError,"narrative_due_or_closed"):
            self.resolve(r2.anchor,thread_decisions=(ThreadDecision("SECRET_LINE","none","replay"),))
        r3=self.resolve(r2.anchor)
        self.assertEqual(self.lab.narrative_state(),(specs,closures))
        self.assertEqual(r3.anchor.minute,4)
    def test_prior_fact_early_resolution_and_no_privacy_leak(self):
        r=self.resolve(self.genesis,new_threads=(self.spec,),records=(Fact("f","contract","signed",1,1,"host"),))
        r2=self.resolve(r.anchor,thread_decisions=(ThreadDecision("SECRET_LINE","yes","PRIVATE REASON"),))
        p=self.lab.prepare(r2,request="#осматриваю двор#",scene="Двор",grants=Grants(),
            budget=Budget(4096,384),count=lambda m:sum(len(x["content"]) for x in m)//3+1,topics=("yard",))
        prompt=p.context.bound.packet.messages()[1]["content"]
        for marker in ("SECRET_LINE","PRIVATE","signed",KEY):
            self.assertNotIn(marker,prompt)
    def test_report_not_world_fact_and_conflicting_facts(self):
        r=self.open();d=(ThreadDecision("SECRET_LINE","yes","test"),)
        for records in ((Evidence("e","player","contract","signed","report",2,2,"source","letter"),),
                        (Fact("f1","contract","signed",2,2,"host"),Fact("f2","contract","refused",2,2,"host"))):
            with self.assertRaisesRegex(ProjectionError,"narrative_basis_unconfirmed"):
                self.resolve(r.anchor,records=records,thread_decisions=d)
        self.assertEqual(self.lab.current_receipt(),r)
    def test_newer_fact_overrides_prior(self):
        r=self.resolve(self.genesis,new_threads=(self.spec,),records=(Fact("f","contract","signed",1,1,"host"),))
        with self.assertRaisesRegex(ProjectionError,"narrative_basis_unconfirmed"):
            self.resolve(r.anchor,records=(Fact("f2","contract","refused",2,2,"host"),),
                         thread_decisions=(ThreadDecision("SECRET_LINE","yes","stale"),))
        self.assertEqual(self.lab.current_receipt(),r)
    def test_reserved_ledger_and_duplicate_registration(self):
        r=self.open()
        with self.assertRaisesRegex(ProjectionError,"lab_reserved_record"):
            self.resolve(r.anchor,records=(Fact("fake",KEY,"fake",2,2,"host"),))
        from dataclasses import replace
        again=replace(self.spec,thread=replace(self.spec.thread,revision=2,opened=2))
        with self.assertRaises(ProjectionError):self.resolve(r.anchor,new_threads=(again,))
        self.assertEqual(self.lab.current_receipt(),r)
