"""R6-C5: host-owned actor knowledge and source-bound draft, not semantic review.

Only active structured Evidence determines current epistemic framing. Episodes
are historical delivered accounts, never promoted to current facts here.
The caller supplies relevant topic keys and authorized actor grants; no automatic
topic inference, truth discovery, production TURN writes or prose publication.
"""
import json
from dataclasses import dataclass,asdict,replace
from .memory_projection import Snapshot,need,ident,text,ProjectionError
from .episode_memory import id_tuple
from .memory_index import MemoryIndex,Anchor,digest
from .context_assembly import Grants,Budget,player_context,EPISTEMIC_SYSTEM,SCENE_SYSTEM
from .bound_context import BoundContext,checked_messages
from .runtime_context import runtime_exchange
from .sandbox import parse_request

SCHEMA="npr-gm-epistemic/1"
CANDIDATE_SCHEMA="npr-gm-epistemic-candidate/1"

@dataclass(frozen=True)
class Claim:
    topic:str
    status:str
    value:str|None
    evidence_ids:tuple

@dataclass(frozen=True)
class EpistemicDraft:
    claims:tuple
    facts_used:tuple
    episodes_used:tuple
    scene_draft:str
    prompt_digest:str
    semantic_review_required:bool=True

def _claims(memory,actor,snapshot,topics,grants):
    need(id_tuple(topics) and 1<=len(topics)<=16,"invalid_epistemic_topics")
    active=memory.active_evidence(actor,snapshot)
    allowed=set(grants.evidence)
    result=[]
    for topic in sorted(topics):
        rows=[e for e in active if e.key==topic]
        # Unknown is relative to the admissible active structured evidence.
        # If any active record is withheld, disclose neither a partial value
        # nor whether there was a withheld record. No stale fallback.
        if not rows or any(e.id not in allowed for e in rows):
            result.append(Claim(topic,"unknown",None,()))
            continue
        ids=tuple(sorted(e.id for e in rows))
        values={e.value for e in rows}
        if len(values)>1:
            result.append(Claim(topic,"conflict",None,ids))
            continue
        kinds={e.kind for e in rows}
        status="observed" if "observation" in kinds else "reported" if "report" in kinds else "inferred"
        result.append(Claim(topic,status,rows[0].value,ids))
    return tuple(result)

def _contract(claims):
    return {"schema":SCHEMA,"claims":[asdict(c) for c in claims],
            "required_facts":sorted({i for c in claims for i in c.evidence_ids}),
            "unknown_means":"no admissible active structured evidence; not proof of absence"}

def build_epistemic(index,anchor,snapshot,*,player_id,grants,budget,count,scene,request,topics,scene_contract=None):
    need(isinstance(index,MemoryIndex) and isinstance(anchor,Anchor) and isinstance(snapshot,Snapshot)
         and isinstance(grants,Grants) and isinstance(budget,Budget) and ident(player_id)
         and not grants.relation_targets,"invalid_epistemic_context")
    need((snapshot.revision,snapshot.minute)==(anchor.revision,anchor.minute)
         and index.head()==anchor,"current_snapshot_required")
    memory,episodes=index.projection(anchor,snapshot)
    claims=_claims(memory,player_id,snapshot,topics,grants)
    contract=_contract(claims)
    required=tuple(contract["required_facts"])
    # Scope current fact evidence to requested, fully granted topic bundles.
    # An incompatible caller mandate must fail rather than be silently dropped.
    need(set(grants.required_evidence)<=set(required),"epistemic_mandatory_unavailable")
    effective=replace(grants,evidence=required,required_evidence=required,topics=tuple(sorted(topics)))
    packet=player_context(memory,episodes,snapshot,player_id=player_id,grants=effective,
                          budget=budget,count=count,scene=scene,request=request,
                          epistemic_contract=contract,scene_contract=scene_contract)
    need(index.head()==anchor,"index_anchor_mismatch")
    # Bind the original authorization, not the derived subset.
    return BoundContext(anchor,snapshot,player_id,packet,digest(asdict(grants)),digest(packet.messages()),budget.window)

