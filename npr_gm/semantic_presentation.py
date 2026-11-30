"""R6-C6: distinguish evidence-attributed fallback from reviewed free prose.

Neither path resolves an action or publishes a TURN. The deterministic fallback
does not consume model text. Trusted host must verify source content, visibility,
original state and review identities; an attestation is not a semantic oracle.
"""
import json
from dataclasses import dataclass,asdict
from .memory_projection import need,ident,text
from .episode_memory import id_tuple
from .memory_index import digest
from .epistemic_context import _verified_contract,validate_draft

DIMENSIONS=("epistemic_framing","source_entailment","hidden_information",
            "player_agency","mechanical_and_causal_consistency","required_consequences")
KINDS={"observation":"Зафиксированное наблюдение",
       "report":"Полученное сообщение","inference":"Зафиксированный вывод"}
EPISODE_KINDS={"observation":"Воспоминание о наблюдении",
               "report":"Воспоминание о сообщении"}

@dataclass(frozen=True)
class Presentation:
    mode:str
    text:str
    prompt_digest:str
    committed:bool=False

@dataclass(frozen=True)
class Finding:
    dimension:str
    verdict:str  # pass, fail, uncertain
    reason:str

@dataclass(frozen=True)
class Review:
    binding:str
    reviewer:str
    generator:str
    findings:tuple

def _quote(value):
    # Literal quotation: escape nested quotes and control characters rather
    # than accidentally turning source data into new narrator assertions.
    return json.dumps(value,ensure_ascii=False)

def _binding(bound,draft):
    return digest({"anchor":asdict(bound.anchor),"snapshot":asdict(bound.snapshot),
        "actor":bound.actor,"grants_digest":bound.grants_digest,
        "prompt_digest":bound.prompt_digest,"draft":asdict(draft)})

def fallback(index,bound,*,current_anchor,player_id,grants,count,max_tokens,topics,
             public_labels,episode_ids=(),scene_contract=None):
    """Render only host-approved evidence. No model output, invented event or dialogue.

    public_labels are explicitly supplied player-safe topic labels, not raw keys
    inferred by the model. Historical episodes require an explicit choice or a
    mandatory grant. Report/inference/observation retain their source type.
    """
    claims,_,allowed=_verified_contract(index,bound,current_anchor=current_anchor,
        player_id=player_id,grants=grants,count=count,max_tokens=max_tokens,topics=topics,scene_contract=scene_contract)
    need(isinstance(public_labels,dict) and set(public_labels)=={c.topic for c in claims}
         and all(text(v) and len(v)<=120 and "\n" not in v and "\r" not in v
                 for v in public_labels.values()),"invalid_public_labels")
    need(id_tuple(episode_ids) and set(episode_ids)<=set(allowed),"fallback_episode_unavailable")
    body=json.loads(bound.packet.messages()[1]["content"])
    evidence={b["key"]:b["records"] for b in body["evidence"]}
    lines=[]
    for c in claims:
        label=public_labels[c.topic]
        if c.status=="unknown":
            lines.append(label+": доступных подтверждающих сведений недостаточно.")
            continue
        lines.append(label+(": сведения расходятся." if c.status=="conflict" else ": доступные сведения."))
        for r in evidence[c.topic]:
            lines.append(KINDS[r["kind"]]+": "+_quote(r["value"])+".")
    selected=set(episode_ids)|set(grants.required_episodes)
    fresh={o["delivery_id"] for o in scene_contract["obligations"] if o["timing"]=="fresh_delivery"} if scene_contract is not None else set()
    rows=body["episodes"]
    if scene_contract is not None:
        order={o["delivery_id"]:i for i,o in enumerate(scene_contract["obligations"])}
        rows=sorted(rows,key=lambda r:(order.get(r["id"],len(order)),r["delivered"],r["id"]))
    for r in rows:
        if r["id"] in selected:
            label=({"observation":"Полученное наблюдение","report":"Полученное сообщение"}[r["kind"]]
                   if r["id"] in fresh else EPISODE_KINDS[r["kind"]])
            lines.append(label+": "+_quote(r["account"])+".")
    need(index.head()==current_anchor,"stale_bound_context")
    return Presentation("evidence_fallback","\n".join(lines),bound.prompt_digest)

def _validate_findings(findings):
    need(isinstance(findings,tuple) and len(findings)==len(DIMENSIONS)
         and all(type(f) is Finding and f.dimension in DIMENSIONS
                 and f.verdict in ("pass","fail","uncertain") and text(f.reason)
                 and len(f.reason)<=2000 for f in findings),"invalid_semantic_findings")
    need({f.dimension for f in findings}==set(DIMENSIONS),"invalid_semantic_findings")
    return tuple(sorted(findings,key=lambda f:f.dimension))

def record_review(index,bound,raw,*,reviewer,generator,findings,**args):
    """Record explicit trusted reviewer judgments; never generate judgments here."""
    need(ident(reviewer) and ident(generator) and reviewer!=generator,"reviewer_independence_required")
    draft=validate_draft(index,bound,raw,**args)
    findings=_validate_findings(findings)
    need(index.head()==args["current_anchor"],"stale_bound_context")
    return Review(_binding(bound,draft),reviewer,generator,findings)

def reviewed_presentation(index,bound,raw,*,review,authorized_reviewer,generator,**args):
    """Return exact reviewed bytes only after every check passes.

    Authorization of the actual reviewer is an external trusted-host decision.
    No implicit approval, partial edit, automatic rewrite or commit.
    """
    need(type(review) is Review and ident(authorized_reviewer) and ident(generator)
         and review.reviewer==authorized_reviewer and review.generator==generator
         and authorized_reviewer!=generator,"reviewer_not_authorized")
    draft=validate_draft(index,bound,raw,**args)
    need(review.binding==_binding(bound,draft),"semantic_review_binding_changed")
    findings=_validate_findings(review.findings)
    need(all(f.verdict=="pass" for f in findings),"semantic_review_not_passed")
    need(index.head()==args["current_anchor"],"stale_bound_context")
    return Presentation("reviewed_prose",draft.scene_draft,bound.prompt_digest)
