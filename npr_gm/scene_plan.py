"""R6-C7: bind host-selected consequences to an actor's scene, not world mutation.

Consequences are explicit trusted host links, not inferred causal relationships.
A delivery proves an account was available to its recipient, not that the
reported event is true. Current receipt delivery is not current event time.
No hidden thread IDs, resolution IDs or internal event descriptions enter the
model contract. All outputs remain drafts; original TURN authority is external.
"""
from dataclasses import dataclass,replace
from .memory_projection import Snapshot,need,ident
from .memory_index import MemoryIndex,Anchor
from .episode_memory import id_tuple
from .narrative_agenda import Consequence
from .context_assembly import Grants
from .bound_context import BoundContext
from .epistemic_context import build_epistemic,_verified_contract,validate_draft
from .runtime_context import runtime_exchange
from .semantic_presentation import fallback,record_review,reviewed_presentation

@dataclass(frozen=True)
class Obligation:
    delivery_id:str
    timing:str

@dataclass(frozen=True)
class SceneContext:
    bound:BoundContext
    obligations:tuple
    required_episodes:tuple

def _plan(index,anchor,snapshot,player_id,grants,consequences,already_shown):
    need(isinstance(index,MemoryIndex) and isinstance(anchor,Anchor) and isinstance(snapshot,Snapshot)
         and ident(player_id) and isinstance(grants,Grants) and id_tuple(already_shown)
         and isinstance(consequences,tuple) and len(consequences)<=16,"invalid_scene_plan")
    need(index.head()==anchor and (snapshot.revision,snapshot.minute)==(anchor.revision,anchor.minute),
         "stale_scene_plan")
    need(all(type(c) is Consequence and ident(c.id) and ident(c.thread_id) and ident(c.delivery_id)
             and c.kind in ("consequence","revelation","closure") and id_tuple(c.relevance)
             for c in consequences),"invalid_scene_consequence")
    need(len({c.id for c in consequences})==len(consequences)
         and len({c.delivery_id for c in consequences})==len(consequences),"duplicate_scene_consequence")
    _,episodes=index.projection(anchor,snapshot)
    visible={d.id:d for d in episodes.visible_deliveries(player_id,snapshot) if d.id in grants.episodes}
    ids={c.delivery_id for c in consequences}
    need(ids<=set(visible) and not ids.intersection(already_shown),"scene_consequence_unavailable")
    need(not set(grants.required_episodes).intersection(already_shown),"scene_consequence_unavailable")
    required=tuple(sorted(ids|set(grants.required_episodes)))
    need(set(required)<=set(visible),"scene_consequence_unavailable")
    # Ordering of accounts is a deterministic presentation choice, not a causal DAG.
    obligations=tuple(Obligation(d.id,"fresh_delivery" if d.revision==anchor.revision else "recall")
                      for d in sorted((visible[i] for i in required),key=lambda d:(d.revision,d.delivered,d.id)))
    # Previously shown optional accounts can be recalled only through a later
    # explicit host grant in another scene; don't silently repeat them here.
    effective=replace(grants,episodes=tuple(i for i in grants.episodes if i not in already_shown),
                      required_episodes=required)
    need(index.head()==anchor,"stale_scene_plan")
    return obligations,required,effective

def _contract(obligations,required):
    return {"schema":"npr-gm-scene/1",
            "obligations":[{"delivery_id":o.delivery_id,"timing":o.timing} for o in obligations],
            "required_episodes":list(required)}

def build_scene(index,anchor,snapshot,*,player_id,grants,budget,count,scene,request,topics,
                consequences,already_shown=()):
    obligations,required,effective=_plan(index,anchor,snapshot,player_id,grants,consequences,already_shown)
    bound=build_epistemic(index,anchor,snapshot,player_id=player_id,grants=effective,
        budget=budget,count=count,scene=scene,request=request,topics=topics,
        scene_contract=_contract(obligations,required))
    return SceneContext(bound,obligations,required)

def _args(index,context,*,current_anchor,player_id,grants,count,max_tokens,topics,consequences,already_shown=()):
    need(type(context) is SceneContext,"scene_context_required")
    obligations,required,effective=_plan(index,current_anchor,context.bound.snapshot,player_id,
                                        grants,consequences,already_shown)
    need((obligations,required)==(context.obligations,context.required_episodes),"scene_plan_changed")
    args=dict(current_anchor=current_anchor,player_id=player_id,grants=effective,count=count,
              max_tokens=max_tokens,topics=topics,scene_contract=_contract(obligations,required))
    _verified_contract(index,context.bound,**args)
    return args

def validate_scene(index,context,raw,**args):
    return validate_draft(index,context.bound,raw,**_args(index,context,**args))

def propose_scene(index,context,*,model,endpoint="http://127.0.0.1:8080/v1/chat/completions",
                  timeout=180,structured=False,**args):
    checked=_args(index,context,**args)
    transport={k:v for k,v in checked.items() if k not in ("topics","scene_contract")}
    result=runtime_exchange(index,context.bound,model=model,endpoint=endpoint,timeout=timeout,structured=structured,**transport)
    # Rebuild from current host inputs after inference. Raw candidate is ephemeral
    # and still requires independent semantic review, never committed here.
    draft=validate_scene(index,context,result.draft,**args)
    return result.draft,draft

def fallback_scene(index,context,*,public_labels,episode_ids=(),**args):
    return fallback(index,context.bound,public_labels=public_labels,episode_ids=episode_ids,
                    **_args(index,context,**args))

def review_scene(index,context,raw,*,reviewer,generator,findings,**args):
    return record_review(index,context.bound,raw,reviewer=reviewer,generator=generator,findings=findings,
                         **_args(index,context,**args))

def present_scene(index,context,raw,*,review,authorized_reviewer,generator,**args):
    return reviewed_presentation(index,context.bound,raw,review=review,
        authorized_reviewer=authorized_reviewer,generator=generator,**_args(index,context,**args))
