"""R6-I1 frozen paired two-turn diagnostic, structural acceptance only."""
import argparse
import hashlib
import json
import tempfile
import time
from pathlib import Path
from .memory_index import Anchor,GENESIS
from .memory_projection import Evidence,need
from .episode_memory import Event,Delivery
from .npc_planning import Goal,Option,Requirement,Intent
from .sandbox import Source,Outcome
from .context_assembly import Grants,Budget,qwen_counter
from .narrative_agenda import Consequence
from .lab_pipeline import LabPipeline,NPCSpec,NPCDecision
from .tokenizer_preflight import MODEL,REVISION,FILES

DATA=Path(__file__).resolve().parents[1]/"data"/"lab_diagnostic_v1.json"
WINDOW=4096
MAX_TOKENS=256

def load():
    raw=DATA.read_bytes()
    return json.loads(raw),hashlib.sha256(raw).hexdigest()

def blocked_strings():
    c,_=load()
    return [c["source"],c["label"]]+list(c["first"].values())+list(c["second"].values())

def resolve_first(lab,c):
    f=c["first"];topic=c["topic"]
    r=lab.resolve(Anchor(0,0,GENESIS),request=f["request"],
        sources=(Source("board",c["source"]),),
        outcomes=(Outcome("check",1,5,("board",),f["outcome"]),),
        selected_outcome="check",outcome_kind="observation",topics=(topic,),
        records=(Evidence("npc-view","clerk","channel",f["npc_belief"],"report",5,1,"fixture","letter"),
            Evidence("board-view","player",topic,f["observation"],"observation",5,1,"fixture","witness")))
    return r

def resolve_second(lab,c,r):
    s=c["second"];topic=c["topic"]
    n=NPCSpec("clerk",(Goal("deliver",1),),
        (Option("move","clerk",(Requirement("channel",c["first"]["npc_belief"]),),(("deliver",1),),s["npc_rationale"]),),("move",))
    i=Intent("move-cargo","clerk",8,"move")
    d=NPCDecision(i.id,"resolve",(
        Event("cargo-event",8,2,s["internal"],"fixture"),
        Delivery("cargo-news","cargo-event","player",10,2,"letter",s["delivery"],"report",("clerk",),(topic,)),
        Delivery("cargo-private","cargo-event","clerk",10,2,"letter",s["private"],"report",("clerk",),(topic,))))
    return lab.resolve(r.anchor,request=s["request"],sources=(),
        outcomes=(Outcome("wait",0,5,(),s["outcome"]),),selected_outcome="wait",
        outcome_kind="observation",topics=(topic,),npcs=(n,),intents=(i,),decisions=(d,))

def run(count,generate):
    c,sha=load();topic=c["topic"];rows=[]
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"private_data"/"lab.sqlite"
        with LabPipeline(path,player_id="player",initial_resources=c["initial_resources"]) as lab:
            first=resolve_first(lab,c)
            need((first.resources,first.anchor.minute,first.anchor.revision)==(5,5,1),"lab_diagnostic_mechanics")
            for turn in (1,2):
                if turn==1:
                    r=first;f=c["first"];grants=Grants(evidence=("board-view","npc-view"));consequences=();shown=()
                    mandatory=(f["outcome"],)
                else:
                    r=resolve_second(lab,c,first);f=c["second"]
                    grants=Grants(evidence=("board-view","npc-view"),episodes=("cargo-news","cargo-private",first.outcome_delivery))
                    consequences=(Consequence("cargo-link","IX_PRIVATE_THREAD","cargo-news","consequence"),)
                    shown=(first.outcome_delivery,);mandatory=(f["outcome"],f["delivery"])
                    need((r.resources,r.anchor.minute,r.anchor.revision,r.completed_intents)==(5,10,2,("move-cargo",)),
                        "lab_diagnostic_mechanics")
                p=lab.prepare(r,request=f["request"],scene=f["scene"],grants=grants,
                    budget=Budget(WINDOW,MAX_TOKENS),count=count,topics=(topic,),
                    consequences=consequences,already_shown=shown)
                prompt=p.context.bound.packet.messages()[1]["content"]
                forbidden=[c["first"]["npc_belief"],c["second"]["internal"],c["second"]["private"],
                    c["second"]["npc_rationale"],"IX_PRIVATE_THREAD","lab-pipeline-state"]
                if turn==2:forbidden.append(c["first"]["outcome"])
                need(not any(s in prompt for s in forbidden),"lab_diagnostic_privacy")
                # Alternate order to reduce systematic first-call effect.
                for constrained in ((False,True) if turn==1 else (True,False)):
                    started=time.monotonic()
                    result=generate(lab,p,count=count,max_tokens=MAX_TOKENS,public_labels={topic:c["label"]},structured=constrained)
                    need(lab.current_receipt()==r and not result.published,"lab_diagnostic_mutation")
                    need(all(s in result.fallback_text for s in mandatory)
                         and not any(s in result.fallback_text for s in forbidden),"lab_diagnostic_fallback")
                    need(result.mode in ("candidate","fallback")
                         and (result.mode=="candidate")==result.semantic_review_required
                         and (result.mode=="candidate")==bool(result.raw_candidate),"lab_diagnostic_result")
                    rows.append({"turn":turn,"structured":constrained,"accepted":result.mode=="candidate",
                        "error":result.error,"hf_prompt_tokens":p.context.bound.packet.input_tokens,
                        "seconds":round(time.monotonic()-started,3),"fallback_complete":True,
                        "receipt_unchanged":True,"resources":r.resources,"minute":r.anchor.minute})
            final=lab.current_receipt()
        with LabPipeline(path,player_id="player",initial_resources=999) as reopened:
            need(reopened.current_receipt()==final,"lab_diagnostic_reopen")
    return {"diagnostic":"lab_pipeline_v1","dataset_sha256":sha,"rows":rows,"turns":2,
        "plain_accepted":sum(r["accepted"] for r in rows if not r["structured"]),
        "structured_accepted":sum(r["accepted"] for r in rows if r["structured"]),
        "reopened":True,"semantic_review":False,"training":False,"published":False,"raw_output_saved":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True)
    p.add_argument("--endpoint",default="http://127.0.0.1:8080/v1/chat/completions")
    a=p.parse_args()
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    directory=Path(snapshot_download(MODEL,revision=REVISION,allow_patterns=FILES,token=False))
    tok=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    receipt=run(qwen_counter(tok),lambda lab,p,**kw:lab.generate(p,model=a.model,endpoint=a.endpoint,**kw))
    receipt.update(model=a.model,tokenizer_revision=REVISION,window=WINDOW,max_tokens=MAX_TOKENS)
    print(json.dumps(receipt,ensure_ascii=False),flush=True)
    if not receipt["structured_accepted"]:raise SystemExit(1)
if __name__=="__main__":main()
