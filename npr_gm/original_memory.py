"""R6-I3: explicit reviewed, source-bound import of original confirmed receipts.

A synchronized base is a checkpoint, NOT a reconstruction of preceding memory.
Only the bounded contiguous suffix is admitted. No automatic extraction from
GM_ONLY/NEXT, no inferred channel, no proof of semantic correctness from an
exact quote. Trusted local reviewer owns classification and subject/topic tags.
Original Git is read-only. Each index receipt is atomic; a crash may leave an
exact prefix, safely replayable with identical reviews. Divergence needs rebuild.
"""
from dataclasses import dataclass,asdict
from datetime import datetime
import hashlib
import json
import re
from .original_bridge import read_local,_read_blob,_turn,_json,VerifiedTurn,TURN,NEXT,ENGINE_REVISION
from .memory_index import MemoryIndex,Anchor,GENESIS,digest
from .memory_projection import Fact,Evidence,Snapshot,need,ident,text,ProjectionError
from .episode_memory import Event,Delivery,id_tuple

PREFIX="orig-"
META="orig-receipt-provenance"
NEWS=re.compile(r"evt_[0-9a-f]{20}")
CHANNELS={"message","document","witness","told_in_scene"}

@dataclass(frozen=True)
class Annotation:
    mode:str                 # truth | knowledge | perception | news
    path:tuple              # exact JSON member/index path in the accepted TURN
    quote:str               # exact source string, or unambiguous GM excerpt
    reason:str              # trusted review rationale; never model-facing
    key:str=""              # required for fact/knowledge, optional for deliveries
    actor:str=""
    kind:str=""             # reviewed knowledge kind; perception=observation, news=report
    channel:str=""
    subjects:tuple=()
    topics:tuple=()
    supersedes:tuple=()

@dataclass(frozen=True)
class TurnReview:
    turn_id:str
    blob:str
    reviewer:str
    annotations:tuple=()

@dataclass(frozen=True)
class ImportResult:
    anchor:Anchor
    appended:int
    replayed:int
    reviewed_turns:int
    projected_records:int
    base_only_history:bool=True
    full_fold:bool=False
    game_written:bool=False

def _minute(at):
    need(isinstance(at,str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}",at),
         "original_import_time")
    try:
        dt=datetime.fromisoformat(at)
    except ValueError:
        raise ProjectionError("original_import_time") from None
    return (dt.toordinal()-1)*1440+dt.hour*60+dt.minute

def _key(k):
    return ident(k) and not k.startswith(PREFIX)

def _source(t,path):
    need(isinstance(path,tuple) and 1<=len(path)<=6,"original_annotation_path")
    value=t
    for p in path:
        if isinstance(value,dict) and isinstance(p,str) and p in value:
            value=value[p]
        elif isinstance(value,list) and type(p) is int and 0<=p<len(value):
            value=value[p]
        else:
            raise ProjectionError("original_annotation_path")
    return value

def record_id(blob,annotation,role):
    """Opaque deterministic IDs; no source path, actor or internal event ID in prompt."""
    return PREFIX+digest([blob,annotation.mode,annotation.path,annotation.actor,annotation.key,annotation.quote,role])[:40]

def _provenance(rec,t,review,a):
    return json.dumps({"engine":ENGINE_REVISION,"commit":rec.commit,"blob":rec.sha,
        "turn":t["id"],"path":a.path,"quote_sha256":hashlib.sha256(a.quote.encode("utf-8")).hexdigest(),
        "reviewer":review.reviewer,"reason":a.reason},ensure_ascii=False,sort_keys=True)

def _annotation(rec,t,review,a,anchor,player_id,news_seen):
    need(type(a) is Annotation and a.mode in ("truth","knowledge","perception","news")
         and isinstance(a.path,tuple) and text(a.quote) and text(a.reason)
         and len(a.reason)<=1000 and all(id_tuple(x) for x in (a.subjects,a.topics,a.supersedes))
         and (a.key=="" or _key(a.key)),"original_invalid_annotation")
    p=a.path
    raw=_source(t,p)
    need(isinstance(raw,str),"original_annotation_not_string")
    if a.mode=="perception":
        need(p==("gm",) and raw.count(a.quote)==1,"original_quote_mismatch")
    else:
        need(raw==a.quote,"original_quote_mismatch")
    provenance=_provenance(rec,t,review,a)
    rev,minute=anchor.revision,anchor.minute
    rid=lambda role:record_id(rec.sha,a,role)
    if a.mode=="truth":
        need(len(p)==3 and p[:2]==("d","truth") and isinstance(p[2],str)
             and _key(a.key) and a.actor==a.kind==a.channel==""
             and not (a.subjects or a.topics or a.supersedes),"original_truth_scope")
        # Host-only fact. Do not copy it into evidence, even for a visible NPC.
        return (Fact(rid("fact"),a.key,a.quote,minute,rev,provenance),)
    if a.mode=="knowledge":
        need(len(p)==5 and p[:2]==("d","cast") and p[2]==a.actor and p[3]=="knows+"
             and type(p[4]) is int and ident(a.actor) and a.actor!=player_id
             and _key(a.key) and a.kind in ("observation","report","inference")
             and text(a.channel) and not (a.subjects or a.topics),"original_knowledge_scope")
        return (Evidence(rid("evidence"),a.actor,a.key,a.quote,a.kind,minute,rev,
                         provenance,a.channel,a.supersedes),)
    need(a.actor==player_id and text(a.channel) and (a.key or not a.supersedes),
         "original_player_scope")
    if a.mode=="news":
        need(len(p)==4 and p[:2]==("d","news_delivered") and type(p[2]) is int and p[3]=="quote"
             and a.kind=="report","original_news_scope")
        row=_source(t,p[:-1])
        news_id=row.get("id")
        need(isinstance(news_id,str) and NEWS.fullmatch(news_id) is not None
             and row.get("channel")==a.channel and a.channel in CHANNELS
             and news_id not in news_seen,"original_news_receipt")
        news_seen.add(news_id)
    else:
        need(a.kind=="observation" and p==("gm",),"original_perception_scope")
    # Event is the occurrence of receipt/perception of this account, NOT a
    # confirmation that the event described in a report really happened.
    e=Event(rid("event"),minute,rev,"Reviewed receipt of an account",provenance)
    d=Delivery(rid("delivery"),e.id,a.actor,minute,rev,a.channel,a.quote,a.kind,a.subjects,a.topics)
    records=[e,d]
    if a.key:
        records.append(Evidence(rid("evidence"),a.actor,a.key,a.quote,a.kind,minute,rev,
                                provenance,a.channel,a.supersedes))
    return tuple(records)