def _verified_contract(index,bound,*,current_anchor,player_id,grants,count,max_tokens,topics,scene_contract=None):
    messages=checked_messages(index,bound,current_anchor=current_anchor,player_id=player_id,
                              grants=grants,count=count,max_tokens=max_tokens)
    need(messages[0]["content"]==(SCENE_SYSTEM if scene_contract is not None else EPISTEMIC_SYSTEM),"epistemic_contract_required")
    body=json.loads(messages[1]["content"])
    keys={"schema","audience","minute","scene","request","evidence","episodes","epistemic_contract"}
    if scene_contract is not None:
        keys.add("scene_contract")
        need(body.get("scene_contract")==scene_contract,"scene_contract_changed")
    need(set(body)==keys
         and body["schema"]=="npr-gm-context/1" and body["minute"]==bound.snapshot.minute
         and text(body["scene"]) and text(body["request"]),"epistemic_context_changed")
    memory,episodes=index.projection(current_anchor,bound.snapshot)
    claims=_claims(memory,player_id,bound.snapshot,topics,grants)
    expected=_contract(claims)
    need(set(grants.required_evidence)<=set(expected["required_facts"]),"epistemic_mandatory_unavailable")
    # Check full records, not just identifiers. Do not rely on model claims or
    # a caller-supplied status. The bound prompt has the original grant digest.
    visible={e.id:e for e in memory.active_evidence(player_id,bound.snapshot)}
    from .context_assembly import _evidence_row,_episode_row
    rows=[]
    for c in claims:
        if c.evidence_ids:
            rs=[e for e in visible.values() if e.id in c.evidence_ids]
            rows.append({"key":c.topic,"status":"conflict" if c.status=="conflict" else "belief",
                         "records":[_evidence_row(e) for e in rs]})
    actual=body.get("evidence")
    need(isinstance(actual,list) and actual==rows,"epistemic_evidence_changed")
    eligible={d.id:d for d in episodes.visible_deliveries(player_id,bound.snapshot) if d.id in grants.episodes}
    selected=body.get("episodes")
    need(isinstance(selected,list) and all(isinstance(d,dict) and isinstance(d.get("id"),str)
         and d["id"] in eligible and d==_episode_row(eligible[d["id"]]) for d in selected),
         "epistemic_episode_changed")
    ids=tuple(sorted(d["id"] for d in selected))
    need(id_tuple(ids) and set(grants.required_episodes)<=set(ids),"epistemic_episode_changed")
    expected["allowed_episodes"]=list(ids)
    # Round-trip tuple/list normalization matches JSON in the measured prompt.
    need(body.get("epistemic_contract")==json.loads(json.dumps(expected,ensure_ascii=False)),
         "epistemic_contract_changed")
    need(index.head()==current_anchor,"stale_bound_context")
    return claims,tuple(expected["required_facts"]),ids

def validate_draft(index,bound,raw,*,current_anchor,player_id,grants,count,max_tokens,topics,scene_contract=None):
    claims,required,allowed_episodes=_verified_contract(index,bound,current_anchor=current_anchor,
        player_id=player_id,grants=grants,count=count,max_tokens=max_tokens,topics=topics,scene_contract=scene_contract)
    try:
        candidate=parse_request(raw)
    except ValueError:
        raise ProjectionError("epistemic_candidate_schema") from None
    need(set(candidate)=={"schema","facts_used","episodes_used","scene_draft"}
         and candidate["schema"]==CANDIDATE_SCHEMA and text(candidate["scene_draft"]),
         "epistemic_candidate_schema")
    facts,eps=candidate["facts_used"],candidate["episodes_used"]
    need(isinstance(facts,list) and id_tuple(tuple(facts)) and set(facts)==set(required),
         "epistemic_candidate_facts")
    need(isinstance(eps,list) and id_tuple(tuple(eps)) and set(eps)<=set(allowed_episodes),
         "epistemic_candidate_episodes")
    if scene_contract is not None:
        need(set(grants.required_episodes)<=set(eps),"scene_required_episode_missing")
    need(index.head()==current_anchor,"stale_bound_context")
    return EpistemicDraft(claims,required,tuple(sorted(eps)),candidate["scene_draft"],bound.prompt_digest)

def propose(index,bound,*,current_anchor,player_id,grants,count,max_tokens,topics,model,
            endpoint="http://127.0.0.1:8080/v1/chat/completions",timeout=180):
    args=dict(current_anchor=current_anchor,player_id=player_id,grants=grants,count=count,max_tokens=max_tokens)
    _verified_contract(index,bound,topics=topics,**args)
    result=runtime_exchange(index,bound,model=model,endpoint=endpoint,timeout=timeout,**args)
    return validate_draft(index,bound,result.draft,topics=topics,**args)
