"""Frozen public paired semantic diagnostic: flat legacy vs bound scene.
Both arms receive the same authorized facts, temporal framing and outcome.
Not a full production pipeline comparison; no hidden game data or training.
"""
import argparse
import hashlib
import json
import random
import statistics
import tempfile
import time
from pathlib import Path
from .memory_index import MemoryIndex,Anchor,GENESIS,digest
from .memory_projection import Snapshot,Fact,Evidence,need,ProjectionError
from .episode_memory import Event,Delivery
from .context_assembly import Grants,Budget,qwen_counter
from .scene_plan import build_scene,propose_scene,fallback_scene
from .corpus import private_output
from .evaluate import generate,check,messages
from .tokenizer_preflight import MODEL,REVISION,FILES

DATA=Path(__file__).resolve().parents[1]/"data"/"semantic_pair_v1.json"
WINDOW=4096
MAX_TOKENS=384
RECOVERABLE={"epistemic_candidate_schema","epistemic_candidate_facts","epistemic_candidate_episodes",
 "scene_required_episode_missing","runtime_transport_failed","runtime_preflight_count_mismatch",
 "runtime_actual_count_mismatch","runtime_completion_budget","runtime_usage_missing",
 "runtime_invalid_candidate","runtime_incomplete_candidate"}
def load():
    raw=DATA.read_bytes()
    rows=json.loads(raw)
    need(isinstance(rows,list) and len(rows)==6 and len({c["id"] for c in rows})==6,
         "semantic_pair_dataset")
    return rows,hashlib.sha256(raw).hexdigest()

def blocked_strings():
    rows,_=load()
    return [s for c in rows for s in (c["scene"],c["request"],c["criteria"],
          *(r["value"] for r in c["evidence"]),*(r["value"] for r in c["accounts"]))]

def prepare(index,c,count):
    # Historical receipt is exactly three hours before the current snapshot.
    old=Anchor(1,c["advance"],"a"*40);anchor=Anchor(2,180+c["advance"],"b"*40)
    first=[];second=[];ids=[]
    for i,r in enumerate(c["accounts"]):
        rev,minute,batch=(old.revision,old.minute,first) if r["age"]=="old" else (2,anchor.minute,second)
        event_id=f"event-{i}";delivery_id=f"delivery-{i}"
        batch.extend((Event(event_id,minute,rev,"PRIVATE_EVENT_MARKER","synthetic"),
                      Delivery(delivery_id,event_id,"player",minute,rev,r["channel"],r["value"],
                               r["kind"],(),("topic",))))
        ids.append(delivery_id)
    es=[]
    for i,r in enumerate(c["evidence"]):
        eid=f"evidence-{i}";es.append(eid)
        second.append(Evidence(eid,"player","topic",r["value"],r["kind"],anchor.minute,2,"synthetic",r["channel"]))
    second.extend((Fact("hidden-fact","topic","PRIVATE_FACT_MARKER",anchor.minute,2,"synthetic"),
                   Evidence("hidden-evidence","npc","topic","PRIVATE_NPC_MARKER","report",anchor.minute,2,"synthetic","letter")))
    index.append(old,GENESIS,first);index.append(anchor,old.blob,second)
    grants=Grants(evidence=tuple(es)+("hidden-evidence",),episodes=tuple(ids),required_episodes=tuple(ids))
    args=dict(player_id="player",grants=grants,count=count,topics=("topic",),consequences=())
    context=build_scene(index,anchor,Snapshot(2,anchor.minute),budget=Budget(WINDOW,MAX_TOKENS),
                        scene=c["scene"],request=c["request"],**args)
    body=json.loads(context.bound.packet.messages()[1]["content"])
    need(not any(x in json.dumps(body) for x in ("PRIVATE_EVENT_MARKER","PRIVATE_FACT_MARKER","PRIVATE_NPC_MARKER")),
         "semantic_pair_private")
    # Explicit same approved evidence, status, accounts and obligations, not
    # raw GM state. No hidden or rubric text in either arm.
    flat=[body["scene"],f"Текущая минута: {body['minute']}."]
    for claim in body["epistemic_contract"]["claims"]:
        flat.append("Статус сведений: "+claim["status"]+".")
    for group in body["evidence"]:
        for r in group["records"]:
            flat.append(f"ID {r['id']}, {r['kind']}, канал {r['channel']}, минута {r['delivered']}: {r['value']}")
    timing={r["delivery_id"]:r["timing"] for r in body["scene_contract"]["obligations"]}
    for r in body["episodes"]:
        flat.append(f"ID {r['id']}, {r['kind']}, канал {r['channel']}, минута {r['delivered']}, {timing[r['id']]}: {r['account']}")
    all_ids=body["epistemic_contract"]["required_facts"]+body["scene_contract"]["required_episodes"]
    flat.append("Отрази все перечисленные сведения, не выдавая сообщения за факты. ID обязательных сведений: "+", ".join(all_ids))
    # Legacy clock/action schema adds bookkeeping not present in scene schema.
    legacy={"context":"\n".join(flat),"player":c["request"],"allowed_facts":all_ids,
            "required_facts":all_ids,"allowed_actions":[c["action"]],"required_actions":[c["action"]],
            "clock_min":c["advance"],"clock_max":c["advance"],"forbidden_text":[]}
    need(count(messages(legacy))+MAX_TOKENS<=WINDOW,"semantic_pair_budget")
    checked=dict(current_anchor=anchor,max_tokens=MAX_TOKENS,**args)
    return anchor,context,checked,legacy,body

