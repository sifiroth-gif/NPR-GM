import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from npr_gm.original_fixture import create,save,commit,turn,git
from npr_gm.original_bridge import TURN,NEXT,_read_blob
from npr_gm.original_memory import Annotation,TurnReview,import_local,record_id,META
from npr_gm.memory_index import MemoryIndex
from npr_gm.memory_projection import Snapshot,ProjectionError
from npr_gm.context_assembly import Grants,Budget,npc_context
from npr_gm.scene_plan import build_scene,fallback_scene
from npr_gm.narrative_agenda import Consequence

from npr_gm.original_memory_fixture import create_memory_history

def fake(packet,records):
    if records:
        last=records[-1]["turn"];played=[r["turn"] for r in records if r["turn"].get("kind")!="ooc"]
        packet["cursor"]=last["id"];packet["turn_file"]=records[-1]["sha"]
        packet["next_id"]="s01.text."+str(int(last["id"].split(".")[-1])+1).zfill(3)
        if played:packet["lag"]["at"]=played[-1]["at"]
        packet["lag_status"]={"status":"projected","write_allowed":True,"errors":[]}
    return packet

class OriginalMemoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"source";self.root.mkdir()
        self.path=Path(tmp.name)/"private_data"/"mem.sqlite"
        self.base,self.head,self.reviews=create_memory_history(self.root)
    def run_import(self,**kw):
        args=dict(campaign="fixture",root=self.root,base_commit=self.base,head_commit=self.head,
                  player_id="player",reviews=self.reviews,project=fake)
        return import_local(self.path,**(args|kw))
    def index(self):
        return MemoryIndex(self.path,"original-fixture")
    def test_import_idempotent_and_provenance(self):
        first=self.run_import();self.assertEqual((first.appended,first.replayed,first.projected_records),(4,0,8))
        again=self.run_import();self.assertEqual((again.appended,again.replayed),(0,4))
        self.assertEqual(first.anchor,again.anchor)
        with self.index() as db:
            m,e=db.projection(first.anchor,Snapshot(4,first.anchor.minute))
            self.assertEqual(m.world_fact("gate",Snapshot(4,first.anchor.minute))["value"],"PRIVATE_OPEN")
            evidence=m.active_evidence("player",Snapshot(4,first.anchor.minute))
            self.assertEqual(len(evidence),2)
            for x in evidence:
                source=json.loads(x.source)
                self.assertEqual(source["blob"],self.reviews[-1].blob)
                self.assertEqual(source["turn"],"s01.text.004")
                self.assertEqual(source["reviewer"],"reviewer")
            self.assertEqual(m.world_fact(META,Snapshot(4,first.anchor.minute))["status"],"confirmed")
    def test_original_git_unchanged(self):
        self.run_import()
        self.assertEqual(git(self.root,"rev-parse","HEAD"),self.head)
        self.assertFalse(git(self.root,"status","--porcelain"))
    def test_actor_isolation_and_recall(self):
        r=self.run_import();snap=Snapshot(4,r.anchor.minute)
        with self.index() as db:
            m,e=db.projection(r.anchor,snap)
            self.assertEqual(m.belief("guard","gate",snap)["value"],"PRIVATE_KNOWLEDGE")
            self.assertEqual(m.belief("player","gate",snap)["value"],"створку закрыли вчера.")
            annotations=self.reviews[-1].annotations
            ids=tuple(record_id(self.reviews[-1].blob,a,"evidence") for a in annotations[1:])
            news=record_id(self.reviews[-1].blob,annotations[-1],"delivery")
            g=Grants(evidence=ids,episodes=(news,),topics=("gate",))
            count=lambda ms:sum(len(x["content"]) for x in ms)//3+1
            kwargs=dict(player_id="player",grants=g,count=count,topics=("gate",),
                        consequences=(Consequence("c","thread",news,"consequence"),))
            b=build_scene(db,r.anchor,snap,budget=Budget(4096,256),scene="Сцена",request="Осмотр",**kwargs)
            p=b.bound.packet.messages()[1]["content"]
            for marker in ("PRIVATE_OPEN","PRIVATE_KNOWLEDGE","orig-receipt-provenance",self.reviews[-1].blob):
                self.assertNotIn(marker,p)
            self.assertIn("створку закрыли вчера.",p)
            f=fallback_scene(db,b,current_anchor=r.anchor,max_tokens=256,public_labels={"gate":"Ворота"},**kwargs)
            self.assertIn("Полученное сообщение",f.text)
            self.assertNotIn("PRIVATE",f.text)
    def test_changed_review_rejected(self):
        self.run_import()
        last=self.reviews[-1]
        changed=replace(last,reviewer="other")
        with self.assertRaisesRegex(ProjectionError,"index_receipt_conflict"):
            self.run_import(reviews=self.reviews[:-1]+(changed,))
    def test_bad_quote_no_partial_import(self):
        last=self.reviews[-1];bad=replace(last.annotations[0],quote="invented")
        with self.assertRaisesRegex(ProjectionError,"original_quote_mismatch"):
            self.run_import(reviews=self.reviews[:-1]+(replace(last,annotations=(bad,)),))
        self.assertFalse(self.path.exists())
    def test_private_truth_cannot_be_player_evidence(self):
        last=self.reviews[-1];bad=replace(last.annotations[0],mode="perception",actor="player",kind="observation",channel="witness")
        with self.assertRaises(ProjectionError):
            self.run_import(reviews=self.reviews[:-1]+(replace(last,annotations=(bad,)),))
    def test_other_actor_knowledge_rejected(self):
        last=self.reviews[-1];bad=replace(last.annotations[1],actor="other")
        with self.assertRaisesRegex(ProjectionError,"original_knowledge_scope"):
            self.run_import(reviews=self.reviews[:-1]+(replace(last,annotations=(bad,)),))
    def test_news_cannot_be_observation(self):
        last=self.reviews[-1];bad=replace(last.annotations[-1],kind="observation")
        with self.assertRaisesRegex(ProjectionError,"original_news_scope"):
            self.run_import(reviews=self.reviews[:-1]+(replace(last,annotations=(bad,)),))
    def test_news_channel_must_match(self):
        last=self.reviews[-1];bad=replace(last.annotations[-1],channel="document")
        with self.assertRaisesRegex(ProjectionError,"original_news_receipt"):
            self.run_import(reviews=self.reviews[:-1]+(replace(last,annotations=(bad,)),))
    def test_review_bound_to_sha_and_count(self):
        with self.assertRaisesRegex(ProjectionError,"original_reviews_required"):
            self.run_import(reviews=self.reviews[:-1])
        with self.assertRaisesRegex(ProjectionError,"original_review_mismatch"):
            self.run_import(reviews=self.reviews[:-1]+(replace(self.reviews[-1],blob="f"*40),))
    def test_ooc_no_memory_and_clock_stays(self):
        r=self.run_import()
        with self.index() as db:
            m,_=db.projection(r.anchor,Snapshot(3,r.anchor.minute))
            self.assertEqual(m.belief("player","gate",Snapshot(3,r.anchor.minute))["status"],"unknown")
        bad=replace(self.reviews[1],annotations=(self.reviews[-1].annotations[0],))
        with self.assertRaisesRegex(ProjectionError,"original_ooc_not_memory"):
            self.run_import(reviews=(self.reviews[0],bad,self.reviews[-1]))
    def test_rebuild_on_changed_base_or_shorter_prefix(self):
        self.run_import()
        with self.assertRaisesRegex(ProjectionError,"original_import_index_ahead"):
            self.run_import(head_commit=self.base,reviews=())
    def test_explicit_correction_supersedes_actor_evidence_only(self):
        first=self.run_import();old=self.reviews[-1].annotations[-1]
        previous_id=record_id(self.reviews[-1].blob,old,"evidence")
        t=turn(5,"0006-01-01T10:14:00",gm="Створка открыта.")
        sha=save(self.root,TURN,t);head=commit(self.root,"correcting perception")
        a=Annotation("perception",("gm",),"Створка открыта.","direct correction",key="gate",
            actor="player",kind="observation",channel="witness",supersedes=(previous_id,))
        r=self.run_import(head_commit=head,reviews=self.reviews+(TurnReview(t["id"],sha,"reviewer",(a,)),))
        self.assertEqual((r.appended,r.replayed),(1,4))
        with self.index() as db:
            m,_=db.projection(r.anchor,Snapshot(5,r.anchor.minute))
            self.assertEqual(m.belief("player","gate",Snapshot(5,r.anchor.minute))["value"],"Створка открыта.")
            self.assertEqual(m.belief("guard","gate",Snapshot(5,r.anchor.minute))["value"],"PRIVATE_KNOWLEDGE")
            self.assertEqual(m.world_fact("gate",Snapshot(5,r.anchor.minute))["value"],"PRIVATE_OPEN")
    def test_prefix_recovery(self):
        old_head=git(self.root,"rev-parse",self.head+"^1")
        first=self.run_import(head_commit=old_head,reviews=self.reviews[:-1])
        self.assertEqual((first.appended,first.replayed),(3,0))
        second=self.run_import()
        self.assertEqual((second.appended,second.replayed),(1,3))
    def test_unreviewed_news_receipt_not_reimported_as_new(self):
        old=self.reviews[-1].annotations[-1]
        t=turn(5,"0006-01-01T10:14:00",gm="Сторож сообщил: створку закрыли вчера.",
            d={"scene":{},"news_delivered":[{"id":"evt_"+"a"*20,"channel":"told_in_scene","quote":old.quote}]})
        sha=save(self.root,TURN,t);head=commit(self.root,"repeated news")
        empty=replace(self.reviews[-1],annotations=())
        with self.assertRaisesRegex(ProjectionError,"original_news_receipt"):
            self.run_import(head_commit=head,reviews=self.reviews[:-1]+(empty,TurnReview(t["id"],sha,"reviewer",(old,))))
        self.assertFalse(self.path.exists())
    def test_same_topic_distinct_perceptions_preserve_conflict(self):
        a=Annotation("perception",("gm",),"Стрелка указывает на север.","reviewed perception",
            key="direction",actor="player",kind="observation",channel="witness")
        b=replace(a,quote="Стрелка указывает на юг.")
        t=turn(5,"0006-01-01T10:14:00",gm=a.quote+" "+b.quote)
        sha=save(self.root,TURN,t);head=commit(self.root,"conflicting observations")
        r=self.run_import(head_commit=head,reviews=self.reviews+(TurnReview(t["id"],sha,"reviewer",(a,b)),))
        with self.index() as db:
            m,_=db.projection(r.anchor,Snapshot(5,r.anchor.minute))
            self.assertEqual(m.belief("player","direction",Snapshot(5,r.anchor.minute))["status"],"conflict")
