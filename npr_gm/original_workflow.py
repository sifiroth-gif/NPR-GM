"""R6-I4: local review manifest, dry run and explicit import.

No remote fetch, live branch writes, automatic annotation or model calls.
Use an isolated, complete local state checkout and pinned original code.
Only the bounded unchanged-NEXT suffix is supported. Manifest metadata and
annotations are private; stdout contains counts/digests, not campaign text.
Single trusted local operator; keep source, manifest and target quiescent
during each import. This is not a security sandbox for hostile local code.
"""
import argparse
from dataclasses import asdict,fields
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from .original_bridge import OriginalEngine,ENGINE_REVISION,read_local,_turn,_json,_sha
from .original_memory import Annotation,TurnReview,import_local
from .memory_projection import need,ident,ProjectionError

SCHEMA="npr-original-review/1"
LIMIT=4_000_000

def _private(path,roots,*,suffix):
    raw=Path(path).absolute()
    p=raw.resolve()
    need(raw==p and "private_data" in p.parts[:-1] and p.suffix==suffix
         and all(not p.is_relative_to(Path(r).resolve()) for r in roots),
         "original_workflow_private_path")
    return p

def _write_new(path,obj):
    data=(json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode("utf-8")
    need(len(data)<=LIMIT,"original_workflow_manifest_limit")
    path.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation; never overwrite existing work.
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as out:
        out.write(data)

def _read(path):
    need(path.is_file() and 0<path.stat().st_size<=LIMIT,"original_workflow_manifest_limit")
    raw=path.read_bytes()
    need(0<len(raw)<=LIMIT,"original_workflow_manifest_limit")
    return _json(raw),hashlib.sha256(raw).hexdigest()

def _rows(projection):
    return [{"turn_id":_turn(r)["id"],"blob":r.sha,"commit":r.commit,
             "kind":_turn(r).get("kind","played")} for r in projection.receipts]

def create_manifest(*,root,code_root,base,head,campaign,player,manifest,project):
    path=_private(manifest,(root,code_root),suffix=".json")
    need(ident(campaign) and len(campaign)<=80 and ident(player),"original_workflow_identity")
    p=read_local(root,base,head,project=project)
    rows=[dict(r,reviewer="",reviewed=False,annotations=[]) for r in _rows(p)]
    _write_new(path,{"schema":SCHEMA,"engine_revision":ENGINE_REVISION,
        "campaign":campaign,"player":player,"base":base,"head":head,
        "next_sha":p.next_sha,"turns":rows})
    return {"turns":len(rows),"reviewed":0,"manifest_created":True,"imported":False}

def _load_review(*,root,code_root,manifest,project):
    path=_private(manifest,(root,code_root),suffix=".json")
    m,sha=_read(path)
    need(set(m)=={"schema","engine_revision","campaign","player","base","head","next_sha","turns"}
         and m["schema"]==SCHEMA and m["engine_revision"]==ENGINE_REVISION
         and ident(m["campaign"]) and len(m["campaign"])<=80 and ident(m["player"])
         and _sha(m["base"]) and _sha(m["head"]) and _sha(m["next_sha"])
         and isinstance(m["turns"],list),"original_workflow_manifest_schema")
    p=read_local(root,m["base"],m["head"],project=project)
    rows=_rows(p)
    need(p.next_sha==m["next_sha"] and len(rows)==len(m["turns"]),"original_workflow_manifest_binding")
    reviews=[]
    keys={f.name for f in fields(Annotation)}
    required={"mode","path","quote","reason"}
    for row,expected in zip(m["turns"],rows):
        need(isinstance(row,dict) and set(row)==set(expected)|{"reviewer","reviewed","annotations"}
             and all(row[k]==v for k,v in expected.items()),"original_workflow_manifest_binding")
        need(row["reviewed"] is True and ident(row["reviewer"])
             and isinstance(row["annotations"],list) and len(row["annotations"])<=32,
             "original_workflow_review_required")
        annotations=[]
        for a in row["annotations"]:
            need(isinstance(a,dict) and required<=set(a)<=keys,"original_workflow_annotation_schema")
            a=dict(a)
            for k in ("path","subjects","topics","supersedes"):
                if k in a:
                    need(isinstance(a[k],list),"original_workflow_annotation_schema")
                    a[k]=tuple(a[k])
            annotations.append(Annotation(**a))
        reviews.append(TurnReview(row["turn_id"],row["blob"],row["reviewer"],tuple(annotations)))
    return m,sha,tuple(reviews)

def _target_signature(path):
    for suffix in ("-wal","-shm","-journal"):
        need(not Path(str(path)+suffix).exists(),"original_workflow_index_busy")
    if not path.exists():return None
    need(path.is_file(),"original_workflow_index_path")
    # Read-only file fingerprint, never open the original SQLite for writing.
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def _approval(sha,prior,target):
    # Also bind the selected destination, including when it does not yet exist.
    return hashlib.sha256(json.dumps([sha,prior,str(target)],separators=(",",":")).encode()).hexdigest()

def _invoke(path,root,m,reviews,project):
    return import_local(path,campaign=m["campaign"],root=root,base_commit=m["base"],
        head_commit=m["head"],player_id=m["player"],reviews=reviews,project=project)

def dry_run(*,root,code_root,manifest,index,project):
    target=_private(index,(root,code_root),suffix=".sqlite")
    m,sha,reviews=_load_review(root=root,code_root=code_root,manifest=manifest,project=project)
    prior=_target_signature(target)
    with tempfile.TemporaryDirectory() as tmp:
        probe=Path(tmp)/"private_data"/"probe.sqlite"
        if prior is not None:
            probe.parent.mkdir()
            shutil.copyfile(target,probe)
            need(_target_signature(target)==prior and _target_signature(probe)==prior,
                 "original_workflow_index_changed")
        r=_invoke(probe,root,m,reviews,project)
    need(_target_signature(target)==prior,"original_workflow_index_changed")
    # Bind exact manifest bytes and existing target content. A subsequent
    # import after a crash requires a new dry run of the remaining prefix.
    approval=_approval(sha,prior,target)
    return {"dry_run":True,"manifest_sha256":sha,"approval":approval,
            "would_append":r.appended,"would_replay":r.replayed,
            "projected_records":r.projected_records,"reviewed_turns":r.reviewed_turns,
            "target_changed":False,"full_fold":False}

def apply(*,root,code_root,manifest,index,approval,project):
    target=_private(index,(root,code_root),suffix=".sqlite")
    # Repeat validation against current target before any persistent mutation.
    check=dry_run(root=root,code_root=code_root,manifest=manifest,index=index,project=project)
    need(approval==check["approval"],"original_workflow_approval_mismatch")
    m,sha,reviews=_load_review(root=root,code_root=code_root,manifest=manifest,project=project)
    prior=_target_signature(target)
    expected=_approval(sha,prior,target)
    need(expected==approval,"original_workflow_approval_mismatch")
    r=_invoke(target,root,m,reviews,project)
    return {"imported":True,"appended":r.appended,"replayed":r.replayed,
            "projected_records":r.projected_records,"reviewed_turns":r.reviewed_turns,
            "game_written":False,"full_fold":False}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True,help="isolated local state checkout")
    p.add_argument("--code-root",required=True,help="local pinned original code")
    p.add_argument("--manifest",required=True)
    sub=p.add_subparsers(dest="command",required=True)
    c=sub.add_parser("plan")
    for x in ("base","head","campaign","player"):c.add_argument("--"+x,required=True)
    d=sub.add_parser("dry-run");d.add_argument("--index",required=True)
    a=sub.add_parser("apply");a.add_argument("--index",required=True);a.add_argument("--approval",required=True)
    args=vars(p.parse_args(argv));command=args.pop("command")
    args["project"]=OriginalEngine(args["code_root"]).project
    try:
        result={"plan":create_manifest,"dry-run":dry_run,"apply":apply}[command](**args)
    except (ProjectionError,OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
        # Private paths, quotes, database contents and raw exceptions never logged.
        code=str(exc)
        safe=code if code.isidentifier() and code.startswith(("original_","index_","invalid_","record_","duplicate_","private_")) else "local_workflow_failed"
        print(json.dumps({"error":safe}),flush=True)
        return 1
    print(json.dumps(result,sort_keys=True),flush=True)
    return 0
if __name__=="__main__":raise SystemExit(main())
