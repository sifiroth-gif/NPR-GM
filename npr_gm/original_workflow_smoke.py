"""CLI smoke on public synthetic history with actual pinned original overlay."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from .original_memory_fixture import create_memory_history
from .original_fixture import git
from .original_bridge import ENGINE_REVISION
from .memory_projection import need

def run(code_root):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp).resolve()/"source";root.mkdir()
        private=Path(tmp).resolve()/"private_data"
        manifest=private/"review.json";index=private/"mem.sqlite"
        base,head,reviews=create_memory_history(root)
        cmd=[sys.executable,"-m","npr_gm.original_workflow","--root",str(root),
             "--code-root",str(Path(code_root).resolve()),"--manifest",str(manifest)]
        def call(*args,ok=True):
            r=subprocess.run(cmd+list(args),capture_output=True,timeout=180)
            need((r.returncode==0)==ok and not r.stderr,"workflow_smoke_exit")
            need(not any(s in r.stdout for s in (b"PRIVATE_OPEN",b"PRIVATE_KNOWLEDGE")),
                 "workflow_smoke_stdout")
            return json.loads(r.stdout)
        plan=call("plan","--base",base,"--head",head,"--campaign","fixture","--player","player")
        need(plan["turns"]==3 and not index.exists(),"workflow_smoke_plan")
        blocked=call("dry-run","--index",str(index),ok=False)
        need(blocked["error"]=="original_workflow_review_required" and not index.exists(),
             "workflow_smoke_review")
        m=json.loads(manifest.read_text(encoding="utf-8"))
        for row,review in zip(m["turns"],reviews):
            row.update(reviewer=review.reviewer,reviewed=True,annotations=[asdict(x) for x in review.annotations])
        manifest.write_text(json.dumps(m,ensure_ascii=False),encoding="utf-8")
        d=call("dry-run","--index",str(index))
        need(d["would_append"]==4 and not index.exists(),"workflow_smoke_dry")
        other=private/"other.sqlite"
        blocked=call("apply","--index",str(other),"--approval",d["approval"],ok=False)
        need(blocked["error"]=="original_workflow_approval_mismatch" and not other.exists(),
             "workflow_smoke_target")
        r=call("apply","--index",str(index),"--approval",d["approval"])
        need(r["appended"]==4 and r["projected_records"]==8 and index.exists(),
             "workflow_smoke_import")
        before=index.read_bytes()
        replay=call("dry-run","--index",str(index))
        need(replay["would_replay"]==4 and index.read_bytes()==before,"workflow_smoke_replay")
        final=call("apply","--index",str(index),"--approval",replay["approval"])
        need(final["replayed"]==4 and final["appended"]==0 and index.read_bytes()==before,
             "workflow_smoke_replay")
        need(git(root,"rev-parse","HEAD")==head and not git(root,"status","--porcelain"),
             "workflow_smoke_git")
        return {"diagnostic":"original_workflow_v1","engine_revision":ENGINE_REVISION,
                "reviewed_turns":3,"appended":4,"projected_records":8,"replayed":4,
                "unreviewed_blocked":True,"wrong_destination_blocked":True,"dry_run_unchanged":True,
                "git_unchanged":True,"full_fold":False,"model_run":False,"published":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--code-root",required=True)
    a=p.parse_args()
    print(json.dumps(run(a.code_root),sort_keys=True),flush=True)
if __name__=="__main__":main()
