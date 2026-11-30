"""R6-I1: isolated host resolution -> atomic lab receipt -> scene draft/fallback.

This is NOT the NPR production fold. A dedicated SQLite index is the sole lab
receipt authority; a transient Sandbox computes mechanics without external
writes. Host owns choices and reviewed projection records; no LLM state writes.
An accepted world receipt is separate from presentation, which may be retried.
Trusted single-writer local host, not hostile caller or multi-process engine.
"""
from dataclasses import dataclass,asdict,replace
import json
from .memory_index import MemoryIndex,Anchor,GENESIS,digest,encode_record
from .memory_projection import Snapshot,Fact,ProjectionError,need,ident,number,text
from .episode_memory import Event,Delivery,id_tuple
from .npc_planning import options as rank_options,due_intents
from .sandbox import Sandbox,Source,Outcome,encode,ContractError
from .context_assembly import Grants,Budget
from .narrative_agenda import Consequence
from .narrative_state import restore as restore_narrative,transition as narrative_transition,KEY as NARRATIVE_KEY
from .intake import route_request,require_played
from .scene_plan import build_scene,propose_scene,fallback_scene,review_scene,present_scene

LEDGER="lab-pipeline-state"
PREFIX="lab-pipeline-"

@dataclass(frozen=True)
class NPCSpec:
    actor:str
    goals:tuple
    options:tuple
    authorized:tuple
    relationship_evidence:tuple=()

@dataclass(frozen=True)
class NPCDecision:
    intent_id:str
    disposition:str
    records:tuple=()

@dataclass(frozen=True)
class Receipt:
    anchor:Anchor
    player_id:str
    resources:int
    outcome_id:str
    outcome_delivery:str
    request_hash:str
    completed_intents:tuple

@dataclass(frozen=True)
class PreparedScene:
    receipt:Receipt
    context:object
    grants:Grants
    topics:tuple
    consequences:tuple
    already_shown:tuple

@dataclass(frozen=True)
class DraftResult:
    mode:str
    fallback_text:str
    raw_candidate:str|None
    error:str|None
    prompt_digest:str
    semantic_review_required:bool
    published:bool=False

