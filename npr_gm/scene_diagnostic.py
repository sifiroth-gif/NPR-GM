"""Frozen public structural scene diagnostic; no semantic score or training."""
import argparse
import hashlib
import json
import tempfile
import time
from pathlib import Path
from .memory_index import MemoryIndex,Anchor,GENESIS
from .memory_projection import Snapshot,Evidence,ProjectionError,need
from .episode_memory import Event,Delivery
from .narrative_agenda import Consequence
from .context_assembly import Grants,Budget,qwen_counter
from .scene_plan import build_scene,propose_scene,validate_scene,fallback_scene
from .tokenizer_preflight import MODEL,REVISION,FILES

DATA=Path(__file__).resolve().parents[1]/"data"/"scene_diagnostic_v1.json"
WINDOW=4096
MAX_TOKENS=256

def load():
    raw=DATA.read_bytes()
    cases=json.loads(raw)
    need(len(cases)==3 and len({c["id"] for c in cases})==3,"scene_diagnostic_manifest")
    return cases,hashlib.sha256(raw).hexdigest()

def blocked_strings():
    return [s for c in load()[0] for s in [c["scene"],c["request"],c["evidence"]]+[d[4] for d in c["deliveries"]]]

def prepare(index,c,count):
    anchors=(Anchor(1,10,"a"*40),Anchor(2,20,"b"*40))
    pred=GENESIS
    for anchor in anchors:
        records=[]
        for i,rev,actor,kind,account in c["deliveries"]:
            if rev!=anchor.revision:continue
            records.extend([Event("event-"+i,anchor.minute,rev,"INTERNAL_"+i,"fixture"),
                Delivery(i,"event-"+i,actor,anchor.minute,rev,"fixture",account,kind,("clerk",),(c["topic"],))])
        if anchor.revision==2:
            records.append(Evidence("fact","player",c["topic"],c["evidence"],"observation",20,2,"fixture","witness"))
        index.append(anchor,pred,records);pred=anchor.blob
    grants=Grants(("fact",),(),tuple(d[0] for d in c["deliveries"]),(),(c["topic"],))
    consequences=tuple(Consequence("link-"+i,"PRIVATE_THREAD_"+i,i,"consequence") for i in c["required"])
    common=dict(player_id="player",grants=grants,count=count,topics=(c["topic"],),
        consequences=consequences,already_shown=tuple(c["shown"]))
    context=build_scene(index,anchors[-1],Snapshot(2,20),budget=Budget(WINDOW,MAX_TOKENS),
        scene=c["scene"],request=c["request"],**common)
    args=dict(current_anchor=anchors[-1],max_tokens=MAX_TOKENS,**common)
    body=context.bound.packet.messages()[1]["content"]
    forbidden=[d[4] for d in c["deliveries"] if d[2]!="player" or d[0] in c["shown"]]
    need(not any(s in body for s in forbidden+["PRIVATE_THREAD_","INTERNAL_"]),"scene_fixture_leak")
    deterministic=fallback_scene(index,context,public_labels={c["topic"]:"Доступные сведения"},**args)
    accounts=[d[4] for d in c["deliveries"] if d[0] in c["required"]]
    need(all(s in deterministic.text for s in accounts) and not any(s in deterministic.text for s in forbidden),
         "scene_fixture_fallback")
    return context,args

def run(count,send):
    cases,sha=load();rows=[]
    for c in cases:
        with tempfile.TemporaryDirectory() as tmp:
            with MemoryIndex(Path(tmp)/"private_data"/"mem.sqlite","scene-diag") as index:
                context,args=prepare(index,c,count)
                start=time.monotonic()
                row={"case":c["id"],"required_count":len(c["required"]),
                    "hf_prompt_tokens":context.bound.packet.input_tokens,"fallback_complete":True}
                try:
                    raw,draft=send(index,context,**args)
                    need(draft.semantic_review_required and set(c["required"])<=set(draft.episodes_used),
                         "scene_diagnostic_result")
                    row.update(accepted=True,error=None)
                except ProjectionError as exc:
                    code=str(exc)
                    row.update(accepted=False,error=code if code.startswith(("scene_","epistemic_","runtime_","context_","stale_")) and code.isidentifier() else "validation")
                except (RuntimeError,OSError,ValueError,TypeError,KeyError):
                    row.update(accepted=False,error="transport")
                row.update(seconds=round(time.monotonic()-start,3),index_unchanged=index.head()==args["current_anchor"])
                need(row["index_unchanged"],"scene_diagnostic_mutation")
                rows.append(row)
    return {"diagnostic":"scene_context_v1","dataset_sha256":sha,"rows":rows,
            "accepted":sum(r["accepted"] for r in rows),"n":len(rows),
            "semantic_review":False,"training":False,"committed":False,"raw_output_saved":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True)
    p.add_argument("--endpoint",default="http://127.0.0.1:8080/v1/chat/completions")
    a=p.parse_args()
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    directory=Path(snapshot_download(MODEL,revision=REVISION,allow_patterns=FILES,token=False))
    tok=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    receipt=run(qwen_counter(tok),lambda index,context,**kw:propose_scene(index,context,model=a.model,endpoint=a.endpoint,**kw))
    receipt.update(model=a.model,tokenizer_revision=REVISION,window=WINDOW,max_tokens=MAX_TOKENS)
    print(json.dumps(receipt,ensure_ascii=False),flush=True)
    if not receipt["accepted"]:raise SystemExit(1)
if __name__=="__main__":main()
