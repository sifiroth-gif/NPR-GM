"""Pinned tokenizer diagnostic over generated public fixtures, never training data."""
import hashlib
import importlib.metadata
import json
from pathlib import Path
from .memory_projection import Memory,Snapshot,Evidence,Fact
from .episode_memory import EpisodeMemory,Event,Delivery
from .context_assembly import Grants,Budget,player_context,qwen_counter,render,_episode_row
from .tokenizer_preflight import MODEL,REVISION,FILES

SIZES=(64,256,1024)
WINDOW=4096
RESERVE=1024
SCENE="В архивном зале открыт ящик со старыми квитанциями."
REQUEST="Что известно о прежнем обещании переплётчика?"

def fixture(size):
    events=[];deliveries=[]
    for i in range(size):
        event=Event("event"+str(i),i,i+1,"Internal event "+str(i),"synthetic")
        events.append(event)
        # One old relevant episode and three recent relevant episodes; all others distractors.
        relevant=i==0 or i>=size-3
        deliveries.append(Delivery("d"+str(i),event.id,"player",i,i+1,"conversation",
            ("Переплётчик подтвердил обещание вернуть книгу. Запись "+str(i)) if relevant else
            ("Служитель отметил перестановку мебели в помещении, номер "+str(i)),
            "report",("binder",) if relevant else ("clerk",),("promise",) if relevant else ("furniture",)))
    events.append(Event("hidden",0,1,"HIDDEN_EVENT","synthetic"))
    deliveries.append(Delivery("hidden-delivery","hidden","npc",0,1,"private","HIDDEN_ACCOUNT","report",("binder",),("promise",)))
    m=Memory([Fact("hidden-fact","promise","HIDDEN_TRUTH",0,1,"synthetic")],[
        Evidence("p1","player","promise","срок — завтра","report",1,2,"synthetic","letter"),
        Evidence("p2","player","promise","срок — через неделю","report",2,3,"synthetic","conversation")])
    ep=EpisodeMemory(events,deliveries)
    snapshot=Snapshot(size,size)
    grants=Grants(("p1","p2"),("p1",),tuple(d.id for d in deliveries),("d0",),("promise",),("binder",))
    return m,ep,snapshot,grants

def run(counter):
    results=[]
    for size in SIZES:
        m,ep,s,g=fixture(size)
        packet=player_context(m,ep,s,player_id="player",grants=g,budget=Budget(WINDOW,RESERVE),count=counter,scene=SCENE,request=REQUEST)
        body=json.loads(packet.messages()[1]["content"])
        ids={x["id"] for x in body["episodes"]}
        expected={"d0",*("d"+str(i) for i in range(size-3,size))}
        assert ids==expected
        assert body["evidence"][0]["status"]=="conflict"
        assert len(body["evidence"][0]["records"])==2
        assert "HIDDEN_" not in packet.messages()[1]["content"]
        # Baseline is only recipient-visible, authorized records, not hidden world state.
        naive={**body,"episodes":[_episode_row(d) for d in ep.visible_deliveries("player",s) if d.id in g.episodes]}
        full=counter(render("player",naive))
        assert packet.input_tokens+RESERVE<=WINDOW and full>packet.input_tokens
        results.append({"history_episodes":size,"selected_episodes":len(ids),"mandatory_retained":True,
            "conflict_retained":True,"hidden_leaks":0,"all_visible_tokens":full,
            "selected_tokens":packet.input_tokens,"reserve":RESERVE,"window":WINDOW,
            "reduction_percent":round(100*(1-packet.input_tokens/full),2)})
    return results

def main():
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    directory=Path(snapshot_download(MODEL,revision=REVISION,allow_patterns=FILES,token=False))
    tok=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file() and p.name in FILES}
    print(json.dumps({"diagnostic":"context_budget_v1","model":MODEL,"revision":REVISION,
        "packages":{k:importlib.metadata.version(k) for k in ("transformers","tokenizers","huggingface-hub","jinja2")},
        "file_sha256":hashes,"cases":run(qwen_counter(tok)),"weights_loaded":False,"training":False,"inference":False},
        ensure_ascii=False),flush=True)

if __name__=="__main__":main()
