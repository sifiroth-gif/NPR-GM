import json
import unittest
from npr_gm.memory_projection import Memory,Snapshot,Evidence,Fact,ProjectionError
from npr_gm.episode_memory import Event,Delivery,RelationChange,EpisodeMemory
from npr_gm.context_assembly import Grants,Budget,player_context,npc_context,publication_messages

def measure(messages):
    # Deterministic fake counter for unit tests, not actual tokens.
    return sum(len(x["content"].encode("utf-8")) for x in messages)//4+10

def ev(i,actor,key,value,at=1,rev=1):
    return Evidence(i,actor,key,value,"report",at,rev,"internal path","letter")

class ContextAssemblyTests(unittest.TestCase):
    def setUp(self):
        self.m=Memory([Fact("truth","gate","SECRET_WORLD",0,1,"host")],
            [ev("a","player","gate","open"),ev("b","player","gate","closed",2,2),
             ev("n","npc","gate","SECRET_NPC"),ev("future","player","other","FUTURE",20,3),
             ev("d","player","other","unrelated")])
        self.ep=EpisodeMemory([Event("e",0,1,"SECRET_EVENT","private path")],
            [Delivery("p","e","player",1,1,"letter","old promise","report",("npc",),("gate",)),
             Delivery("q","e","npc",1,1,"witness","private account","observation",("player",),("gate",))],
            [RelationChange("r","npc","player","trust","wary","SECRET_REASON",1,1,"q")])
        self.s=Snapshot(2,5)
    def player(self,g,b=Budget(2048,512),count=measure):
        return player_context(self.m,self.ep,self.s,player_id="player",grants=g,budget=b,count=count,scene="Сцена.",request="Смотрю.")
    def body(self,p):
        return json.loads(p.messages()[1]["content"])
    def test_conflict_atomic(self):
        p=self.player(Grants(("a","b"),("a",),topics=("gate",)))
        row=self.body(p)["evidence"][0]
        self.assertEqual(row["status"],"conflict")
        self.assertEqual({x["id"] for x in row["records"]},{"a","b"})
    def test_partial_conflict_grant(self):
        self.assertEqual(self.body(self.player(Grants(("a",),topics=("gate",))))["evidence"],[])
        with self.assertRaisesRegex(ProjectionError,"mandatory_context_unavailable"):
            self.player(Grants(("a",),("a",)))
    def test_hidden_and_future_omitted(self):
        p=self.player(Grants(("a","b","n","future","d"),episodes=("p","q"),topics=("gate","other")))
        raw=str(p.messages())
        for secret in ("SECRET_WORLD","SECRET_NPC","SECRET_EVENT","FUTURE","private account","internal path"):
            self.assertNotIn(secret,raw)
        self.assertEqual([x["id"] for x in self.body(p)["episodes"]],["p"])
    def test_required_omission_blocks(self):
        for eid in ("n","future","absent"):
            with self.assertRaisesRegex(ProjectionError,"mandatory_context_unavailable"):
                self.player(Grants((eid,),(eid,)))
    def test_budget_atomic_conflict(self):
        p=self.player(Grants(("a","b"),topics=("gate",)),Budget(2048,512,1))
        self.assertEqual(self.body(p)["evidence"],[])
        with self.assertRaisesRegex(ProjectionError,"mandatory_context_budget"):
            self.player(Grants(("a","b"),("a",)),Budget(2048,512,1))
    def test_exact_complete_prompt_counter_and_reserve(self):
        p=self.player(Grants(("a","b"),("a",),episodes=("p",),topics=("gate",)))
        self.assertEqual(p.input_tokens,measure(p.messages()))
        self.assertLessEqual(p.input_tokens+p.reserved_tokens,2048)
        with self.assertRaisesRegex(ProjectionError,"mandatory_context_budget"):
            self.player(Grants(),Budget(128,127))
    def test_required_episode_before_optional(self):
        p=self.player(Grants(("a","b"),episodes=("p",),required_episodes=("p",),topics=("gate",)),Budget(2048,512,1))
        self.assertEqual(self.body(p)["evidence"],[])
        self.assertEqual(self.body(p)["episodes"][0]["id"],"p")
    def test_npc_packet_rejected_by_publication(self):
        p=npc_context(self.m,self.ep,self.s,actor="npc",player_id="player",
            grants=Grants(("n",),episodes=("q",),topics=("gate",),relation_targets=("player",)),
            budget=Budget(2048,512),count=measure,scene="Сцена.",request="Решение NPC.")
        self.assertIn("SECRET_REASON",str(p.messages()))
        with self.assertRaisesRegex(ProjectionError,"internal_context_not_publishable"):
            publication_messages(p)
        with self.assertRaisesRegex(ProjectionError,"internal_grant_in_player_context"):
            self.player(Grants(relation_targets=("npc",)))
    def test_relation_without_selected_episode_absent(self):
        p=npc_context(self.m,self.ep,self.s,actor="npc",player_id="player",
            grants=Grants(("n",),("n",),episodes=("q",),topics=("gate",),relation_targets=("player",)),
            budget=Budget(2048,512,1),count=measure,scene="Сцена.",request="Решение NPC.")
        self.assertEqual(self.body(p)["relationships"],[])
    def test_no_player_as_npc(self):
        with self.assertRaises(ProjectionError):npc_context(self.m,self.ep,self.s,actor="player",player_id="player",
            grants=Grants(),budget=Budget(2048,512),count=measure,scene="Сцена.",request="Действие.")
    def test_bad_counter(self):
        with self.assertRaisesRegex(ProjectionError,"invalid_token_count"):self.player(Grants(),count=lambda _:False)
    def test_player_publication_and_copy(self):
        p=self.player(Grants())
        m=publication_messages(p);m[0]["content"]="changed"
        self.assertNotEqual(p.messages()[0]["content"],"changed")
