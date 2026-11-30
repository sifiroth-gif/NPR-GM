import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from npr_gm.intake import route_request,require_played
from npr_gm.lab_pipeline import LabPipeline
from npr_gm.memory_index import Anchor,GENESIS
from npr_gm.memory_projection import ProjectionError
from npr_gm.sandbox import Outcome
from npr_gm.context_assembly import Grants,Budget

class IntakeTests(unittest.TestCase):
    def test_explicit_technical_request(self):
        r=route_request("  МАСТЕРУ : уточни правила перемещения. ")
        self.assertEqual((r.kind,r.body),("ooc","уточни правила перемещения."))
        self.assertIn("ещё не применена",r.acknowledgment)
    def test_ordinary_dialogue_is_not_ooc(self):
        for s in ("Мастер, у тебя есть верёвка?", "Я сказал мастеру: принеси лампу.", "#проверяю ремень#"):
            self.assertEqual(route_request(s).kind,"played")
    def test_mixed_requests_fail_closed(self):
        s="#проверяю лестницу#\n  Мастеру: уточни порядок."
        self.assertEqual(route_request(s).kind,"mixed")
        with self.assertRaisesRegex(ProjectionError,"intake_not_played"):require_played(s)
    def test_empty_command(self):
        with self.assertRaisesRegex(ProjectionError,"intake_empty_ooc"):
            route_request("Мастеру:  ")
    def test_no_inference_no_world_change_and_no_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"private_data"/"world.sqlite"
            with LabPipeline(path,player_id="player",initial_resources=7) as lab:
                genesis=Anchor(0,0,GENESIS)
                def resolve(anchor,request):
                    return lab.resolve(anchor,request=request,sources=(),
                        outcomes=(Outcome("step",1,2,(),"Шаг завершён."),),
                        selected_outcome="step",outcome_kind="observation",topics=("path",))
                with patch("npr_gm.lab_pipeline.Sandbox") as engine,patch("npr_gm.lab_pipeline.propose_scene") as infer:
                    for command in ("Мастеру: поясни структуру.", "#шагаю#\nМастеру: поясни правила."):
                        self.assertNotEqual(lab.intake(command).kind,"played")
                        with self.assertRaisesRegex(ProjectionError,"intake_not_played"):
                            resolve(genesis,command)
                    self.assertEqual(lab.index.head(),genesis)
                    self.assertIsNone(lab.current_receipt())
                    engine.assert_not_called();infer.assert_not_called()
                r=resolve(genesis,"#делаю шаг#")
                with patch("npr_gm.lab_pipeline.propose_scene") as infer:
                    self.assertEqual(lab.intake("Мастеру: обсудим правила.").kind,"ooc")
                    with self.assertRaisesRegex(ProjectionError,"intake_not_played"):
                        resolve(r.anchor,"Мастеру: обсудим правила.")
                    with self.assertRaisesRegex(ProjectionError,"intake_not_played"):
                        lab.prepare(r,request="Мастеру: обсудим правила.",scene="Место",
                            grants=Grants(),budget=Budget(4096,384),count=lambda m:1,topics=("path",))
                    infer.assert_not_called()
                    self.assertEqual(lab.current_receipt(),r)
            with LabPipeline(path,player_id="player",initial_resources=999) as reopened:
                self.assertEqual(reopened.current_receipt(),r)
