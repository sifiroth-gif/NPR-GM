import unittest
from npr_gm.memory_projection import Snapshot,ProjectionError
from npr_gm.episode_memory import Event,Delivery,EpisodeMemory
from npr_gm.narrative_agenda import Ending,Thread,Consequence,agenda,echoes
from npr_gm.context_benchmark import run

ENDS=(Ending("yes","resolved","success"),Ending("no","failed","failure"),Ending("none","nothing","no change"))
class NarrativeTests(unittest.TestCase):
    def test_deadlines_no_forced_outcome(self):
        t=Thread("t","Question",0,1,5,ENDS)
        result=agenda(Snapshot(1,6),10,[t])
        self.assertEqual(result["agenda"][0]["ending_ids"],("yes","no","none"))
        self.assertTrue(result["agenda"][0]["overdue"])
        self.assertEqual(result["clock"],6)
        self.assertFalse(result["committed"])
    def test_closed_and_future_excluded(self):
        ts=[Thread("a","Question",0,1,5,ENDS,"closed","none"),Thread("b","Question",0,3,5,ENDS),
            Thread("c","Question",0,1,20,ENDS)]
        self.assertEqual(agenda(Snapshot(2,6),10,ts)["agenda"],[])
    def test_failure_and_nothing_required(self):
        with self.assertRaises(ProjectionError):agenda(Snapshot(1,6),10,[Thread("t","Question",0,1,5,ENDS[:1])])
    def test_invalid_resolution(self):
        with self.assertRaises(ProjectionError):agenda(Snapshot(1,6),10,[Thread("t","Question",0,1,5,ENDS,"closed","missing")])
    def test_echo_delivery_only_and_no_repeat(self):
        ep=EpisodeMemory([Event("e",1,1,"SECRET_INTERNAL","host")],[
            Delivery("d","e","player",2,2,"letter","Visible outcome","report",(),("debt",)),
            Delivery("h","e","npc",2,2,"private","SECRET_ACCOUNT","report",(),("debt",))])
        cs=[Consequence("a","SECRET_THREAD","d","closure",("debt",)),Consequence("b","t","h","closure",("debt",))]
        def recall(s=Snapshot(2,3),shown=(),topics=("debt",)):
            return echoes(ep,s,player_id="player",consequences=cs,allowed_deliveries=("d","h"),topics=topics,already_shown=shown)
        r=recall()
        self.assertEqual([x["id"] for x in r],["d"])
        self.assertNotIn("SECRET_",str(r))
        self.assertEqual(recall(shown=("d",)),[])
        self.assertEqual(recall(s=Snapshot(1,3)),[])
        self.assertEqual(recall(topics=("other",)),[])
    def test_benchmark_fixture_with_fake_counter(self):
        rows=run(lambda messages:sum(len(x["content"].encode("utf-8")) for x in messages)//4+10)
        self.assertEqual([x["history_episodes"] for x in rows],[64,256,1024])
        self.assertTrue(all(x["selected_episodes"]==4 and x["hidden_leaks"]==0 for x in rows))
