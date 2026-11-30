import unittest
from npr_gm.knowledge import load
from npr_gm.knowledge_search import retrieve
from npr_gm.smoke import summarize
from npr_gm.hardware import probe

class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.cards=load()[1]
    def test_default_excludes_drafts(self):
        self.assertEqual(retrieve("синаптическая передача",self.cards),[])
    def test_search(self):
        rows=retrieve("синаптическая передача",self.cards,"neurophysiology",allow_draft=True)
        self.assertEqual(rows[0]["id"],"K008")
        self.assertFalse(rows[0]["train_eligible"])
        self.assertTrue(rows[0]["url"].startswith("https://"))
    def test_domain_scope(self):
        self.assertEqual(retrieve("синаптическая передача",self.cards,"biology",scope="unknown",allow_draft=True),[])
    def test_no_hit(self):
        self.assertEqual(retrieve("zzzzqwerty",self.cards,allow_draft=True),[])
    def test_limit(self):
        with self.assertRaises(ValueError): retrieve("сон",self.cards,limit=0)
    def test_smoke_summary(self):
        s=summarize([{"seconds":2,"errors":[]},{"seconds":4,"errors":["schema"]},{"seconds":None,"errors":["transport:TimeoutError"]}])
        self.assertEqual((s["responses"],s["automatic_pass"],s["median_response_seconds"]),(2,1,3))
    def test_probe(self):
        p=probe()
        self.assertIn("physical_ram_bytes",p)
        self.assertNotIn("hostname",p)

    def test_smoke_private_review_output(self):
        import contextlib
        import io
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from npr_gm import smoke
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"private_data"/"review.jsonl"
            args=["smoke","--model","fixture","--cases","E01","--review-output",str(out)]
            answer={"scene":"PRIVATE_TEST_OUTPUT","facts_used":[],"actions":[],"clock_advance":0}
            capture=io.StringIO()
            with patch("sys.argv",args), patch.object(smoke,"generate",return_value=(answer,json.dumps(answer),1.0,{})) as gen, contextlib.redirect_stdout(capture):
                smoke.main()
                self.assertEqual(gen.call_count,1)
                self.assertEqual(gen.call_args.kwargs["thinking"],False)
                self.assertEqual(gen.call_args.kwargs["max_tokens"],384)
                self.assertNotIn("PRIVATE_TEST_OUTPUT",capture.getvalue())
                row=json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual(row["answer"],answer)
                self.assertIsNone(row["manual_review"])
                with self.assertRaises(FileExistsError):smoke.main()
                self.assertEqual(gen.call_count,1)
            with patch("sys.argv",args[:-1]+[str(Path(tmp)/"public.jsonl")]),patch.object(smoke,"generate") as gen:
                with self.assertRaises(ValueError):smoke.main()
                gen.assert_not_called()
