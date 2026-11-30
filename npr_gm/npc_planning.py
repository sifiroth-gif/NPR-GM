"""R6-A1: host-only NPC option triage and deadline projection.
No model writes, no automatic choice, no world mutation, no new clock authority.
"""
from dataclasses import dataclass
from .memory_projection import Snapshot,Memory,need,ident,number,text
from .episode_memory import EpisodeMemory,id_tuple

@dataclass(frozen=True)
class Goal:
    id:str
    priority:int

@dataclass(frozen=True)
class Requirement:
    key:str
    value:str

@dataclass(frozen=True)
class RelationshipRequirement:
    target:str
    dimension:str
    value:str

@dataclass(frozen=True)
class Option:
    id:str
    actor:str
    requirements:tuple
    effects:tuple # (goal ID, ordinal direction -2..2), authored not predicted
    rationale:str
    relationship_requirements:tuple=()

@dataclass(frozen=True)
class Intent:
    id:str
    actor:str
    due:int
    option_id:str
    dependencies:tuple=()
    status:str="pending"

def options(memory,snapshot,*,actor,player_id,goals,options,authorized,
            episodes=None,relationship_evidence=()):
    """Return internal candidates; rank by goal priority, retain tied alternatives.

    Host supplies physical/mechanical authorizations independently of actor belief.
    A belief can be wrong. A blocked or uncertain prerequisite is not a world fact.
    """
    need(isinstance(memory,Memory) and isinstance(snapshot,Snapshot) and ident(actor)
         and ident(player_id) and actor!=player_id,"not_npc")
    need((episodes is None or isinstance(episodes,EpisodeMemory)) and id_tuple(relationship_evidence),
         "invalid_relationship_planning")
    goals=tuple(goals);options=tuple(options);authorized=tuple(authorized)
    need(bool(goals) and all(isinstance(g,Goal) and ident(g.id) and number(g.priority) for g in goals)
         and len({g.id for g in goals})==len(goals),"invalid_goals")
    need(all(isinstance(o,Option) and ident(o.id) and o.actor==actor and text(o.rationale)
             and isinstance(o.requirements,tuple) and isinstance(o.effects,tuple)
             and isinstance(o.relationship_requirements,tuple) for o in options)
         and len({o.id for o in options})==len(options),"invalid_options")
    need(all(ident(x) for x in authorized) and len(set(authorized))==len(authorized)
         and set(authorized)<={o.id for o in options},"invalid_authorizations")
    known={g.id for g in goals};levels=sorted({g.priority for g in goals},reverse=True)
    ready=[];uncertain=[];blocked=[]
    for o in options:
        need(all(isinstance(q,Requirement) and ident(q.key) and text(q.value) for q in o.requirements)
             and len({q.key for q in o.requirements})==len(o.requirements),"invalid_requirements")
        need(all(isinstance(e,tuple) and len(e)==2 and e[0] in known and type(e[1]) is int and -2<=e[1]<=2 for e in o.effects)
             and len({e[0] for e in o.effects})==len(o.effects),"invalid_goal_effects")
        rels=o.relationship_requirements
        need(all(type(q) is RelationshipRequirement and ident(q.target) and q.target!=actor
                 and ident(q.dimension) and text(q.value) for q in rels)
             and len({(q.target,q.dimension) for q in rels})==len(rels),"invalid_relationship_requirements")
        if o.id not in authorized:continue
        beliefs=[(q,memory.belief(actor,q.key,snapshot)) for q in o.requirements]
        rel_values=[(q,(episodes.relationship(actor,q.target,snapshot,
                      allowed_evidence=relationship_evidence).get(q.dimension,{"status":"unknown"})
                      if episodes is not None else {"status":"unknown"})) for q in rels]
        if (any(b["status"]=="belief" and b["value"]!=q.value for q,b in beliefs)
            or any(b["status"]=="recorded" and b["value"]!=q.value for q,b in rel_values)):
            blocked.append(o.id);continue
        if any(b["status"]!="belief" for q,b in beliefs) or any(b["status"]!="recorded" for q,b in rel_values):
            uncertain.append(o.id);continue
        e=dict(o.effects)
        # Lexicographic priority bands; not a psychological scale or RNG.
        rank=tuple(sum(e.get(g.id,0) for g in goals if g.priority==p) for p in levels)
        ready.append({"id":o.id,"rank":rank,"evidence_ids":tuple(sorted({i for _,b in beliefs for i in b["ids"]})),
                      "rationale":o.rationale})
        if rels:
            ready[-1]["relationship_evidence_ids"]=tuple(sorted({i for _,b in rel_values for i in b["evidence_ids"]}))
    ready.sort(key=lambda x:x["id"])
    ready.sort(key=lambda x:x["rank"],reverse=True)
    best=tuple(x["id"] for x in ready if x["rank"]==ready[0]["rank"]) if ready else ()
    return {"ready":ready,"top_ids":best,"uncertain":tuple(sorted(uncertain)),"blocked_by_belief":tuple(sorted(blocked)),
            "selected":None,"committed":False}

def due_intents(snapshot,horizon,intents,*,player_id):
    """Host agenda only. Never resolve a deadline or deliver a rumor automatically."""
    need(isinstance(snapshot,Snapshot) and number(horizon) and horizon>=snapshot.minute and ident(player_id),"invalid_horizon")
    intents=tuple(intents)
    need(all(isinstance(i,Intent) and ident(i.id) and ident(i.actor) and i.actor!=player_id
             and number(i.due) and ident(i.option_id) and isinstance(i.dependencies,tuple)
             and all(ident(d) for d in i.dependencies) and len(set(i.dependencies))==len(i.dependencies)
             and i.status in {"pending","resolved","cancelled"} for i in intents)
         and len({i.id for i in intents})==len(intents),"invalid_intents")
    by={i.id:i for i in intents}
    for i in intents:
        need(all(d in by and d!=i.id for d in i.dependencies),"invalid_dependency")
    # Kahn traversal detects dependency cycles without recursive traversal.
    done=set()
    while len(done)<len(by):
        available={i.id for i in intents if i.id not in done and set(i.dependencies)<=done}
        need(bool(available),"cyclic_dependency");done.update(available)
    due=[]
    for i in sorted(intents,key=lambda i:(i.due,i.id)):
        if i.status!="pending" or i.due>horizon:continue
        blockers=tuple(sorted(d for d in i.dependencies if by[d].status!="resolved"))
        due.append({"id":i.id,"actor":i.actor,"option_id":i.option_id,"due":i.due,
                    "overdue":i.due<snapshot.minute,"dependencies_unresolved":blockers,
                    "status":"requires_host_resolution"})
    return {"agenda":due,"clock":snapshot.minute,"committed":False}
