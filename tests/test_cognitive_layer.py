import unittest
from npr_gm.memory_projection import Memory,Snapshot,Fact,Evidence,ProjectionError
from npr_gm.npc_planning import Goal,Requirement,Option,Intent,options,due_intents

def ev(id,actor,key,value,delivered=0,revision=1,kind="report",supersedes=()):
    return Evidence(id,actor,key,value,kind,delivered,revision,"synthetic-source","witness",supersedes)

class MemoryProjectionTests(unittest.TestCase):
    def setUp(self):
        self.m=Memory([Fact("f1","gate","open",0,1,"host"),Fact("f2","gate","closed",5,2,"host")],
                      [ev("e1","alice","gate","open"),ev("e2","bob","gate","closed",5,2),
                       ev("e3","alice","gate","closed",10,3,supersedes=("e1",))])
    def test_world_and_belief_diverge(self):
        s=Snapshot(2,7)
        self.assertEqual(self.m.world_fact("gate",s)["value"],"closed")
        self.assertEqual(self.m.belief("alice","gate",s)["value"],"open")
        self.assertEqual(self.m.belief("alice","gate",s)["status"],"belief")
    def test_future_revision_and_delivery(self):
        self.assertEqual(self.m.belief("alice","gate",Snapshot(3,9))["value"],"open")
        self.assertEqual(self.m.belief("alice","gate",Snapshot(2,12))["value"],"open")
        self.assertEqual(self.m.belief("alice","gate",Snapshot(3,12))["value"],"closed")
    def test_undelivered_not_known(self):
        self.assertEqual(self.m.belief("bob","gate",Snapshot(1,0)),{"status":"unknown"})
        self.assertEqual(self.m.belief("player","gate",Snapshot(3,15)),{"status":"unknown"})
    def test_contradictory_reports(self):
        m=Memory([], [ev("a","alice","gate","open"),ev("b","alice","gate","closed",1,2)])
        self.assertEqual(m.belief("alice","gate",Snapshot(2,2))["status"],"conflict")
    def test_world_conflict(self):
        m=Memory([Fact("a","gate","open",1,1,"host"),Fact("b","gate","closed",1,1,"host")],[])
        self.assertEqual(m.world_fact("gate",Snapshot(1,2))["status"],"conflict")
    def test_bad_supersession(self):
        with self.assertRaises(ProjectionError):Memory([], [ev("a","alice","gate","open"),ev("b","bob","gate","closed",1,2,supersedes=("a",))])
    def test_context_actor_isolation(self):
        out=self.m.context("alice",Snapshot(2,7),allowed=("e1","e2","e3"),topics=("gate",))
        self.assertEqual([x["id"] for x in out],["e1"])
        self.assertNotIn("source",out[0])
    def test_hidden_and_missing_same_failure(self):
        for id in ("e2","absent"):
            with self.assertRaisesRegex(ProjectionError,"mandatory_evidence_unavailable"):
                self.m.context("alice",Snapshot(2,7),allowed=(id,),required=(id,))
    def test_required_budget(self):
        with self.assertRaisesRegex(ProjectionError,"mandatory_evidence_budget"):
            self.m.context("alice",Snapshot(2,7),allowed=("e1",),required=("e1",),max_bytes=2)
    def test_no_stale_context(self):
        out=self.m.context("alice",Snapshot(3,12),allowed=("e1","e3"),topics=("gate",))
        self.assertEqual([x["id"] for x in out],["e3"])
    def test_same_revision_replacement_rejected(self):
        with self.assertRaises(ProjectionError):Memory([], [ev("a","alice","gate","open"),ev("b","alice","gate","closed",1,1,supersedes=("a",))])

class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.m=Memory([Fact("f","route","blocked",0,1,"host")],[ev("e","alice","route","clear")])
        self.s=Snapshot(1,2)
        self.goals=(Goal("duty",2),Goal("gain",1))
        self.o=(Option("carry","alice",(Requirement("route","clear"),),(("duty",1),("gain",-2)),"duty"),
                Option("sell","alice",(),(("gain",2),),"gain"),
                Option("wait","alice",(Requirement("message","yes"),),(),"await evidence"))
    def call(self,**kw):
        args=dict(actor="alice",player_id="player",goals=self.goals,options=self.o,authorized=("carry","sell","wait"))
        args.update(kw)
        return options(self.m,self.s,**args)
    def test_goal_conflict_and_no_commit(self):
        r=self.call()
        self.assertEqual(r["top_ids"],("carry",))
        self.assertEqual(r["uncertain"],("wait",))
        self.assertEqual(r["ready"][0]["evidence_ids"],("e",))
        self.assertIsNone(r["selected"]);self.assertFalse(r["committed"])
    def test_physical_authority_over_belief(self):
        r=self.call(authorized=("sell","wait"))
        self.assertEqual(r["top_ids"],("sell",))
    def test_changed_goal_changes_ranking(self):
        self.assertEqual(self.call(goals=(Goal("duty",1),Goal("gain",2)))["top_ids"],("sell",))
    def test_ties_retained(self):
        opts=(Option("a","alice",(),(),"a"),Option("b","alice",(),(),"b"))
        self.assertEqual(self.call(options=opts,authorized=("a","b"))["top_ids"],("a","b"))
    def test_player_not_planned(self):
        with self.assertRaises(ProjectionError):self.call(player_id="alice")
    def test_opposing_belief_blocks(self):
        opts=(Option("a","alice",(Requirement("route","blocked"),),(),"a"),)
        self.assertEqual(self.call(options=opts,authorized=("a",))["blocked_by_belief"],("a",))
    def test_deadlines_no_automatic_resolution(self):
        s=Snapshot(2,10)
        intents=(Intent("old","alice",7,"a"),Intent("later","bob",20,"b",("old",)),Intent("done","bob",3,"b",status="resolved"))
        r=due_intents(s,20,intents,player_id="player")
        self.assertEqual([x["id"] for x in r["agenda"]],["old","later"])
        self.assertTrue(r["agenda"][0]["overdue"])
        self.assertEqual(r["agenda"][1]["dependencies_unresolved"],("old",))
        self.assertEqual(r["clock"],10);self.assertFalse(r["committed"])
    def test_cancelled_dependency_not_success(self):
        r=due_intents(self.s,10,(Intent("a","alice",1,"a",status="cancelled"),Intent("b","bob",2,"b",("a",))),player_id="player")
        self.assertEqual(r["agenda"][0]["dependencies_unresolved"],("a",))
    def test_cycle_rejected(self):
        with self.assertRaises(ProjectionError):due_intents(self.s,10,(Intent("a","alice",1,"a",("b",)),Intent("b","bob",2,"b",("a",))),player_id="player")
    def test_invalid_horizon(self):
        with self.assertRaises(ProjectionError):due_intents(self.s,1,(),player_id="player")
