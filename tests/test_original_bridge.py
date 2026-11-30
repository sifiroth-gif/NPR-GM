import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from npr_gm.original_bridge import read_local,project_chain,VerifiedTurn,_blob_sha,TURN,NEXT
from npr_gm.original_fixture import create,save,commit,turn,git
from npr_gm.memory_projection import ProjectionError

def fake(packet,records):
    if records:
        packet["cursor"]=records[-1]["turn"]["id"]
        packet["turn_file"]=records[-1]["sha"]
        packet["next_id"]="s01.text.004"
        packet["lag_status"]={"status":"projected","write_allowed":True,"errors":[]}
        packet.pop("dice",None);packet.pop("must",None)
    return packet

class OriginalBridgeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.base,self.one,self.head,self.pack=create(self.root)
    def test_exact_history_and_dirty_worktree_ignored(self):
        original=(self.root/TURN).read_bytes()
        (self.root/TURN).write_text("dirty",encoding="utf-8")
        p=read_local(self.root,self.base,self.head,project=fake)
        self.assertEqual(p.cursor,"s01.text.003")
        self.assertEqual(p.turn_sha,_blob_sha(original))
        self.assertEqual(len(p.receipts),2)
        self.assertFalse(p.commit_allowed);self.assertFalse(p.model_prompt_allowed)
        self.assertFalse(p.full_fold)
        self.assertEqual((self.root/TURN).read_text(),"dirty")
        self.assertEqual(git(self.root,"rev-parse","HEAD"),self.head)
    def test_no_lag(self):
        p=read_local(self.root,self.base,self.base,project=fake)
        self.assertEqual(p.receipts,())
        self.assertEqual(p.cursor,self.pack["cursor"])
    def test_next_changed_requires_refresh(self):
        save(self.root,NEXT,self.pack|{"header":"changed"})
        new=commit(self.root,"changed NEXT")
        with self.assertRaisesRegex(ProjectionError,"original_next_changed_refresh"):
            read_local(self.root,self.base,new,project=fake)
    def test_changed_then_restored_next_detected(self):
        save(self.root,NEXT,self.pack|{"header":"changed"});commit(self.root,"changed NEXT")
        save(self.root,NEXT,self.pack);new=commit(self.root,"restored NEXT")
        with self.assertRaisesRegex(ProjectionError,"original_next_changed_refresh"):
            read_local(self.root,self.base,new,project=fake)
    def test_wrong_predecessor(self):
        save(self.root,TURN,turn(4,"0006-01-01T10:12:00",review={"predecessor":"s01.text.001"}))
        new=commit(self.root,"wrong predecessor")
        with self.assertRaisesRegex(ProjectionError,"original_receipt_gap"):
            read_local(self.root,self.base,new,project=fake)
    def test_amend_or_replay(self):
        save(self.root,TURN,turn(3,"0006-01-01T10:10:00",amend=True))
        new=commit(self.root,"amend")
        with self.assertRaisesRegex(ProjectionError,"original_amend_or_replay"):
            read_local(self.root,self.base,new,project=fake)
    def test_fold_errors_block(self):
        sha=save(self.root,TURN,turn(4,"0006-01-01T10:12:00"))
        save(self.root,NEXT,self.pack|{"cursor":"s01.text.004","turn_file":sha,"fold_errors":["bad"]})
        new=commit(self.root,"blocked")
        with self.assertRaisesRegex(ProjectionError,"original_fold_blocked"):
            read_local(self.root,new,new,project=fake)
    def test_hash_exact_not_reserialized(self):
        raw=git(self.root,"show",self.base+":"+TURN).encode()+b"\n"
        rec=VerifiedTurn(self.base,_blob_sha(raw),raw)
        # Hash computed from actual bytes; altered serialization rejected.
        with self.assertRaisesRegex(ProjectionError,"original_blob_mismatch"):
            project_chain(self.pack,replace(rec,raw=raw+b" "),(),project=fake)
    def test_projector_cannot_claim_blocked_result(self):
        def blocked(p,r):
            out=fake(p,r);out["lag_status"]={"status":"uncertain","write_allowed":False}
            return out
        with self.assertRaisesRegex(ProjectionError,"original_projection_blocked"):
            read_local(self.root,self.base,self.head,project=blocked)
    def test_original_failure_redacted(self):
        def broken(*a):raise ValueError("SECRET RAW")
        with self.assertRaisesRegex(ProjectionError,"^original_projection_failed$"):
            read_local(self.root,self.base,self.head,project=broken)
    def test_requires_exact_commit(self):
        with self.assertRaisesRegex(ProjectionError,"original_exact_commit_required"):
            read_local(self.root,self.base,"HEAD",project=fake)
