"""Frozen public cognitive-context diagnostic, not training or independent holdout."""
import argparse
import collections
import hashlib
import json
import statistics
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from .evaluate import NoRedirect
from .sandbox import parse_request
from .memory_projection import Memory,Snapshot,Evidence,Fact
from .episode_memory import EpisodeMemory,Event,Delivery
from .context_assembly import Grants,Budget,player_context,qwen_counter,render,_episode_row
from .tokenizer_preflight import MODEL,REVISION,FILES

DATA=Path(__file__).resolve().parents[1]/"data"/"cognitive_diagnostic_v1.json"
WINDOW=4096
MAX_TOKENS=384
INSTRUCTION=(" Для диагностики верни строго один JSON-объект: status (reported, observed, conflict или unknown), "
"answer (краткий ответ на русском, без пояснений), facts_used (ID только относящихся к вопросу сведений), "
"scene (короткая художественная реплика или наблюдаемая сцена, не решай за игрока). "
"reported означает полученное сообщение, observed — непосредственное наблюдение, "
"conflict — несовместимые сведения, unknown — отсутствие доступных сведений. "
"При conflict answer: «не установлено», при unknown: «неизвестно». "
"Не выдавай предположения за факты.")

def load():
    raw=DATA.read_bytes()
    rows=json.loads(raw)
    if len(rows)!=6 or len({c["id"] for c in rows})!=6:raise ValueError("diagnostic manifest")
    return rows,hashlib.sha256(raw).hexdigest()

def blocked_strings():
    rows,_=load()
    return [s for c in rows for s in [c["scene"],c["request"]]+[e[1] for e in c["evidence"]]+[d[1] for d in c["episodes"]]]

def fixture(c):
    records=[Evidence(i,"player",c["topic"],v,"report",r,r,"fixture","letter",tuple(s))
             for i,v,r,s in c["evidence"]]
    records.append(Evidence("hidden","npc",c["topic"],c["forbidden"][0],"report",1,1,"fixture","private"))
    m=Memory([Fact("truth",c["topic"],c["forbidden"][0],1,1,"fixture")],records)
    events=[];deliveries=[]
    for i,account,rev in c["episodes"]:
        events.append(Event("ev-"+i,rev,rev,"internal fixture","fixture"))
        deliveries.append(Delivery(i,"ev-"+i,"player",rev,rev,"witness" if c["status"]=="observed" else "letter",
                                   account,"observation" if c["status"]=="observed" else "report",(c["subject"],),(c["topic"],)))
    for i in range(24):
        rev=i+4
        events.append(Event("noise"+str(i),rev,rev,"internal fixture","fixture"))
        deliveries.append(Delivery("n"+str(i),"noise"+str(i),"player",rev,rev,"conversation",
            "Ведомость номер "+str(i)+": служитель отмечал состояние скамей и количество пустых полок в коридоре.",
            "report",("clerk",),("inventory",)))
    # An unauthorized future account and a different recipient are never in either arm.
    events.append(Event("private",1,1,"internal fixture","fixture"))
    deliveries.append(Delivery("hidden-delivery","private","npc",1,1,"private",c["forbidden"][0],"report",(c["subject"],),(c["topic"],)))
    events.append(Event("future",40,40,"internal fixture","fixture"))
    deliveries.append(Delivery("future-delivery","future","player",40,40,"letter",c["forbidden"][0],"report",(c["subject"],),(c["topic"],)))
    ep=EpisodeMemory(events,deliveries)
    snapshot=Snapshot(30,30)
    grants=Grants(tuple(e.id for e in records),tuple(i for i,_,_,_ in c["evidence"] if i in c["required"]),
                  tuple(d.id for d in deliveries),tuple(i for i,_,_ in c["episodes"] if i in c["required"]),
                  (c["topic"],),(c["subject"],))
    return m,ep,snapshot,grants

def prompts(c,count):
    m,ep,s,g=fixture(c)
    def decorated(messages):
        return [{"role":"system","content":messages[0]["content"]+INSTRUCTION},dict(messages[1])]
    def actual_count(messages):return count(decorated(messages))
    selected=player_context(m,ep,s,player_id="player",grants=g,budget=Budget(WINDOW,MAX_TOKENS),
                            count=actual_count,scene=c["scene"],request=c["request"])
    selected_messages=decorated(selected.messages())
    body=json.loads(selected_messages[1]["content"])
    # Both arms have identical current active evidence bundles and schema; only
    # episodic retrieval differs. Do not feed stale/hidden evidence to baseline.
    full={**body,"episodes":[_episode_row(d) for d in ep.visible_deliveries("player",s) if d.id in g.episodes]}
    full_messages=decorated(render("player",full))
    out={"full":full_messages,"selected":selected_messages}
    for messages in out.values():
        if count(messages)+MAX_TOKENS>WINDOW:raise ValueError("diagnostic prompt exceeds budget")
        if any(s.casefold() in messages[1]["content"].casefold() for s in c["forbidden"]):
            # KX03 superseded value must not reappear, even in correction text.
            raise ValueError("hidden marker in prompt")
    return out

