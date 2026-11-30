"""R6-M2: recipient-bound episodic history and directional relationship changes.

Trusted host records only. Never derives a delivery, relationship or fact from raw
scene text. Internal event identity and descriptions are not player context.
"""
from dataclasses import dataclass
import json
from .memory_projection import Snapshot,need,ident,number,text

@dataclass(frozen=True)
class Event:
    id:str
    occurred:int
    revision:int
    internal_description:str
    source:str

@dataclass(frozen=True)
class Delivery:
    id:str
    event_id:str
    recipient:str
    delivered:int
    revision:int
    channel:str
    account:str
    kind:str # observation or report; report is not necessarily true
    subjects:tuple # host-verified identities available to this recipient
    topics:tuple=()

@dataclass(frozen=True)
class RelationChange:
    id:str
    actor:str
    target:str
    dimension:str
    value:str
    reason:str
    effective:int
    revision:int
    evidence_id:str

def id_tuple(x):
    return isinstance(x,tuple) and all(ident(v) for v in x) and len(set(x))==len(x)

class EpisodeMemory:
    def __init__(self,events,deliveries,changes=()):
        events=tuple(events);deliveries=tuple(deliveries);changes=tuple(changes)
        ids=set();self._events={};self._deliveries={};self._changes=changes
        for e in events:
            need(isinstance(e,Event) and ident(e.id) and number(e.occurred) and number(e.revision)
                 and text(e.internal_description) and text(e.source),"invalid_event")
            need(e.id not in ids,"duplicate_episode_id");ids.add(e.id);self._events[e.id]=e
        for d in deliveries:
            need(isinstance(d,Delivery) and ident(d.id) and ident(d.event_id) and ident(d.recipient)
                 and number(d.delivered) and number(d.revision) and text(d.channel) and text(d.account)
                 and d.kind in {"observation","report"} and id_tuple(d.subjects) and id_tuple(d.topics),"invalid_delivery")
            need(d.id not in ids,"duplicate_episode_id");ids.add(d.id)
            e=self._events.get(d.event_id)
            need(e is not None and e.occurred<=d.delivered and e.revision<=d.revision,"delivery_without_confirmed_event")
            self._deliveries[d.id]=d
        for r in changes:
            need(isinstance(r,RelationChange) and ident(r.id) and ident(r.actor) and ident(r.target)
                 and r.actor!=r.target and ident(r.dimension) and text(r.value) and text(r.reason)
                 and number(r.effective) and number(r.revision) and ident(r.evidence_id),"invalid_relationship_change")
            need(r.id not in ids,"duplicate_episode_id");ids.add(r.id)
            d=self._deliveries.get(r.evidence_id)
            need(d is not None and d.recipient==r.actor and r.target in d.subjects
                 and d.delivered<=r.effective and d.revision<=r.revision,"relationship_without_actor_evidence")

    def _visible(self,actor,snapshot):
        need(ident(actor) and isinstance(snapshot,Snapshot),"invalid_episode_query")
        return [d for d in self._deliveries.values() if d.recipient==actor
                and d.delivered<=snapshot.minute and d.revision<=snapshot.revision]

    def visible_deliveries(self,actor,snapshot):
        """Host-only recipient projection for context assembly; still requires grants."""
        return tuple(self._visible(actor,snapshot))

    def recall(self,actor,snapshot,*,allowed,required=(),subjects=(),topics=(),max_records=8,max_bytes=6000):
        """Return only explicit grant IDs for recipient-safe accounts, not internal event IDs.

        Relevance uses requested participant/topic overlap, then recency. Never infer
        relationship change or reveal omitted counts. Mandatory batch is atomic.
        """
        need(all(id_tuple(x) for x in (allowed,required,subjects,topics)),"invalid_episode_grant")
        need(type(max_records) is int and 1<=max_records<=32 and type(max_bytes) is int
             and 2<=max_bytes<=32000,"invalid_episode_budget")
        visible={d.id:d for d in self._visible(actor,snapshot) if d.id in allowed}
        need(set(required)<=set(visible),"mandatory_episode_unavailable")
        def row(d):
            return {"id":d.id,"account":d.account,"kind":d.kind,"channel":d.channel,
                    "delivered":d.delivered,"subjects":list(d.subjects),"topics":list(d.topics)}
        def size(rows):
            return len(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode("utf-8"))
        out=[row(visible[i]) for i in sorted(required)]
        need(len(out)<=max_records and size(out)<=max_bytes,"mandatory_episode_budget")
        def relevance(d):
            return len(set(d.subjects)&set(subjects))+len(set(d.topics)&set(topics))
        opts=sorted((d for d in visible.values() if d.id not in required and relevance(d)>0),
                    key=lambda d:(-relevance(d),-d.delivered,-d.revision,d.id))
        for d in opts:
            if len(out)==max_records:break
            trial=out+[row(d)]
            if size(trial)<=max_bytes:out=trial
        return out

    def relationship(self,actor,target,snapshot,*,allowed_evidence):
        """Internal NPC planning view only; directional, qualitative and source-bound.

        A later host-authored change supersedes an older one in the same dimension.
        Same-time/revision disagreement remains conflict. No default neutrality.
        Missing grant for latest evidence yields unknown, never an older value.
        """
        need(ident(target) and actor!=target and id_tuple(allowed_evidence),"invalid_relationship_query")
        visible={d.id for d in self._visible(actor,snapshot)}
        rs=[r for r in self._changes if r.actor==actor and r.target==target and r.effective<=snapshot.minute
            and r.revision<=snapshot.revision and r.evidence_id in visible]
        out={}
        for dim in sorted({r.dimension for r in rs}):
            same=[r for r in rs if r.dimension==dim]
            rank=max((r.effective,r.revision) for r in same)
            latest=[r for r in same if (r.effective,r.revision)==rank]
            if any(r.evidence_id not in allowed_evidence for r in latest):
                continue # do not leak dimension existence or stale state
            if len({r.value for r in latest})>1:
                out[dim]={"status":"conflict","evidence_ids":tuple(sorted({r.evidence_id for r in latest}))}
            else:
                out[dim]={"status":"recorded","value":latest[0].value,
                          "evidence_ids":tuple(sorted({r.evidence_id for r in latest})),
                          "reasons":tuple(sorted({r.reason for r in latest}))}
        return out
