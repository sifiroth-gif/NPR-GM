"""Host-owned persistent narrative transitions, not a plot generator.

The host registers possible endings and their exact world-fact predicates.
A confirmed fact is a basis for a transition, not proof of semantic causality.
No model text, actor belief, or delivery can close a thread.
"""
from dataclasses import dataclass,asdict,replace
import json
from .memory_projection import Snapshot,Memory,Fact,need,ident,text
from .narrative_agenda import Thread,Ending,agenda
from .memory_index import digest

KEY="lab-pipeline-narrative"
LIMIT=16

@dataclass(frozen=True)
class EndingBasis:
    ending_id:str
    fact_key:str
    value:str

@dataclass(frozen=True)
class NarrativeSpec:
    thread:Thread
    bases:tuple

@dataclass(frozen=True)
class ThreadDecision:
    thread_id:str
    ending_id:str
    reason:str

@dataclass(frozen=True)
class Closure:
    thread_id:str
    ending_id:str
    revision:int
    minute:int
    fact_ids:tuple
    reason:str

def validate(specs,closures,snapshot):
    need(isinstance(specs,tuple) and len(specs)<=LIMIT and all(type(s) is NarrativeSpec for s in specs)
         and isinstance(closures,tuple) and all(type(c) is Closure for c in closures),"narrative_invalid_state")
    agenda(snapshot,snapshot.minute,tuple(s.thread for s in specs))
    by={s.thread.id:s for s in specs}
    for s in specs:
        t=s.thread
        need(t.revision<=snapshot.revision and t.opened<=snapshot.minute,"narrative_future_thread")
        need(isinstance(s.bases,tuple) and all(type(b) is EndingBasis and ident(b.ending_id)
             and ident(b.fact_key) and not b.fact_key.startswith("lab-pipeline-") and text(b.value) for b in s.bases)
             and len({b.ending_id for b in s.bases})==len(s.bases)
             and {b.ending_id for b in s.bases}=={e.id for e in t.endings},"narrative_invalid_bases")
    need(len({c.thread_id for c in closures})==len(closures)
         and {c.thread_id for c in closures}=={s.thread.id for s in specs if s.thread.status=="closed"},
         "narrative_invalid_closures")
    for c in closures:
        t=by[c.thread_id].thread
        need(c.ending_id==t.resolution_id and type(c.revision) is int and t.revision<=c.revision<=snapshot.revision
             and type(c.minute) is int and t.opened<=c.minute<=snapshot.minute
             and isinstance(c.fact_ids,tuple) and bool(c.fact_ids) and len(set(c.fact_ids))==len(c.fact_ids)
             and all(ident(x) for x in c.fact_ids) and text(c.reason),"narrative_invalid_closure")
    return specs,closures

def restore(memory,snapshot):
    row=memory.world_fact(KEY,snapshot)
    if row["status"]=="unknown":return (),()
    need(row["status"]=="confirmed","narrative_ledger_conflict")
    raw=json.loads(row["value"])
    need(isinstance(raw,dict) and set(raw)=={"specs","closures"},"narrative_ledger_schema")
    specs=[]
    for s in raw["specs"]:
        t=s["thread"]
        thread=Thread(**(t|{"endings":tuple(Ending(**e) for e in t["endings"])}))
        specs.append(NarrativeSpec(thread,tuple(EndingBasis(**b) for b in s["bases"])))
    closures=tuple(Closure(**(c|{"fact_ids":tuple(c["fact_ids"])})) for c in raw["closures"])
    return validate(tuple(specs),closures,snapshot)

def transition(memory,before,after,*,new_threads,decisions,new_facts):
    """Plan a ledger record inside the same atomic lab receipt.

    All existing due open lines require explicit resolution, with an authored
    ending predicate evaluated against the current candidate world facts.
    Early closure is allowed with the same evidence requirement. A deadline
    alone, or a missing fact, is never an ending. New lines open at receipt end
    and cannot be due until a later receipt.
    """
    need(isinstance(memory,Memory) and isinstance(before,Snapshot) and isinstance(after,Snapshot)
         and after.revision==before.revision+1 and after.minute>=before.minute,"narrative_invalid_transition")
    specs,closures=restore(memory,before)
    need(isinstance(new_threads,tuple) and isinstance(decisions,tuple)
         and all(type(s) is NarrativeSpec and type(s.thread) is Thread and s.thread.status=="open"
                 and s.thread.revision==after.revision and s.thread.opened==after.minute
                 and s.thread.deadline>after.minute for s in new_threads),"narrative_invalid_registration")
    need(all(type(d) is ThreadDecision and ident(d.thread_id) and ident(d.ending_id) and text(d.reason) for d in decisions)
         and len({d.thread_id for d in decisions})==len(decisions),"narrative_invalid_decisions")
    need(isinstance(new_facts,tuple) and all(type(f) is Fact and f.revision==after.revision
         and before.minute<=f.effective<=after.minute and not f.key.startswith("lab-pipeline-") for f in new_facts),
         "narrative_invalid_facts")
    validate(specs+new_threads,closures,after)
    by={s.thread.id:s for s in specs if s.thread.status=="open"}
    choices={d.thread_id:d for d in decisions}
    due={r["id"] for r in agenda(before,after.minute,tuple(s.thread for s in specs))["agenda"]}
    need(due<=set(choices)<=set(by),"narrative_due_or_closed")
    # Resolve facts at the end of the proposed receipt. A new candidate fact
    # at or after the previous clock overrides earlier versions; conflicting
    # newest values remain conflict. Existing records are never copied into prompts.
    result=[];added=[]
    for s in specs:
        t=s.thread
        d=choices.get(t.id)
        if d is None:
            result.append(s);continue
        basis=next((b for b in s.bases if b.ending_id==d.ending_id),None)
        need(basis is not None,"narrative_unknown_ending")
        candidates=[f for f in new_facts if f.key==basis.fact_key]
        if candidates:
            latest=max(f.effective for f in candidates)
            found=[f for f in candidates if f.effective==latest]
            need(len({f.value for f in found})==1 and found[0].value==basis.value,"narrative_basis_unconfirmed")
            ids=tuple(sorted(f.id for f in found))
        else:
            row=memory.world_fact(basis.fact_key,before)
            need(row["status"]=="confirmed" and row["value"]==basis.value,"narrative_basis_unconfirmed")
            ids=row["ids"]
        added.append(Closure(t.id,d.ending_id,after.revision,after.minute,ids,d.reason))
        result.append(replace(s,thread=replace(t,status="closed",resolution_id=d.ending_id)))
    final,done=validate(tuple(result)+new_threads,closures+tuple(added),after)
    if not new_threads and not decisions:return None
    data=json.dumps({"specs":[asdict(s) for s in final],"closures":[asdict(c) for c in done]},ensure_ascii=False,sort_keys=True)
    need(text(data),"narrative_ledger_budget")
    return Fact("lab-pipeline-narrative-"+str(after.revision),KEY,data,after.minute,after.revision,"host narrative transition")
