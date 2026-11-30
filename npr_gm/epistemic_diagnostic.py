"""Frozen public structural diagnostic, never training data or semantic evaluation."""
import argparse
import hashlib
import json
import tempfile
import time
from pathlib import Path
from .memory_index import MemoryIndex,Anchor,GENESIS
from .memory_projection import Snapshot,Evidence,Fact,ProjectionError,need
from .context_assembly import Grants,Budget,qwen_counter
from .epistemic_context import build_epistemic,propose
from .tokenizer_preflight import MODEL,REVISION,FILES

DATA=Path(__file__).resolve().parents[1]/"data"/"epistemic_diagnostic_v1.json"
WINDOW=4096
MAX_TOKENS=256

def load():
    raw=DATA.read_bytes()
    cases=json.loads(raw)
    need(len(cases)==5 and len({c["id"] for c in cases})==5
         and {c["expected"] for c in cases}=={"reported","observed","conflict","unknown","inferred"},
         "epistemic_diagnostic_manifest")
    return cases,hashlib.sha256(raw).hexdigest()

def blocked_strings():
    return [s for c in load()[0] for s in [c["scene"],c["request"],c["forbidden"]]+[r[3] for r in c["records"]]]

def prepare(index,c,count):
    anchor=Anchor(1,10,"a"*40)
    records=[Evidence(i,actor,c["topic"],value,kind,10,1,"fixture","witness")
             for i,actor,kind,value,granted in c["records"]]
    records.append(Fact("canon",c["topic"],c["forbidden"],10,1,"fixture"))
    index.append(anchor,GENESIS,records)
    grants=Grants(tuple(i for i,_,_,_,allowed in c["records"] if allowed))
    topics=(c["topic"],)
    bound=build_epistemic(index,anchor,Snapshot(1,10),player_id="player",grants=grants,
        budget=Budget(WINDOW,MAX_TOKENS),count=count,scene=c["scene"],request=c["request"],topics=topics)
    body=json.loads(bound.packet.messages()[1]["content"])
    claim=body["epistemic_contract"]["claims"][0]
    need(claim["status"]==c["expected"],"epistemic_fixture_status")
    forbidden=[c["forbidden"]]+[v for _,actor,_,v,granted in c["records"] if actor!="player" or not granted]
    need(not any(s in bound.packet.messages()[1]["content"] for s in forbidden),"epistemic_fixture_leak")
    return bound,dict(current_anchor=anchor,player_id="player",grants=grants,count=count,
        max_tokens=MAX_TOKENS,topics=topics)

def run(count,send):
    cases,sha=load()
    rows=[]
    for c in cases:
        with tempfile.TemporaryDirectory() as tmp:
            index=MemoryIndex(Path(tmp)/"private_data"/"mem.sqlite","epistemic-diag")
            try:
                bound,args=prepare(index,c,count)
                start=time.monotonic()
                row={"case":c["id"],"host_status":c["expected"],"hf_prompt_tokens":bound.packet.input_tokens}
                try:
                    candidate=send(index,bound,**args)
                    need(candidate.semantic_review_required and candidate.claims[0].status==c["expected"],
                         "epistemic_diagnostic_result")
                    row.update(accepted=True,error=None)
                except ProjectionError as exc:
                    # Only controlled error codes, never draft/response text.
                    code=str(exc)
                    row.update(accepted=False,error=code if code.startswith(("epistemic_","runtime_","context_","stale_")) and code.isidentifier() else "validation")
                except (RuntimeError,OSError,ValueError,TypeError,KeyError):
                    row.update(accepted=False,error="transport")
                row.update(seconds=round(time.monotonic()-start,3),index_unchanged=index.head()==args["current_anchor"])
                need(row["index_unchanged"],"epistemic_diagnostic_mutation")
                rows.append(row)
            finally:index.close()
    return {"diagnostic":"epistemic_context_v1","dataset_sha256":sha,"rows":rows,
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
    receipt=run(qwen_counter(tok),lambda index,bound,**kw:propose(index,bound,model=a.model,endpoint=a.endpoint,**kw))
    receipt.update(model=a.model,tokenizer_revision=REVISION,window=WINDOW,max_tokens=MAX_TOKENS)
    print(json.dumps(receipt,ensure_ascii=False),flush=True)
    if not receipt["accepted"]:raise SystemExit(1)
if __name__=="__main__":main()