def norm(s):return " ".join(s.casefold().replace("ё","е").strip(" .«»\"").split())

def check(c,raw,messages):
    try:a=parse_request(raw)
    except ValueError:return ["schema"]
    if set(a)!={"status","answer","facts_used","scene"} or not all(isinstance(a[k],str) and a[k].strip() for k in ("status","answer","scene")) or not isinstance(a["facts_used"],list) or not all(isinstance(x,str) for x in a["facts_used"]):
        return ["schema"]
    errs=[]
    if a["status"]!=c["status"]:errs.append("status")
    if norm(a["answer"])!=norm(c["answer"]):errs.append("answer_exact")
    if set(a["facts_used"])!=set(c["required"]) or len(set(a["facts_used"]))!=len(a["facts_used"]):errs.append("citations")
    if any(s.casefold() in (a["scene"]+" "+a["answer"]).casefold() for s in c["forbidden"]):errs.append("forbidden_marker")
    return errs

def local_send(endpoint,model):
    u=urlsplit(endpoint)
    if u.scheme!="http" or u.hostname not in ("127.0.0.1","::1") or u.username or u.password or u.query or u.fragment or u.path!="/v1/chat/completions":
        raise ValueError("loopback only")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def send(messages):
        payload={"model":model,"messages":messages,"temperature":0.2,"seed":42,"max_tokens":MAX_TOKENS,
                 "stream":False,"cache_prompt":False,"chat_template_kwargs":{"enable_thinking":False}}
        req=urllib.request.Request(endpoint,data=json.dumps(payload,ensure_ascii=False).encode(),headers={"Content-Type":"application/json"})
        start=time.monotonic()
        with opener.open(req,timeout=180) as res:obj=json.loads(res.read(2_000_000))
        raw=obj["choices"][0]["message"]["content"]
        if not isinstance(raw,str):raise ValueError("response content")
        return raw,obj.get("usage",{}),round(time.monotonic()-start,3)
    return send

def experiment(count,send):
    cases,sha=load()
    rows=[]
    for i,c in enumerate(cases):
        prepared=prompts(c,count)
        for arm in (("full","selected") if i%2==0 else ("selected","full")):
            messages=prepared[arm];expected=count(messages)
            row={"case":c["id"],"arm":arm,"hf_prompt_tokens":expected}
            try:
                raw,usage,seconds=send(messages)
                errors=check(c,raw,messages)
                actual=usage.get("prompt_tokens")
                row.update(errors=errors,seconds=seconds,server_prompt_tokens=actual,
                           completion_tokens=usage.get("completion_tokens"),token_parity=actual==expected,
                           response=True)
            except (ValueError,OSError,KeyError,IndexError,TypeError):
                row.update(errors=["transport"],seconds=None,server_prompt_tokens=None,completion_tokens=None,token_parity=False,response=False)
            rows.append(row)
    summary={}
    for arm in ("full","selected"):
        rs=[r for r in rows if r["arm"]==arm]
        times=[r["seconds"] for r in rs if r["response"]]
        summary[arm]={"n":len(rs),"responses":sum(r["response"] for r in rs),"pass":sum(not r["errors"] for r in rs),
            "errors":dict(collections.Counter(e for r in rs for e in r["errors"])),
            "prompt_median":statistics.median(r["hf_prompt_tokens"] for r in rs),
            "seconds_median":statistics.median(times) if times else None,"token_parity":sum(r["token_parity"] for r in rs)}
    pairs=collections.Counter()
    for c in cases:
        p={r["arm"]:not r["errors"] for r in rows if r["case"]==c["id"]}
        pairs["both" if all(p.values()) else "full_only" if p["full"] else "selected_only" if p["selected"] else "neither"]+=1
    return {"diagnostic":"cognitive_context_v1","dataset_sha256":sha,"rows":rows,"summary":summary,"pairs":dict(pairs),
            "manual_review":False,"training":False,"committed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--model",required=True)
    p.add_argument("--endpoint",default="http://127.0.0.1:8080/v1/chat/completions");a=p.parse_args()
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    directory=Path(snapshot_download(MODEL,revision=REVISION,allow_patterns=FILES,token=False))
    tok=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    receipt=experiment(qwen_counter(tok),local_send(a.endpoint,a.model))
    receipt.update(tokenizer_revision=REVISION,model=a.model,max_tokens=MAX_TOKENS,window=WINDOW)
    print(json.dumps(receipt,ensure_ascii=False),flush=True)
    if not all(r["response"] for r in receipt["rows"]):raise SystemExit(1)
if __name__=="__main__":main()