class LabPipeline:
    def __init__(self,path,*,player_id,initial_resources):
        need(ident(player_id) and number(initial_resources),"lab_invalid_initial_state")
        self.index=MemoryIndex(path,"lab-pipeline")
        self.player_id=player_id
        self.initial_resources=initial_resources
        try:
            if self.index.head().revision:self.current_receipt()
        except BaseException:
            self.index.close();raise
    def close(self):self.index.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()

    def current_receipt(self):
        anchor=self.index.head()
        if not anchor.revision:return None
        memory,_=self.index.projection(anchor,Snapshot(anchor.revision,anchor.minute))
        r=memory.world_fact(LEDGER,Snapshot(anchor.revision,anchor.minute))
        need(r["status"]=="confirmed","lab_ledger_missing")
        data=json.loads(r["value"])
        need(data["anchor"]==asdict(anchor) and data["player_id"]==self.player_id
             and number(data["resources"]) and ident(data["outcome_id"])
             and ident(data["outcome_delivery"]) and id_tuple(tuple(data["completed_intents"])),
             "lab_ledger_mismatch")
        return Receipt(anchor,self.player_id,data["resources"],data["outcome_id"],
                       data["outcome_delivery"],data["request_hash"],tuple(data["completed_intents"]))

    def narrative_state(self):
        """Host-only confirmed state; never pass directly to player context."""
        anchor=self.index.head();snap=Snapshot(anchor.revision,anchor.minute)
        memory,_=self.index.projection(anchor,snap)
        return restore_narrative(memory,snap)

    def intake(self,request):
        """Classify without touching the model or persistent world.

        OOC is pending host handling; no directive is silently applied.
        """
        return route_request(request)

    def resolve(self,expected,*,request,sources,outcomes,selected_outcome,
                outcome_kind,topics,npcs=(),intents=(),decisions=(),records=(),
                new_threads=(),thread_decisions=()):
        """Host explicitly selects the allowed outcome and all due NPC dispositions.
        Resolve only ready unblocked options. Effects are authored/reviewed records
        attached to host decisions, not inferred from goals or model prose.
        """
        require_played(request)
        need(isinstance(expected,Anchor) and expected==self.index.head(),"lab_stale_receipt")
        need(text(request) and len(request)<=4000 and id_tuple(topics) and bool(topics)
             and outcome_kind in ("observation","report"),"lab_invalid_request")
        need(isinstance(sources,tuple) and isinstance(outcomes,tuple)
             and all(type(s) is Source and ident(s.id) and text(s.text) and type(s.player_visible) is bool for s in sources)
             and all(type(o) is Outcome and ident(o.id) and text(o.public_text) and id_tuple(o.required_sources) for o in outcomes)
             and ident(selected_outcome),"lab_invalid_mechanics")
        prior=self.current_receipt()
        resources=self.initial_resources if prior is None else prior.resources
        completed=set(() if prior is None else prior.completed_intents)
        snap=Snapshot(expected.revision,expected.minute)
        memory,episodes=self.index.projection(expected,snap)
        # Reuse the sandbox's authorization, source and resource gates. It is
        # ephemeral; its receipt cannot mutate the persistent world by itself.
        engine=Sandbox(resources=resources,clock=expected.minute,sources=sources,outcomes=outcomes)
        turn=engine.begin(request,(selected_outcome,))
        chosen=next(o for o in outcomes if o.id==selected_outcome)
        for sid in chosen.required_sources:
            need(engine.request(turn,encode({"tool":"read_source","id":sid}))["status"]=="found",
                 "lab_required_source_unavailable")
        raw=encode({"schema":"npr-gm-sandbox/1","turn_id":turn.id,"revision":0,
                    "outcome_id":selected_outcome,"facts_used":list(chosen.required_sources),
                    "scene_draft":"host resolution, not model prose"})
        resolved=engine.commit(turn,raw)
        need(isinstance(npcs,tuple) and all(type(n) is NPCSpec for n in npcs)
             and len({n.actor for n in npcs})==len(npcs)
             and isinstance(intents,tuple) and isinstance(decisions,tuple),"lab_invalid_npc_plan")
        ranks={n.actor:rank_options(memory,snap,actor=n.actor,player_id=self.player_id,
                   goals=n.goals,options=n.options,authorized=n.authorized,episodes=episodes,
                   relationship_evidence=n.relationship_evidence) for n in npcs}
        agenda=due_intents(snap,resolved["clock"],intents,player_id=self.player_id)["agenda"]
        need(all(i.id not in completed or i.status!="pending" for i in intents),"lab_intent_replay")
        due={i["id"]:i for i in agenda}
        need(all(type(d) is NPCDecision and ident(d.intent_id)
                 and d.disposition in ("resolve","cancel","defer") and isinstance(d.records,tuple)
                 and (d.disposition=="resolve" or not d.records) for d in decisions)
             and len({d.intent_id for d in decisions})==len(decisions)
             and {d.intent_id for d in decisions}==set(due),"lab_due_decisions_required")
        need(isinstance(records,tuple),"lab_invalid_records")
        extra=list(records)
        for decision in decisions:
            item=due[decision.intent_id]
            if decision.disposition=="resolve":
                ready={r["id"] for r in ranks.get(item["actor"],{}).get("ready",[])}
                need(not item["dependencies_unresolved"] and item["option_id"] in ready,"lab_npc_not_ready")
                extra.extend(decision.records)
            if decision.disposition in ("resolve","cancel"):completed.add(decision.intent_id)
        # Private ledger and reserved IDs are never supplied by a model/host
        # projection batch. Index validates record types, time, IDs and links.
        need(all(not r.id.startswith(PREFIX) and not (type(r) is Fact and r.key in (LEDGER,NARRATIVE_KEY))
                 for r in extra if hasattr(r,"id")),"lab_reserved_record")
        rev=expected.revision+1;minute=resolved["clock"]
        narrative=narrative_transition(memory,snap,Snapshot(rev,minute),new_threads=new_threads,
            decisions=thread_decisions,new_facts=tuple(r for r in extra if type(r) is Fact))
        if narrative is not None:extra.append(narrative)
        delivery_id=PREFIX+"delivery-"+str(rev)
        event_id=PREFIX+"event-"+str(rev)
        request_hash=digest(request)
        extra_encoded=[encode_record(r) for r in extra]
        seed={"previous":asdict(expected),"player":self.player_id,"request_hash":request_hash,
              "outcome":asdict(chosen),"resources":resolved["resources"],"minute":minute,
              "outcome_kind":outcome_kind,"topics":topics,
              "decisions":[(d.intent_id,d.disposition) for d in decisions],
              "completed":sorted(completed),"records":extra_encoded}
        anchor=Anchor(rev,minute,digest(seed)[:40])
        receipt=Receipt(anchor,self.player_id,resolved["resources"],selected_outcome,delivery_id,request_hash,
                        tuple(sorted(completed)))
        ledger=Fact(PREFIX+"receipt-"+str(rev),LEDGER,json.dumps(asdict(receipt),ensure_ascii=False,sort_keys=True),
                    minute,rev,"synthetic lab receipt")
        batch=extra+[Event(event_id,minute,rev,"Host-resolved outcome", "synthetic lab receipt"),
              Delivery(delivery_id,event_id,self.player_id,minute,rev,"host outcome",chosen.public_text,
                       outcome_kind,(),topics),ledger]
        need(self.index.head()==expected,"lab_stale_receipt")
        self.index.append(anchor,expected.blob,batch)
        need(self.current_receipt()==receipt,"lab_ledger_mismatch")
        return receipt

    def prepare(self,receipt,*,request,scene,grants,budget,count,topics,consequences=(),already_shown=()):
        require_played(request)
        need(type(receipt) is Receipt and receipt==self.current_receipt()
             and digest(request)==receipt.request_hash,"lab_stale_scene")
        need(isinstance(grants,Grants) and id_tuple(topics) and isinstance(consequences,tuple),"lab_invalid_scene")
        # Host outcome is always a mandatory, recipient-safe delivery; other
        # consequences must be explicit, granted and visible.
        ids=tuple(dict.fromkeys(grants.episodes+(receipt.outcome_delivery,)))
        required=tuple(dict.fromkeys(grants.required_episodes+(receipt.outcome_delivery,)))
        effective=replace(grants,episodes=ids,required_episodes=required)
        context=build_scene(self.index,receipt.anchor,Snapshot(receipt.anchor.revision,receipt.anchor.minute),
            player_id=self.player_id,grants=effective,budget=budget,count=count,scene=scene,request=request,
            topics=topics,consequences=consequences,already_shown=already_shown)
        return PreparedScene(receipt,context,effective,topics,consequences,already_shown)

    def _args(self,prepared,count,max_tokens):
        need(type(prepared) is PreparedScene and prepared.receipt==self.current_receipt(),"lab_stale_scene")
        need(prepared.receipt.outcome_delivery in prepared.grants.required_episodes
             and prepared.receipt.outcome_delivery in prepared.context.required_episodes,"lab_outcome_missing")
        return dict(current_anchor=prepared.receipt.anchor,player_id=self.player_id,grants=prepared.grants,
            count=count,max_tokens=max_tokens,topics=prepared.topics,consequences=prepared.consequences,
            already_shown=prepared.already_shown)

    def generate(self,prepared,*,count,max_tokens,public_labels,model=None,
                 endpoint="http://127.0.0.1:8080/v1/chat/completions",structured=True):
        need(type(structured) is bool,"runtime_invalid_config")
        args=self._args(prepared,count,max_tokens)
        safe=fallback_scene(self.index,prepared.context,public_labels=public_labels,**args)
        if model is None:
            return DraftResult("fallback",safe.text,None,None,safe.prompt_digest,False)
        try:
            raw,draft=propose_scene(self.index,prepared.context,model=model,endpoint=endpoint,
                                     structured=structured,**args)
        except (ProjectionError,RuntimeError) as exc:
            code=str(exc)
            # Never turn invalid configuration, a stale anchor or a mismatched
            # context into a normal success. Only rejected inference may fall back.
            recoverable={"epistemic_candidate_schema","epistemic_candidate_facts","epistemic_candidate_episodes",
                "scene_required_episode_missing","runtime_transport_failed","runtime_preflight_count_mismatch",
                "runtime_actual_count_mismatch","runtime_completion_budget","runtime_usage_missing",
                "runtime_invalid_candidate","runtime_incomplete_candidate"}
            if code not in recoverable:raise
            args=self._args(prepared,count,max_tokens)
            safe=fallback_scene(self.index,prepared.context,public_labels=public_labels,**args)
            return DraftResult("fallback",safe.text,None,code,safe.prompt_digest,False)
        self._args(prepared,count,max_tokens)
        return DraftResult("candidate",safe.text,raw,None,draft.prompt_digest,True)

    def review(self,prepared,raw,*,count,max_tokens,reviewer,generator,findings):
        return review_scene(self.index,prepared.context,raw,reviewer=reviewer,generator=generator,
                            findings=findings,**self._args(prepared,count,max_tokens))

    def present(self,prepared,raw,*,count,max_tokens,review,authorized_reviewer,generator):
        return present_scene(self.index,prepared.context,raw,review=review,
            authorized_reviewer=authorized_reviewer,generator=generator,**self._args(prepared,count,max_tokens))
