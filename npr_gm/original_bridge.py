"""R6-I2: read-only bridge to the pinned original NPR overlay.

Only a local explicitly selected isolated state repository is supported. The
original engine remains the authority for lag projection. Never send this
host-only result to a model; no TURN writing, full fold or visibility mapping.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from .memory_projection import need,ProjectionError

ENGINE_REVISION="3cb0fb1fdbadad44d632dc9adf16699fd239b2dd"
TURN="recovery/TURN.json"
NEXT="recovery/NEXT.json"
SHA=re.compile(r"[0-9a-f]{40}")
TURN_ID=re.compile(r"s[0-9]{2}\.text\.[0-9]{3,4}")
MAX_BLOB=4_000_000
MAX_COMMITS=128
MAX_CODE=16_000_000

def _sha(s):
    return isinstance(s,str) and SHA.fullmatch(s) is not None

def _id(s):
    return isinstance(s,str) and TURN_ID.fullmatch(s) is not None

def _blob_sha(raw):
    return hashlib.sha1(b"blob %d\0"%len(raw)+raw).hexdigest()

def _json(raw):
    def unique(pairs):
        out={}
        for k,v in pairs:
            need(k not in out,"original_duplicate_key")
            out[k]=v
        return out
    def invalid(_):
        raise ProjectionError("original_invalid_json")
    try:
        value=json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=invalid)
    except (ValueError,UnicodeError,RecursionError,TypeError):
        raise ProjectionError("original_invalid_json") from None
    need(isinstance(value,dict),"original_invalid_json")
    return value

def _git(root,*args):
    # No shell, push, fetch, checkout, hooks, implicit lazy object retrieval.
    # Require ordinary complete local objects (or explicitly prefetched code).
    env={k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0",GIT_TERMINAL_PROMPT="0",GIT_NO_LAZY_FETCH="1",
               GIT_NO_REPLACE_OBJECTS="1",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull)
    try:
        result=subprocess.run(["git","-C",str(root),*args],capture_output=True,env=env,timeout=30)
    except (OSError,subprocess.TimeoutExpired):
        raise ProjectionError("original_git_failed") from None
    need(result.returncode==0,"original_git_failed")
    return result.stdout

def _commit(root,sha):
    need(_sha(sha),"original_exact_commit_required")
    need(_git(root,"rev-parse","--verify",sha+"^{commit}").decode().strip()==sha,
         "original_exact_commit_required")
    return sha

def _read_blob(root,commit,path):
    oid=_git(root,"rev-parse","--verify",commit+":"+path).decode().strip()
    need(_sha(oid),"original_invalid_blob")
    need(_git(root,"cat-file","-t",oid).strip()==b"blob","original_invalid_blob")
    size=int(_git(root,"cat-file","-s",oid))
    need(0<size<=MAX_BLOB,"original_blob_budget")
    raw=_git(root,"cat-file","blob",oid)
    need(len(raw)==size and _blob_sha(raw)==oid,"original_blob_mismatch")
    return oid,raw

@dataclass(frozen=True)
class VerifiedTurn:
    commit:str
    sha:str
    raw:bytes

@dataclass(frozen=True)
class HostProjection:
    base_commit:str
    head_commit:str
    next_sha:str
    turn_sha:str
    cursor:str
    receipts:tuple
    packet:dict  # private host-only, may include GM_ONLY-derived information
    full_fold:bool=False
    commit_allowed:bool=False
    model_prompt_allowed:bool=False

def _turn(rec):
    need(type(rec) is VerifiedTurn and _sha(rec.commit) and _sha(rec.sha)
         and isinstance(rec.raw,bytes) and 0<len(rec.raw)<=MAX_BLOB
         and _blob_sha(rec.raw)==rec.sha,"original_blob_mismatch")
    t=_json(rec.raw)
    need(t.get("schema")=="npr-turn/2" and _id(t.get("id")),"original_turn_schema")
    return t

def project_chain(packet,base_turn,records,*,project):
    """Validate exact receipt bytes and the conservative synchronized base.

    The caller must establish Git ancestry and authoritative branch selection;
    read_local() does so for a caller-selected local first-parent history.
    This function alone is not proof of Git acceptance.
    """
    need(isinstance(packet,dict) and callable(project) and isinstance(records,tuple)
         and len(records)<=MAX_COMMITS,"original_invalid_projection")
    need(not packet.get("fold_errors") and not packet.get("state_errors"),"original_fold_blocked")
    t0=_turn(base_turn);cursor=t0["id"]
    lag=packet.get("lag")
    need(isinstance(lag,dict) and packet.get("cursor")==cursor
         and lag.get("recorded_turn")==cursor and packet.get("turn_file")==base_turn.sha
         and _id(packet.get("next_id")) and lag.get("dice_for")==packet["next_id"],
         "original_base_not_synchronized")
    last=base_turn;seen={cursor};payload=[]
    for rec in records:
        t=_turn(rec)
        # Amendments require a new authoritative fold; never silently project
        # divergent history or count an identical blob twice.
        need(not t.get("amend") and t["id"] not in seen,"original_amend_or_replay")
        review=t.get("review")
        need(isinstance(review,dict) and review.get("predecessor")==cursor,"original_receipt_gap")
        if not payload:need(t["id"]==packet["next_id"],"original_receipt_gap")
        seen.add(t["id"]);cursor=t["id"];last=rec
        payload.append({"turn":t,"sha":rec.sha})
    # Original overlay validates turn shape, time, sequence, and partial
    # derived data; do not reconstruct resource rules in this adapter.
    # Round-trip copy avoids caller mutation; catch original diagnostics
    # without leaking state text in exceptions.
    try:
        out=project(json.loads(json.dumps(packet,ensure_ascii=False,allow_nan=False)),payload)
    except Exception:
        raise ProjectionError("original_projection_failed") from None
    need(isinstance(out,dict) and not out.get("fold_errors") and not out.get("state_errors"),
         "original_projection_blocked")
    status=out.get("lag_status")
    if records:
        need(isinstance(status,dict) and status.get("status")=="projected"
             and status.get("write_allowed") is True and not status.get("errors"),
             "original_projection_blocked")
    elif status is not None:
        need(isinstance(status,dict) and status.get("write_allowed") is True,
             "original_projection_blocked")
    need(out.get("cursor")==cursor and out.get("turn_file")==last.sha
         and _id(out.get("next_id")),"original_projection_mismatch")
    return out

def read_local(root,base_commit,head_commit,*,project):
    """Read an explicit local first-parent range with unchanged NEXT.

    Any new NEXT requires a fresh synchronized base. Reject incomplete
    histories, rewrites and gaps rather than guessing. No remote or worktree
    content is trusted. The supplied head is not necessarily a remote head.
    """
    root=Path(root).resolve()
    base=_commit(root,base_commit);head=_commit(root,head_commit)
    next_sha,next_raw=_read_blob(root,base,NEXT)
    head_next,_=_read_blob(root,head,NEXT)
    need(next_sha==head_next,"original_next_changed_refresh")
    sha,raw=_read_blob(root,base,TURN)
    initial=VerifiedTurn(base,sha,raw)
    commits=_git(root,"rev-list","--first-parent","--reverse",base+".."+head).decode().splitlines()
    need(len(commits)<=MAX_COMMITS,"original_history_budget")
    previous=base;records=[]
    for commit in commits:
        need(_sha(commit),"original_invalid_history")
        parent=_git(root,"rev-parse","--verify",commit+"^1").decode().strip()
        need(parent==previous,"original_history_diverged")
        # A changed intermediate NEXT (even if restored later) invalidates base.
        current_next,_=_read_blob(root,commit,NEXT)
        need(current_next==next_sha,"original_next_changed_refresh")
        current_sha,current_raw=_read_blob(root,commit,TURN)
        if current_sha!=sha:
            records.append(VerifiedTurn(commit,current_sha,current_raw))
            sha=current_sha
        previous=commit
    need(previous==head,"original_history_diverged")
    out=project_chain(_json(next_raw),initial,tuple(records),project=project)
    return HostProjection(base,head,next_sha,sha,out["cursor"],tuple(records),out)

class OriginalEngine:
    """Execute only pinned committed Python source in an ephemeral code export.

    Original code is trusted, not sandboxed against malicious Python. Child
    runs with isolated import path, no campaign files, no Git credentials
    inherited by this wrapper. Actual game files are never copied here.
    """
    def __init__(self,root):
        self.root=Path(root).resolve()
    def project(self,packet,records):
        rev=_commit(self.root,ENGINE_REVISION)
        tree=_git(self.root,"ls-tree","-r","-z",rev,"--","rpg_engine")
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp);total=0;files=0
            for entry in tree.split(b"\0"):
                if not entry:continue
                meta,path=entry.split(b"\t",1)
                mode,kind,oid=meta.decode().split()
                name=path.decode("utf-8")
                if not name.endswith(".py"):continue
                need(re.fullmatch(r"rpg_engine/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py",name)
                     and mode in ("100644","100755") and kind=="blob" and _sha(oid),
                     "original_code_path")
                found,raw=_read_blob(self.root,rev,name)
                need(found==oid,"original_blob_mismatch")
                total+=len(raw);files+=1
                need(total<=MAX_CODE and files<=256,"original_code_budget")
                p=directory/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
            need((directory/"rpg_engine"/"overlay.py").is_file(),"original_engine_missing")
            script=("import sys,json; sys.path.insert(0,sys.argv[1]); "
                    "from rpg_engine import overlay; "
                    "x=json.load(sys.stdin); json.dump(overlay.project(x['packet'],x['records']),sys.stdout,"
                    "ensure_ascii=False,allow_nan=False)")
            raw=json.dumps({"packet":packet,"records":records},ensure_ascii=False,allow_nan=False).encode("utf-8")
            env={k:v for k,v in os.environ.items() if k in ("PATH","SYSTEMROOT","WINDIR","LANG","LC_ALL","TMP","TEMP","TMPDIR")}
            try:
                result=subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",script,tmp],
                    input=raw,capture_output=True,cwd=tmp,env=env,timeout=60)
            except (OSError,subprocess.TimeoutExpired):
                raise ProjectionError("original_engine_failed") from None
            need(result.returncode==0 and len(result.stdout)<=MAX_BLOB,"original_engine_failed")
            return _json(result.stdout)
