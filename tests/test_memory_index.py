import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from npr_gm.memory_index import MemoryIndex,Anchor,GENESIS
from npr_gm.memory_projection import Snapshot,Fact,Evidence,ProjectionError
from npr_gm.episode_memory import Event,Delivery,RelationChange
from npr_gm.context_assembly import Grants,Budget,player_context

class IndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"private_data"/"memory.sqlite"
        self.a=Anchor(1,10,"a"*40);self.b=Anchor(2,20,"b"*40)
        self.first=[Fact("f","door","closed",10,1,"host"),Event("event",10,1,"SECRET","host"),
            Evidence("e","player","door","open","report",10,1,"host","letter"),
            Delivery("d","event","player",10,1,"letter","Old promise","report",("npc",),("debt",)),
            Delivery("h","event","npc",10,1,"private","SECRET_ACCOUNT","report",("player",),("debt",)),
            RelationChange("r","npc","player","trust","wary","private reason",10,1,"h")]
        self.second=[Evidence("e2","player","door","closed","report",20,2,"host","witness",("e",)),
                     Delivery("d2","event","player",20,2,"letter","New promise","report",("npc",),("debt",))]
    def populate(self,db):
        db.append(self.a,GENESIS,self.first)
        db.append(self.b,self.a.blob,self.second)
    def test_restart_and_projection(self):
        with MemoryIndex(self.path,"demo") as db:self.populate(db)
        with MemoryIndex(self.path,"demo") as db:
            self.assertEqual(db.head(),self.b)
            m,e=db.projection(self.b,Snapshot(1,10))
            self.assertEqual(m.belief("player","door",Snapshot(1,10))["value"],"open")
            self.assertEqual(e.relationship("npc","player",Snapshot(1,10),allowed_evidence=("h",))["trust"]["value"],"wary")
            m,_=db.projection(self.b,Snapshot(2,20))
            self.assertEqual(m.belief("player","door",Snapshot(2,20))["value"],"closed")
    def test_exact_replay_and_conflict(self):
        with MemoryIndex(self.path,"demo") as db:
            self.populate(db)
            self.assertEqual(db.append(self.a,GENESIS,reversed(self.first)),"already_indexed")
            with self.assertRaises(ProjectionError):db.append(self.a,GENESIS,self.first[:-1])
            self.assertEqual(db.head(),self.b)
    def test_gap_wrong_predecessor_and_stale_anchor(self):
        with MemoryIndex(self.path,"demo") as db:
            with self.assertRaises(ProjectionError):db.append(self.b,GENESIS,self.second)
            db.append(self.a,GENESIS,self.first)
            with self.assertRaises(ProjectionError):db.append(self.b,GENESIS,self.second)
            db.append(self.b,self.a.blob,self.second)
            with self.assertRaises(ProjectionError):db.projection(self.a,Snapshot(1,10))
    def test_invalid_batch_rolls_back(self):
        with MemoryIndex(self.path,"demo") as db:
            db.append(self.a,GENESIS,self.first)
            bad=Delivery("bad","missing","player",20,2,"letter","bad","report",(),())
            with self.assertRaises(ProjectionError):db.append(self.b,self.a.blob,self.second+[bad])
            self.assertEqual(db.head(),self.a)
            db.append(self.b,self.a.blob,self.second)
            self.assertEqual(db.head(),self.b)
    def test_wrong_revision_future_timestamp(self):
        with MemoryIndex(self.path,"demo") as db:
            for r in (Fact("x","door","open",11,1,"host"),Fact("x","door","open",1,2,"host")):
                with self.assertRaises(ProjectionError):db.append(self.a,GENESIS,[r])
            self.assertEqual(db.head().revision,0)
    def test_index_recipient_required_and_recency(self):
        with MemoryIndex(self.path,"demo") as db:
            self.populate(db)
            def find(s,required=(),limit=32):
                return db.find_deliveries(self.b,s,actor="player",allowed=("d","d2","h"),topics=("debt",),required=required,limit=limit)
            self.assertEqual(find(Snapshot(2,20)),("d2","d"))
            self.assertEqual(find(Snapshot(1,10)),("d",))
            self.assertEqual(find(Snapshot(2,20),("d",),1),("d",))
            with self.assertRaisesRegex(ProjectionError,"mandatory_index_unavailable"):find(Snapshot(2,20),("h",))
    def test_cold_restart_context_no_leak(self):
        with MemoryIndex(self.path,"demo") as db:self.populate(db)
        with MemoryIndex(self.path,"demo") as db:
            s=Snapshot(2,20)
            ids=db.find_deliveries(self.b,s,actor="player",allowed=("d","d2","h"),topics=("debt",))
            m,e=db.projection(self.b,s)
            p=player_context(m,e,s,player_id="player",grants=Grants(("e2",),("e2",),ids,("d",),("debt","door")),
                budget=Budget(4096,1024),count=lambda messages:sum(len(x["content"]) for x in messages),scene="Scene",request="Request")
            self.assertIn("Old promise",str(p.messages()));self.assertNotIn("SECRET",str(p.messages()))
    def test_tampered_payload_reopen(self):
        with MemoryIndex(self.path,"demo") as db:self.populate(db)
        # sqlite3's transaction context does not close its connection.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE records SET raw=replace(raw,'Old promise','changed') WHERE id='d'")
        with self.assertRaisesRegex(ProjectionError,"index_payload_mismatch"):MemoryIndex(self.path,"demo")
    def test_tampered_tags_reopen(self):
        with MemoryIndex(self.path,"demo") as db:self.populate(db)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM tags WHERE record_id='d'")
        with self.assertRaisesRegex(ProjectionError,"index_tags_mismatch"):MemoryIndex(self.path,"demo")
    def test_cross_campaign_rejected(self):
        with MemoryIndex(self.path,"demo") as db:self.populate(db)
        with self.assertRaises(ProjectionError):MemoryIndex(self.path,"another")
    def test_private_path_only(self):
        with self.assertRaises(ProjectionError):MemoryIndex(Path(self.tmp.name)/"memory.sqlite","demo")
    def test_empty_batch_and_two_connections(self):
        with MemoryIndex(self.path,"demo") as x, MemoryIndex(self.path,"demo") as y:
            x.append(self.a,GENESIS,[])
            self.assertEqual(y.head(),self.a)
            self.assertEqual(y.append(self.a,GENESIS,[]),"already_indexed")
            with self.assertRaises(ProjectionError):y.append(self.a,GENESIS,self.first)
    def test_duplicate_cross_type(self):
        with MemoryIndex(self.path,"demo") as db:
            with self.assertRaises(ProjectionError):db.append(self.a,GENESIS,self.first+[Fact("d","door","open",1,1,"host")])
            self.assertEqual(db.head().revision,0)