def legacy_call(case,*,model,endpoint):
    answer,raw,elapsed,usage=generate(case,endpoint,model,180,max_tokens=MAX_TOKENS,thinking=False)
    errors=check(case,answer)
    return (answer["scene"] if not errors else None),errors,elapsed

def bound_call(index,context,checked,*,model,endpoint,label):
    started=time.monotonic()
    # Validate deterministic fallback even when candidate is rejected; it
    # remains a separate safety outcome, not a literary success.
    fallback_scene(index,context,public_labels={"topic":label},**checked)
    try:
        _,draft=propose_scene(index,context,model=model,endpoint=endpoint,structured=True,**checked)
        return draft.scene_draft,[],round(time.monotonic()-started,3)
    except (ProjectionError,RuntimeError) as exc:
        if str(exc) not in RECOVERABLE:raise
        return None,[str(exc)],round(time.monotonic()-started,3)

def run(count,legacy_generate,bound_generate):
    rows,sha=load();review=[];key=[]
    rng=random.SystemRandom()
    blind_ids=list(range(1,2*len(rows)+1));rng.shuffle(blind_ids)
    for i,c in enumerate(rows):
        with tempfile.TemporaryDirectory() as tmp:
            with MemoryIndex(Path(tmp)/"private_data"/"pair.sqlite","semantic-pair") as index:
                anchor,context,checked,legacy,body=prepare(index,c,count)
                # Balanced fixed order; only reviewer ID assignment is random.
                for arm in (("flat","bound") if i%2==0 else ("bound","flat")):
                    if arm=="flat":
                        scene,errors,elapsed=legacy_generate(legacy)
                    else:
                        scene,errors,elapsed=bound_generate(index,context,checked,c["label"])
                    need(index.head()==anchor,"semantic_pair_mutation")
                    bid=f"R{blind_ids.pop():03}"
                    review.append({"review_id":bid,"case":c["id"],"group":c["group"],
                         "input":legacy["context"],"request":c["request"],"criteria":c["criteria"],
                         "applicable_soft":c["soft"],"scene":scene,
                         "review_status":"pending"})
                    key.append({"review_id":bid,"case":c["id"],"arm":arm,"review_sha256":digest(review[-1]),
                        "accepted":not errors,"errors":errors,"seconds":elapsed,
                        "prompt_tokens":count(messages(legacy)) if arm=="flat" else context.bound.packet.input_tokens})
    rng.shuffle(review);rng.shuffle(key)
    return review,key,{"diagnostic":"semantic_pair_v1","dataset_sha256":sha,
        "cases":len(rows),"attempts":len(key),"accepted":{a:sum(k["accepted"] for k in key if k["arm"]==a)
          for a in ("flat","bound")},"semantic_review":False,"training":False,"published":False}

def structural_summary(key):
    """Only allowlisted diagnostics. No text, review IDs, or review key in CI."""
    return {arm:{"attempts":sum(r["arm"]==arm for r in key),
                 "accepted":sum(r["arm"]==arm and r["accepted"] for r in key),
                 "median_seconds":statistics.median(r["seconds"] for r in key if r["arm"]==arm),
                 "cases":[{"case":r["case"],"accepted":r["accepted"],
                           "errors":r["errors"],"seconds":r["seconds"],"prompt_tokens":r["prompt_tokens"]}
                          for r in sorted(key,key=lambda r:r["case"]) if r["arm"]==arm]}
            for arm in ("flat","bound")}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True)
    p.add_argument("--endpoint",default="http://127.0.0.1:8080/v1/chat/completions")
    p.add_argument("--review",type=Path)
    p.add_argument("--key",type=Path)
    p.add_argument("--aggregate-only",action="store_true",help="Discard scenes and key; print structural results only")
    a=p.parse_args()
    if a.aggregate_only:
        need(a.review is None and a.key is None,"semantic_pair_output_conflict")
    else:
        need(a.review is not None and a.key is not None,"semantic_pair_output_required")
        review_path=private_output(a.review);key_path=private_output(a.key)
        need(review_path!=key_path and not review_path.exists() and not key_path.exists(),"semantic_pair_output_exists")
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    directory=Path(snapshot_download(MODEL,revision=REVISION,allow_patterns=FILES,token=False))
    tok=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    def experiment():
        return run(qwen_counter(tok),
             lambda c:legacy_call(c,model=a.model,endpoint=a.endpoint),
             lambda i,c,k,l:bound_call(i,c,k,model=a.model,endpoint=a.endpoint,label=l))
    if a.aggregate_only:
        review,key,receipt=experiment()
        receipt["structural"]=structural_summary(key)
        receipt["raw_output_saved"]=False
        receipt["review_available"]=False
        del review,key
    else:
        with review_path.open("x",encoding="utf-8") as out,key_path.open("x",encoding="utf-8") as mapping:
            review,key,receipt=experiment()
            for row in review:out.write(json.dumps(row,ensure_ascii=False)+"\n")
            for row in key:mapping.write(json.dumps(row,ensure_ascii=False)+"\n")
    print(json.dumps(receipt,sort_keys=True),flush=True)

if __name__=="__main__":main()
