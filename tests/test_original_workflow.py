import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from npr_gm.original_memory_fixture import create_memory_history
from npr_gm.original_fixture import git
from npr_gm.original_workflow import create_manifest,dry_run,apply
from npr_gm.memory_projection import ProjectionError
from test_original_memory import fake

class OriginalWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()/"source";self.root.mkdir()
        self.code=Path(tmp.name).resolve()/"code";self.code.mkdir()
        self.private=Path(tmp.name).resolve()/"private_data"
        self.manifest=self.private/"review.json";self.index=self.private/"mem.sqlite"
        self.base,self.head,self.reviews=create_memory_history(self.root)
        self.common=dict(root=self.root,code_root=self.code,manifest=self.manifest,project=fake)
    def plan(self,**kw):
        return create_manifest(**(self.common|dict(base=self.base,head=self.head,campaign="fixture",player="player")|kw))
    def approve(self):
        self.plan()
        m=json.loads(self.manifest.read_text(encoding="utf-8"))
        for row,review in zip(m["turns"],self.reviews):
            row.update(reviewer=review.reviewer,reviewed=True,annotations=[asdict(x) for x in review.annotations])
        self.manifest.write_text(json.dumps(m,ensure_ascii=False),encoding="utf-8")
    def dry(self):
        return dry_run(**self.common,index=self.index)
    def apply(self,token):
        return apply(**self.common,index=self.index,approval=token)
    def test_plan_no_private_content_no_overwrite(self):
        r=self.plan();self.assertEqual(r["turns"],3)
        raw=self.manifest.read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE",raw);self.assertNotIn("створку",raw)
        self.assertFalse(self.index.exists())
        with self.assertRaises(FileExistsError):self.plan()
        self.assertEqual(self.manifest.read_text(encoding="utf-8"),raw)
    def test_blank_review_fails(self):
        self.plan()
        with self.assertRaisesRegex(ProjectionError,"original_workflow_review_required"):self.dry()
        self.assertFalse(self.index.exists())
    def test_dry_apply_replay(self):
        self.approve();d=self.dry()
        self.assertEqual(d["would_append"],4);self.assertFalse(self.index.exists())
        r=self.apply(d["approval"]);self.assertEqual(r["appended"],4)
        before=self.index.read_bytes();d2=self.dry()
        self.assertEqual(d2["would_replay"],4);self.assertEqual(self.index.read_bytes(),before)
        self.assertEqual(self.apply(d2["approval"])["replayed"],4)
        self.assertEqual(git(self.root,"rev-parse","HEAD"),self.head)
        self.assertFalse(git(self.root,"status","--porcelain"))
    def test_manifest_edit_invalidates_approval(self):
        self.approve();d=self.dry()
        self.manifest.write_text(self.manifest.read_text(encoding="utf-8")+" ",encoding="utf-8")
        with self.assertRaisesRegex(ProjectionError,"original_workflow_approval_mismatch"):
            self.apply(d["approval"])
        self.assertFalse(self.index.exists())
    def test_target_change_invalidates_approval(self):
        self.approve();d=self.dry();self.apply(d["approval"])
        with self.assertRaisesRegex(ProjectionError,"original_workflow_approval_mismatch"):
            self.apply(d["approval"])
    def test_reordered_rows_rejected(self):
        self.approve();m=json.loads(self.manifest.read_text(encoding="utf-8"));m["turns"].reverse()
        self.manifest.write_text(json.dumps(m),encoding="utf-8")
        with self.assertRaisesRegex(ProjectionError,"original_workflow_manifest_binding"):self.dry()
    def test_source_repo_private_path_rejected(self):
        with self.assertRaisesRegex(ProjectionError,"original_workflow_private_path"):
            self.plan(manifest=self.root/"private_data"/"review.json")
    def test_busy_db_rejected(self):
        self.approve();Path(str(self.index)+"-wal").touch()
        with self.assertRaisesRegex(ProjectionError,"original_workflow_index_busy"):self.dry()
    def test_bad_annotation_no_target_mutation(self):
        self.approve();m=json.loads(self.manifest.read_text(encoding="utf-8"))
        m["turns"][-1]["annotations"][0]["quote"]="invented"
        self.manifest.write_text(json.dumps(m),encoding="utf-8")
        with self.assertRaisesRegex(ProjectionError,"original_quote_mismatch"):self.dry()
        self.assertFalse(self.index.exists())
    def test_approval_bound_to_destination(self):
        self.approve();d=self.dry()
        other=self.private/"other.sqlite"
        with self.assertRaisesRegex(ProjectionError,"original_workflow_approval_mismatch"):
            apply(**self.common,index=other,approval=d["approval"])
        self.assertFalse(other.exists())
        self.assertFalse(self.index.exists())
