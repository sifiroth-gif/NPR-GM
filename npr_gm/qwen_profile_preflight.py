"""R6-Q9: tokenizer-only preflight on unchanged synthetic compact diagnostic."""
import hashlib
import json
import tempfile
from pathlib import Path
from .qwen_profiles import profile,load_tokenizer
from .context_assembly import qwen_counter
from .compact_pair import load
from .semantic_pair import prepare,WINDOW,MAX_TOKENS
from .compact_scene import compact_messages
from .memory_projection import need
from .memory_index import MemoryIndex
from .tokenizer_preflight import FILES

def measure(tokenizer):
    count=qwen_counter(tokenizer)
    cases,sha=load()
    rows=[]
    for c in cases:
        with tempfile.TemporaryDirectory() as tmp:
            with MemoryIndex(Path(tmp)/"private_data"/"preflight.sqlite","qwen-profile") as index:
                anchor,context,checked,_,_=prepare(index,c,count)
                messages,compact=compact_messages(index,context,**checked)
                bound=context.bound.packet.input_tokens
                need(max(bound,compact)+MAX_TOKENS<=WINDOW,"profile_context_budget")
                need(index.head()==anchor,"profile_context_mutation")
                rows.append({"case":c["id"],"bound":bound,"compact":compact})
    return {"dataset_sha256":sha,"cases":rows,"window":WINDOW,"completion_reserve":MAX_TOKENS}

def main():
    report={}
    for name in ("4b","9b"):
        p=profile(name);tok,directory=load_tokenizer(name)
        result=measure(tok)
        hashes={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in directory.iterdir()
                if f.is_file() and f.name in FILES}
        report[name]={"model":p.model,"revision":p.revision,"file_sha256":hashes,**result}
    need(report["4b"]["dataset_sha256"]==report["9b"]["dataset_sha256"],"profile_dataset_changed")
    print(json.dumps({"diagnostic":"qwen_profile_preflight_v1","profiles":report,
        "weights_loaded":False,"inference":False,"training":False,"runtime_parity_verified":False},
        sort_keys=True),flush=True)

if __name__=="__main__":main()