def _marker(anchor,record,turn,player_id,base_commit,next_sha,review):
    return Fact(PREFIX+"receipt-"+str(anchor.revision),META,
        json.dumps({"turn":turn["id"],"commit":record.commit,"blob":record.sha,
            "anchor":asdict(anchor),"base":base_commit,"next_sha":next_sha,"player":player_id,
            "review_digest":digest(asdict(review)) if review is not None else None,
            "checkpoint_only":review is None},ensure_ascii=False,sort_keys=True),
        anchor.minute,anchor.revision,"Reviewed original import provenance")

def _news_ids(turn):
    rows=(turn.get("d") or {}).get("news_delivered",[])
    need(isinstance(rows,list) and all(isinstance(r,dict) and isinstance(r.get("id"),str)
         and NEWS.fullmatch(r["id"]) is not None for r in rows),"original_news_receipt")
    return {r["id"] for r in rows}

def _batches(root,projection,reviews,player_id):
    need(ident(player_id) and isinstance(reviews,tuple)
         and len(reviews)==len(projection.receipts),"original_reviews_required")
    next_sha,next_raw=_read_blob(root,projection.base_commit,NEXT)
    sha,raw=_read_blob(root,projection.base_commit,TURN)
    need(next_sha==projection.next_sha,"original_import_base_changed")
    rec=VerifiedTurn(projection.base_commit,sha,raw)
    t=_turn(rec);packet=_json(next_raw)
    minute=_minute(packet["lag"]["at"])
    anchor=Anchor(1,minute,sha)
    batches=[(anchor,GENESIS,(_marker(anchor,rec,t,player_id,projection.base_commit,next_sha,None),))]
    # A duplicate in the known suffix (including unreviewed deliveries and
    # the base receipt) must not be reinterpreted as a new account. No claim
    # about event IDs from the unknown history before the base.
    news_seen=_news_ids(t)
    for rec,review in zip(projection.receipts,reviews):
        t=_turn(rec)
        need(type(review) is TurnReview and (review.turn_id,review.blob)==(t["id"],rec.sha)
             and ident(review.reviewer) and isinstance(review.annotations,tuple)
             and len(review.annotations)<=32,"original_review_mismatch")
        need(t.get("kind") not in ("technical","void") and not t.get("amend"),
             "original_import_unsupported_turn")
        if t.get("kind")=="ooc":
            need(not review.annotations,"original_ooc_not_memory")
        else:
            next_minute=_minute(t["at"])
            need(next_minute>=minute,"original_import_time")
            minute=next_minute
        previous=anchor;anchor=Anchor(previous.revision+1,minute,rec.sha)
        records=[]
        for a in review.annotations:
            records.extend(_annotation(rec,t,review,a,anchor,player_id,news_seen))
        news_seen.update(_news_ids(t))
        records.append(_marker(anchor,rec,t,player_id,projection.base_commit,next_sha,review))
        batches.append((anchor,previous.blob,tuple(records)))
    need(anchor.blob==projection.turn_sha and _minute(projection.packet["lag"]["at"])==anchor.minute,
         "original_import_projection_mismatch")
    # Validate entire reviewed suffix before first index mutation. On a
    # crash between append transactions the exact prefix is still resumable.
    MemoryIndex._validate([r for _,_,batch in batches for r in batch])
    return batches

def import_local(path,*,campaign,root,base_commit,head_commit,player_id,reviews,project):
    """Dedicated private index namespace. Caller selects a trusted local history.

    Repeated identical input is idempotent. A changed review or base is a
    conflict, not an update to old history. Rebuild a NEW index for amendments
    or a fresh synchronized base; do not delete the previous index.
    """
    need(ident(campaign) and len(campaign)<=80,"original_import_campaign")
    projection=read_local(root,base_commit,head_commit,project=project)
    batches=_batches(root,projection,reviews,player_id)
    with MemoryIndex(path,"original-"+campaign) as index:
        need(index.head().revision<=batches[-1][0].revision,"original_import_index_ahead")
        appended=replayed=0
        for anchor,pred,records in batches:
            status=index.append(anchor,pred,records)
            appended+=status=="indexed";replayed+=status=="already_indexed"
        need(index.head()==batches[-1][0],"original_import_head_mismatch")
        return ImportResult(index.head(),appended,replayed,len(reviews),
            sum(len(rs)-1 for _,_,rs in batches))
