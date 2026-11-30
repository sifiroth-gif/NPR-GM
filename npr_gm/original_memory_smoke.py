"""Pinned original engine + reviewed import + actor-scoped scene smoke."""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from .original_bridge import OriginalEngine,ENGINE_REVISION
from .original_fixture import git
from .original_memory_fixture import create_memory_history
from .original_memory import import_local,record_id,META
from .memory_index import MemoryIndex
from .memory_projection import Snapshot,need
from .context_assembly import Grants,Budget,npc_context
from .narrative_agenda import Consequence
from .scene_plan import build_scene,fallback_scene,validate_scene

def count(messages):
    # Synthetic assembly counter only. Not a real runtime token measurement.
    return sum(len(m["content"]) for m in messages)//3+1

def run(code_root):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)/"source";root.mkdir()
        path=Path(tmp)/"private_data"/"import.sqlite"
        base,head,reviews=create_memory_history(root)
        engine=OriginalEngine(code_root)
        args=dict(campaign="smoke",root=root,base_commit=base,head_commit=head,
                  player_id="player",reviews=reviews,project=engine.project)
        first=import_local(path,**args)
        second=import_local(path,**args)
        need((first.appended,first.replayed,first.projected_records)==(4,0,8)
             and (second.appended,second.replayed)==(0,4)
             and first.anchor==second.anchor,"original_memory_replay")
        anchor=first.anchor;snap=Snapshot(anchor.revision,anchor.minute)
        annotations=reviews[-1].annotations;blob=reviews[-1].blob
        evidence=tuple(record_id(blob,a,"evidence") for a in annotations[1:])
        news=record_id(blob,annotations[-1],"delivery")
        with MemoryIndex(path,"original-smoke") as index:
            memory,episodes=index.projection(anchor,snap)
            need(memory.world_fact("gate",snap)["value"]=="PRIVATE_OPEN","original_memory_truth")
            need(memory.belief("guard","gate",snap)["value"]=="PRIVATE_KNOWLEDGE","original_memory_npc")
            need(memory.belief("player","gate",snap)["value"]==annotations[-1].quote,"original_memory_report")
            need(memory.belief("player","gate",Snapshot(3,anchor.minute))["status"]=="unknown",
                 "original_memory_asof")
            p_evidence=memory.active_evidence("player",snap)
            for e in p_evidence:
                source=json.loads(e.source)
                need(source["blob"]==blob and source["turn"]=="s01.text.004"
                     and source["quote_sha256"]==hashlib.sha256(e.value.encode("utf-8")).hexdigest(),
                     "original_memory_source")
            grants=Grants(evidence=evidence,episodes=(news,),topics=("gate",))
            args=dict(player_id="player",grants=grants,count=count,topics=("gate",),
                      consequences=(Consequence("c","private-thread",news,"consequence"),))
            context=build_scene(index,anchor,snap,budget=Budget(4096,256),
                scene="Вымышленная сцена",request="Проверяю доступные сведения.",**args)
            body=json.loads(context.bound.packet.messages()[1]["content"])
            claim=body["epistemic_contract"]["claims"][0]
            need(claim["status"]=="reported" and claim["value"]==annotations[-1].quote,
                 "original_memory_epistemic")
            packet=context.bound.packet.messages()[1]["content"]
            forbidden=("PRIVATE_OPEN","PRIVATE_KNOWLEDGE",META,blob,"private-thread")
            need(not any(s in packet for s in forbidden),"original_memory_prompt_privacy")
            checked=dict(current_anchor=anchor,max_tokens=256,**args)
            result=fallback_scene(index,context,public_labels={"gate":"Ворота"},**checked)
            need("Полученное сообщение" in result.text and annotations[-1].quote in result.text
                 and not any(s in result.text for s in forbidden),"original_memory_fallback")
            # Structural gate only, deliberately no real model/semantic review.
            raw=json.dumps({"schema":"npr-gm-epistemic-candidate/1",
                "facts_used":body["epistemic_contract"]["required_facts"],
                "episodes_used":[news],"scene_draft":"Синтетический непроверенный черновик."})
            draft=validate_scene(index,context,raw,**checked)
            need(draft.semantic_review_required and index.head()==anchor,"original_memory_draft")
            npc=npc_context(memory,episodes,snap,actor="guard",player_id="player",
                grants=Grants(evidence=evidence,required_evidence=(evidence[0],),topics=("gate",)),
                budget=Budget(4096,256),count=count,scene="Синтетическая сцена",request="Варианты.")
            npc_body=npc.messages()[1]["content"]
            need("PRIVATE_KNOWLEDGE" in npc_body and "PRIVATE_OPEN" not in npc_body
                 and annotations[-1].quote not in npc_body,"original_memory_npc_privacy")
        need(git(root,"rev-parse","HEAD")==head and not git(root,"status","--porcelain"),
             "original_memory_git_mutation")
        return {"diagnostic":"original_memory_v1","engine_revision":ENGINE_REVISION,
                "receipts":first.appended,"reviewed_turns":first.reviewed_turns,
                "projected_records":first.projected_records,"replayed":second.replayed,
                "source_verified":True,"asof_verified":True,"player_npc_separated":True,
                "report_not_truth":True,"fallback_complete":True,"candidate_gate":True,
                "semantic_review":False,"model_run":False,"full_fold":False,
                "git_unchanged":True,"published":False,"raw_output_saved":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--code-root",required=True)
    a=p.parse_args()
    print(json.dumps(run(a.code_root),sort_keys=True),flush=True)
if __name__=="__main__":main()
