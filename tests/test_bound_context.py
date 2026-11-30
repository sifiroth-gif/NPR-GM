import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from npr_gm.memory_index import MemoryIndex,Anchor,GENESIS
from npr_gm.memory_projection import Snapshot,ProjectionError,Evidence
from npr_gm.context_assembly import Grants,Budget
from npr_gm.bound_context import build,checked_messages,exchange

class BoundContextTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=MemoryIndex(Path(tmp.name)/"private_data"/"memory.sqlite","demo");self.addCleanup(self.db.close)
        self.anchor=Anchor(1,10,"a"*40)
        self.db.append(self.anchor,GENESIS,[Evidence("e","player","gate","open","report",10,1,"host","letter")])
        self.grants=Grants(("e",),("e",))
        self.count=lambda m:sum(len(x["content"]) for x in m)
        self.packet=build(self.db,self.anchor,Snapshot(1,10),player_id="player",grants=self.grants,
            budget=Budget(4096,1024),count=self.count,scene="Scene",request="Request")
    def args(self):
        return dict(current_anchor=self.anchor,player_id="player",grants=self.grants,count=self.count,max_tokens=512)
    def test_exact_prompt_bound(self):
        self.assertEqual(checked_messages(self.db,self.packet,**self.args()),self.packet.packet.messages())
    def test_changed_grant_or_actor_rejected(self):
        for updates in ({"grants":Grants()},{"player_id":"npc"}):
            with self.assertRaisesRegex(ProjectionError,"context_grants_changed"):
                checked_messages(self.db,self.packet,**(self.args()|updates))
    def test_count_mismatch(self):
        with self.assertRaisesRegex(ProjectionError,"runtime_prompt_count_mismatch"):
            checked_messages(self.db,self.packet,**(self.args()|{"count":lambda _:1}))
    def test_reserve_mismatch(self):
        with self.assertRaisesRegex(ProjectionError,"context_generation_budget"):
            checked_messages(self.db,self.packet,**(self.args()|{"max_tokens":1025}))
    def test_stale_after_append(self):
        self.db.append(Anchor(2,20,"b"*40),self.anchor.blob,[])
        with self.assertRaisesRegex(ProjectionError,"stale_bound_context"):
            checked_messages(self.db,self.packet,**self.args())
    def test_prompt_changed(self):
        p=replace(self.packet,packet=replace(self.packet.packet,_user="changed"))
        with self.assertRaisesRegex(ProjectionError,"context_prompt_changed"):
            checked_messages(self.db,p,**self.args())
    def test_exact_exchange_no_commit(self):
        def send(m,n):
            self.assertEqual(m,self.packet.packet.messages());self.assertEqual(n,512)
            return "candidate"
        self.assertEqual(exchange(self.db,self.packet,send,**self.args()),"candidate")
        self.assertEqual(self.db.head(),self.anchor)
    def test_change_during_exchange_rejected(self):
        def send(m,n):
            self.db.append(Anchor(2,20,"b"*40),self.anchor.blob,[])
            return "stale candidate"
        with self.assertRaisesRegex(ProjectionError,"stale_bound_context"):
            exchange(self.db,self.packet,send,**self.args())
