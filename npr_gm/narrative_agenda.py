"""R6-D1: causal narrative agenda, not an author of events or a clock engine."""
from dataclasses import dataclass
from .memory_projection import Snapshot,need,ident,number,text
from .episode_memory import EpisodeMemory,id_tuple

@dataclass(frozen=True)
class Ending:
    id:str
    kind:str # resolved, failed, nothing
    description:str

@dataclass(frozen=True)
class Thread:
    id:str
    question:str
    opened:int
    revision:int
    deadline:int
    endings:tuple
    status:str="open"
    resolution_id:str|None=None

@dataclass(frozen=True)
class Consequence:
    id:str
    thread_id:str
    delivery_id:str
    kind:str # consequence, revelation, closure
    relevance:tuple=()

def agenda(snapshot,horizon,threads):
    """Internal deadlines only. No selection, event execution or time advance."""
    need(isinstance(snapshot,Snapshot) and number(horizon) and horizon>=snapshot.minute,"invalid_thread_horizon")
    threads=tuple(threads)
    need(all(isinstance(t,Thread) and ident(t.id) and text(t.question) and number(t.opened)
             and number(t.revision) and number(t.deadline) and t.deadline>=t.opened
             and t.status in {"open","closed"} and isinstance(t.endings,tuple) and bool(t.endings)
             for t in threads),"invalid_thread")
    need(len({t.id for t in threads})==len(threads),"duplicate_thread")
    due=[]
    for t in threads:
        need(all(isinstance(e,Ending) and ident(e.id) and e.kind in {"resolved","failed","nothing"}
                 and text(e.description) for e in t.endings)
             and len({e.id for e in t.endings})==len(t.endings)
             and {"failed","nothing"}<={e.kind for e in t.endings},"invalid_endings")
        need((t.status=="open" and t.resolution_id is None) or
             (t.status=="closed" and t.resolution_id in {e.id for e in t.endings}),"invalid_resolution")
        if t.revision>snapshot.revision or t.opened>snapshot.minute:continue
        if t.status=="open" and t.deadline<=horizon:
            due.append({"id":t.id,"deadline":t.deadline,"overdue":t.deadline<snapshot.minute,
                        "ending_ids":tuple(e.id for e in t.endings),"status":"requires_host_resolution"})
    return {"agenda":sorted(due,key=lambda x:(x["deadline"],x["id"])),"clock":snapshot.minute,"committed":False}

def echoes(memory,snapshot,*,player_id,consequences,allowed_deliveries,topics=(),already_shown=(),limit=3):
    """Recall material consequences, not thematic name-drops.
    Host supplies confirmed consequence links and previous presentation receipts.
    Output only recipient-safe delivery accounts, no private thread/ending IDs.
    """
    need(isinstance(memory,EpisodeMemory) and isinstance(snapshot,Snapshot) and ident(player_id)
         and all(id_tuple(x) for x in (allowed_deliveries,topics,already_shown))
         and type(limit) is int and 1<=limit<=8,"invalid_echo_query")
    consequences=tuple(consequences)
    need(all(isinstance(c,Consequence) and ident(c.id) and ident(c.thread_id) and ident(c.delivery_id)
             and c.kind in {"consequence","revelation","closure"} and id_tuple(c.relevance)
             for c in consequences),"invalid_consequence")
    need(len({c.id for c in consequences})==len(consequences),"duplicate_consequence")
    visible={d.id:d for d in memory.visible_deliveries(player_id,snapshot) if d.id in allowed_deliveries}
    seen=set(already_shown)
    choices=[]
    for c in consequences:
        d=visible.get(c.delivery_id)
        if d is None or d.id in seen:continue
        overlap=len(set(c.relevance)&set(topics))
        if not overlap:continue
        choices.append((overlap,d))
    out=[]
    for _,d in sorted(choices,key=lambda x:(-x[0],-x[1].delivered,x[1].id)):
        if d.id in seen:continue
        out.append({"id":d.id,"account":d.account,"kind":d.kind,"channel":d.channel})
        seen.add(d.id)
        if len(out)==limit:break
    return out
