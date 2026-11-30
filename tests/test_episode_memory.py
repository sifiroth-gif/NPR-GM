import unittest
from npr_gm.memory_projection import Snapshot,ProjectionError
from npr_gm.episode_memory import Event,Delivery,RelationChange,EpisodeMemory

def delivery(id="a",recipient="alice",at=5,rev=2,event="event",subjects=("bob",),topics=("debt",),account="Bob reported a payment."):
    return Delivery(id,event,recipient,at,rev,"letter",account,"report",subjects,topics)

def change(id="r",actor="alice",target="bob",dim="trust",value="cautious",at=5,rev=2,evidence="a"):
    return RelationChange(id,actor,target,dim,value,"host-reviewed interpretation",at,rev,evidence)

class EpisodeMemoryTests(unittest.TestCase):
    def setUp(self):
        self.event=Event("event",2,1,"INTERNAL SECRET","host")
        self.a=delivery()
        self.b=delivery("b","bob",6,3,subjects=("alice",),account="Alice was present.")
        self.c=delivery("c","alice",9,4,topics=("debt","promise"),account="A later account.")
        self.mem=EpisodeMemory([self.event],[self.a,self.b,self.c],[change(),change("r2",value="wary",at=9,rev=4,evidence="c")])
    def test_event_does_not_deliver_itself(self):
        m=EpisodeMemory([self.event],[])
        self.assertEqual(m.recall("alice",Snapshot(3,10),allowed=(),topics=("debt",)),[])
    def test_no_future_delivery_or_revision(self):
        for s in (Snapshot(4,4),Snapshot(1,10)):
            self.assertEqual(self.mem.recall("alice",s,allowed=("a",),topics=("debt",)),[])
    def test_only_account_not_internal_event(self):
        out=self.mem.recall("alice",Snapshot(3,8),allowed=("a","b","c"),topics=("debt",))
        self.assertEqual([x["id"] for x in out],["a"])
        self.assertEqual(out[0]["kind"],"report")
        self.assertNotIn("INTERNAL SECRET",str(out));self.assertNotIn("event_id",out[0])
    def test_recipient_bound_grant(self):
        for eid in ("b","absent"):
            with self.assertRaisesRegex(ProjectionError,"mandatory_episode_unavailable"):
                self.mem.recall("alice",Snapshot(4,10),allowed=(eid,),required=(eid,))
    def test_relevance_and_recency(self):
        out=self.mem.recall("alice",Snapshot(4,10),allowed=("a","c"),subjects=("bob",),topics=("debt","promise"),max_records=1)
        self.assertEqual([x["id"] for x in out],["c"])
    def test_mandatory_first_and_budget(self):
        out=self.mem.recall("alice",Snapshot(4,10),allowed=("a","c"),required=("a",),topics=("promise",),max_records=1)
        self.assertEqual([x["id"] for x in out],["a"])
        with self.assertRaisesRegex(ProjectionError,"mandatory_episode_budget"):
            self.mem.recall("alice",Snapshot(4,10),allowed=("a",),required=("a",),max_bytes=2)
    def test_directional_relation(self):
        self.assertEqual(self.mem.relationship("alice","bob",Snapshot(3,8),allowed_evidence=("a",))["trust"]["value"],"cautious")
        self.assertEqual(self.mem.relationship("bob","alice",Snapshot(4,10),allowed_evidence=("b",)),{})
    def test_new_relation_requires_grant_no_stale_fallback(self):
        self.assertEqual(self.mem.relationship("alice","bob",Snapshot(4,10),allowed_evidence=("a",)),{})
        self.assertEqual(self.mem.relationship("alice","bob",Snapshot(4,10),allowed_evidence=("c",))["trust"]["value"],"wary")
    def test_relation_conflict(self):
        m=EpisodeMemory([self.event],[self.a],[change(),change("r2",value="warm")])
        self.assertEqual(m.relationship("alice","bob",Snapshot(3,8),allowed_evidence=("a",))["trust"]["status"],"conflict")
    def test_invalid_delivery_order(self):
        for d in (delivery(at=1),delivery(rev=0),delivery(event="missing")):
            with self.assertRaises(ProjectionError):EpisodeMemory([self.event],[d])
    def test_invalid_relation_grounding(self):
        for r in (change(actor="carol"),change(target="carol"),change(at=4),change(rev=1),change(evidence="missing")):
            with self.assertRaises(ProjectionError):EpisodeMemory([self.event],[self.a],[r])
    def test_duplicate_ids(self):
        with self.assertRaises(ProjectionError):EpisodeMemory([self.event],[self.a,self.a])
    def test_no_inferred_relationship(self):
        m=EpisodeMemory([self.event],[self.a])
        self.assertEqual(m.relationship("alice","bob",Snapshot(3,8),allowed_evidence=("a",)),{})
