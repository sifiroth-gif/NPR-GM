"""R6-M1: immutable, host-only projection of trusted facts and actor evidence.

Synthetic laboratory contract. Not an NPR fold, not a model-facing raw state API.
Integer time is an abstract host-provided minute, revision is a committed ordinal.
"""
from dataclasses import dataclass
import json
import re

class ProjectionError(ValueError):
    pass

ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}")
KINDS={"observation","report","inference"}
def need(ok,reason):
    if not ok:raise ProjectionError(reason)

def ident(x):
    return isinstance(x,str) and ID.fullmatch(x) is not None

def number(x):
    return type(x) is int and x>=0

def text(x):
    return isinstance(x,str) and bool(x.strip()) and len(x.encode("utf-8"))<=8000

@dataclass(frozen=True)
class Snapshot:
    revision:int
    minute:int
    def __post_init__(self):
        need(number(self.revision) and number(self.minute),"invalid_snapshot")

@dataclass(frozen=True)
class Fact:
    id:str
    key:str
    value:str
    effective:int
    revision:int
    source:str

@dataclass(frozen=True)
class Evidence:
    id:str
    actor:str
    key:str
    value:str
    kind:str
    delivered:int
    revision:int
    source:str
    channel:str
    supersedes:tuple=()

class Memory:
    """All records are supplied by a trusted host; no authority inferred from prose."""
    def __init__(self,facts,evidence):
        self._facts=tuple(facts);self._evidence=tuple(evidence)
        ids=set()
        for f in self._facts:
            need(isinstance(f,Fact) and ident(f.id) and ident(f.key) and text(f.value) and text(f.source)
                 and number(f.effective) and number(f.revision),"invalid_fact")
            need(f.id not in ids,"duplicate_record");ids.add(f.id)
        by={}
        for e in self._evidence:
            need(isinstance(e,Evidence) and ident(e.id) and ident(e.actor) and ident(e.key) and text(e.value)
                 and e.kind in KINDS and number(e.delivered) and number(e.revision) and text(e.source) and text(e.channel)
                 and isinstance(e.supersedes,tuple) and all(ident(x) for x in e.supersedes)
                 and len(set(e.supersedes))==len(e.supersedes),"invalid_evidence")
            need(e.id not in ids,"duplicate_record");ids.add(e.id);by[e.id]=e
        for e in self._evidence:
            for eid in e.supersedes:
                p=by.get(eid)
                need(p is not None and (p.actor,p.key)==(e.actor,e.key)
                     and p.delivered<=e.delivered and p.revision<e.revision,"invalid_evidence_replacement")

    def world_fact(self,key,snapshot):
        """Host-only canon query; never pass this result to NPC/player by default."""
        found=[f for f in self._facts if f.key==key and f.effective<=snapshot.minute and f.revision<=snapshot.revision]
        if not found:return {"status":"unknown"}
        rank=max((f.effective,f.revision) for f in found)
        latest=[f for f in found if (f.effective,f.revision)==rank]
        if len({f.value for f in latest})!=1:return {"status":"conflict","ids":tuple(sorted(f.id for f in latest))}
        return {"status":"confirmed","value":latest[0].value,"ids":tuple(sorted(f.id for f in latest))}

    def active_evidence(self,actor,snapshot):
        need(ident(actor),"invalid_actor")
        visible=[e for e in self._evidence if e.actor==actor and e.delivered<=snapshot.minute and e.revision<=snapshot.revision]
        replaced={eid for e in visible for eid in e.supersedes}
        return tuple(sorted((e for e in visible if e.id not in replaced),key=lambda e:(e.delivered,e.revision,e.id)))

    def belief(self,actor,key,snapshot):
        """A consistent record of reports is still a belief, never confirmed world truth."""
        found=[e for e in self.active_evidence(actor,snapshot) if e.key==key]
        if not found:return {"status":"unknown"}
        ids=tuple(e.id for e in found)
        if len({e.value for e in found})!=1:return {"status":"conflict","ids":ids}
        return {"status":"belief","value":found[0].value,"ids":ids,
                "kinds":tuple(sorted({e.kind for e in found}))}

    def context(self,actor,snapshot,*,allowed,required=(),topics=(),max_records=8,max_bytes=6000):
        """Only explicit actor grant IDs, as-of active evidence. Mandatory fail closed.
        No world facts, other actors, hidden counts or original source paths.
        Ranking: requested topics only, newest delivery first; not a tokenizer limit.
        """
        need(type(max_records) is int and 1<=max_records<=32 and type(max_bytes) is int
             and 2<=max_bytes<=32000,"invalid_context_budget")
        allowed=tuple(allowed);required=tuple(required);topics=tuple(topics)
        need(all(ident(x) for x in allowed+required+topics) and len(set(allowed))==len(allowed)
             and len(set(required))==len(required),"invalid_context_grant")
        active={e.id:e for e in self.active_evidence(actor,snapshot) if e.id in allowed}
        need(set(required)<=set(active),"mandatory_evidence_unavailable")
        def row(e):
            return {"id":e.id,"key":e.key,"value":e.value,"kind":e.kind,"channel":e.channel,"delivered":e.delivered}
        def size(rows):
            return len(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode("utf-8"))
        out=[row(active[k]) for k in sorted(required)]
        need(len(out)<=max_records and size(out)<=max_bytes,"mandatory_evidence_budget")
        others=sorted((e for e in active.values() if e.id not in required and e.key in topics),
                      key=lambda e:(-e.delivered,-e.revision,e.id))
        for e in others:
            if len(out)==max_records:break
            candidate=out+[row(e)]
            if size(candidate)<=max_bytes:out=candidate
        return out
