"""Frozen inputs for the next public paired diagnostic, not training data."""
import argparse
import hashlib
import random
import statistics
import tempfile
import time
import json
from pathlib import Path
from .memory_projection import need,ProjectionError,text
from .memory_index import MemoryIndex,digest
from .semantic_pair import prepare,RECOVERABLE
from .compact_scene import compact_messages,_compact_candidate
from .scene_plan import _args,validate_scene,fallback_scene
from .runtime_context import runtime_exchange
from .context_assembly import qwen_counter
from .qwen_profiles import profile,load_tokenizer
from .corpus import private_output

ARMS=("bound","compact")
DATA=Path(__file__).resolve().parents[1]/"data"/"compact_pair_v1.json"

def load():
    raw=DATA.read_bytes()
    rows=json.loads(raw)
    need(isinstance(rows,list) and len(rows)==6 and len({c["id"] for c in rows})==6,
         "compact_pair_dataset")
    return rows,hashlib.sha256(raw).hexdigest()

def blocked_strings():
    rows,_=load()
    return [s for c in rows for s in (c["scene"],c["request"],c["criteria"],
          *(r["value"] for r in c["evidence"]),*(r["value"] for r in c["accounts"]))]

def call(arm,index,context,checked,*,model,endpoint):
    started=time.monotonic();result=None
    try:
        if arm=="bound":
            args=_args(index,context,**checked)
            transport={k:v for k,v in args.items() if k not in ("topics","scene_contract")}
            result=runtime_exchange(index,context.bound,model=model,endpoint=endpoint,
                                     structured=True,**transport)
        elif arm=="compact":
            result=_compact_candidate(index,context,model=model,endpoint=endpoint,timeout=180,**checked)
        else:
            raise ProjectionError("compact_pair_arm")
        draft=validate_scene(index,context,result.draft,**checked)
        return draft.scene_draft,[],round(time.monotonic()-started,3),result.completion_tokens
    except (ProjectionError,RuntimeError) as exc:
        if str(exc) not in RECOVERABLE:raise
        return None,[str(exc)],round(time.monotonic()-started,3),(
            result.completion_tokens if result is not None else None)

def run(count,generate):
    rows,sha=load();review=[];key=[]
    rng=random.SystemRandom();blind_ids=list(range(1,2*len(rows)+1));rng.shuffle(blind_ids)
    for i,c in enumerate(rows):
        with tempfile.TemporaryDirectory() as tmp:
            with MemoryIndex(Path(tmp)/"private_data"/"pair.sqlite","compact-pair") as index:
                anchor,context,checked,legacy,_=prepare(index,c,count)
                _,compact_tokens=compact_messages(index,context,**checked)
                tokens={"bound":context.bound.packet.input_tokens,"compact":compact_tokens}
                fallback_scene(index,context,public_labels={"topic":c["label"]},**checked)
                for arm in (ARMS if i%2==0 else ARMS[::-1]):
                    scene,errors,elapsed,completion=generate(arm,index,context,checked)
                    need(isinstance(errors,list) and ((not errors and text(scene)) or
                         (bool(errors) and scene is None)),"compact_pair_result")
                    need(index.head()==anchor,"compact_pair_mutation")
                    bid=f"K{blind_ids.pop():03}"
                    row={"review_id":bid,"case":c["id"],"group":c["group"],"input":legacy["context"],
                         "request":c["request"],"criteria":c["criteria"],"applicable_soft":c["soft"],
                         "scene":scene,"review_status":"pending"}
                    review.append(row)
                    key.append({"review_id":bid,"case":c["id"],"arm":arm,"review_sha256":digest(row),
                        "accepted":not errors,"errors":errors,"seconds":elapsed,
                        "prompt_tokens":tokens[arm],"completion_tokens":completion})
    rng.shuffle(review);rng.shuffle(key)
    return review,key,{"diagnostic":"compact_pair_v1","dataset_sha256":sha,
        "cases":len(rows),"attempts":len(key),"accepted":{a:sum(k["accepted"] for k in key if k["arm"]==a)
          for a in ARMS},"semantic_review":False,"training":False,"published":False}

def structural_summary(key):
    return {arm:{"attempts":sum(r["arm"]==arm for r in key),
                 "accepted":sum(r["arm"]==arm and r["accepted"] for r in key),
                 "median_seconds":statistics.median(r["seconds"] for r in key if r["arm"]==arm),
                 "cases":[{k:r[k] for k in ("case","accepted","errors","seconds","prompt_tokens","completion_tokens")}
                          for r in sorted(key,key=lambda r:r["case"]) if r["arm"]==arm]}
            for arm in ARMS}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True)
    p.add_argument("--tokenizer-profile",choices=("4b","9b"),default="4b")
    p.add_argument("--endpoint",default="http://127.0.0.1:8080/v1/chat/completions")
    p.add_argument("--review",type=Path);p.add_argument("--key",type=Path)
    p.add_argument("--aggregate-only",action="store_true")
    a=p.parse_args()
    if a.aggregate_only:
        need(a.review is None and a.key is None,"compact_pair_output_conflict")
    else:
        need(a.review is not None and a.key is not None,"compact_pair_output_required")
        review_path=private_output(a.review);key_path=private_output(a.key)
        need(review_path!=key_path and not review_path.exists() and not key_path.exists(),"compact_pair_output_exists")
    selected=profile(a.tokenizer_profile)
    tok,_=load_tokenizer(a.tokenizer_profile)
    def experiment():
        return run(qwen_counter(tok),lambda arm,i,c,k:call(arm,i,c,k,model=a.model,endpoint=a.endpoint))
    if a.aggregate_only:
        review,key,receipt=experiment()
        receipt["structural"]=structural_summary(key)
        receipt["raw_output_saved"]=False;receipt["review_available"]=False
        del review,key
    else:
        with review_path.open("x",encoding="utf-8") as out,key_path.open("x",encoding="utf-8") as mapping:
            review,key,receipt=experiment()
            for row in review:out.write(json.dumps(row,ensure_ascii=False)+"\n")
            for row in key:mapping.write(json.dumps(row,ensure_ascii=False)+"\n")
    receipt["tokenizer_profile"]=a.tokenizer_profile
    receipt["tokenizer_model"]=selected.model
    receipt["tokenizer_revision"]=selected.revision
    receipt["runtime_model_label"]=a.model
    print(json.dumps(receipt,sort_keys=True),flush=True)

if __name__=="__main__":main()
