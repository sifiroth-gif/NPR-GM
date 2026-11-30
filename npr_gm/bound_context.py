"""Bind private index, grants, exact prompt and reserve to one host snapshot.
Trusted in-process use, no signatures or protection from malicious caller.
"""
from dataclasses import dataclass,asdict
from .memory_index import MemoryIndex,Anchor,digest
from .memory_projection import Snapshot,need,ident
from .context_assembly import Grants,Budget,Packet,player_context,publication_messages

@dataclass(frozen=True)
class BoundContext:
    anchor:Anchor
    snapshot:Snapshot
    actor:str
    packet:Packet
    grants_digest:str
    prompt_digest:str
    window:int

def build(index,anchor,snapshot,*,player_id,grants,budget,count,scene,request):
    need(isinstance(index,MemoryIndex) and isinstance(anchor,Anchor) and isinstance(snapshot,Snapshot)
         and isinstance(grants,Grants) and isinstance(budget,Budget) and ident(player_id),"invalid_bound_context")
    need((snapshot.revision,snapshot.minute)==(anchor.revision,anchor.minute),"current_snapshot_required")
    memory,episodes=index.projection(anchor,snapshot)
    packet=player_context(memory,episodes,snapshot,player_id=player_id,grants=grants,budget=budget,
                          count=count,scene=scene,request=request)
    need(index.head()==anchor,"index_anchor_mismatch")
    return BoundContext(anchor,snapshot,player_id,packet,digest(asdict(grants)),digest(packet.messages()),budget.window)

def checked_messages(index,bound,*,current_anchor,player_id,grants,count,max_tokens):
    need(isinstance(index,MemoryIndex) and type(bound) is BoundContext and isinstance(current_anchor,Anchor)
         and isinstance(grants,Grants) and callable(count),"invalid_bound_context")
    need(bound.anchor==current_anchor==index.head() and (bound.snapshot.revision,bound.snapshot.minute)==
         (current_anchor.revision,current_anchor.minute),"stale_bound_context")
    need(bound.actor==player_id and bound.grants_digest==digest(asdict(grants)),"context_grants_changed")
    need(type(bound.packet) is Packet,"invalid_bound_context")
    need(digest(bound.packet.messages())==bound.prompt_digest,"context_prompt_changed")
    messages=publication_messages(bound.packet)
    tokens=count(messages)
    need(type(tokens) is int and tokens==bound.packet.input_tokens,"runtime_prompt_count_mismatch")
    need(type(max_tokens) is int and 1<=max_tokens<=bound.packet.reserved_tokens and tokens+max_tokens<=bound.window,
         "context_generation_budget")
    return messages

def exchange(index,bound,send,*,current_anchor,player_id,grants,count,max_tokens):
    """No mutation. send must use these exact messages and max_tokens, no hidden additions.
    Freshness is checked before and after the call; original TURN CAS still required.
    Never publish the result automatically. No model-facing access to database.
    """
    need(callable(send),"invalid_exchange")
    messages=checked_messages(index,bound,current_anchor=current_anchor,player_id=player_id,
                              grants=grants,count=count,max_tokens=max_tokens)
    result=send(messages,max_tokens)
    need(index.head()==current_anchor,"stale_bound_context")
    return result
