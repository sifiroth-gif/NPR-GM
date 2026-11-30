"""One fresh synthetic transport smoke, no quality scoring, no training or raw logs."""
import argparse
import json
import tempfile
from pathlib import Path
from .memory_index import MemoryIndex,Anchor,GENESIS
from .memory_projection import Snapshot,Evidence
from .context_assembly import Grants,Budget,qwen_counter
from .bound_context import build
from .runtime_context import runtime_exchange
from .tokenizer_preflight import MODEL,REVISION,FILES

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True)
    p.add_argument("--endpoint",default="http://127.0.0.1:8080/v1/chat/completions")
    a=p.parse_args()
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    directory=Path(snapshot_download(MODEL,revision=REVISION,allow_patterns=FILES,token=False))
    tok=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    count=qwen_counter(tok)
    with tempfile.TemporaryDirectory() as tmp:
        index=MemoryIndex(Path(tmp)/"private_data"/"smoke.sqlite","transport-smoke")
        try:
            anchor=Anchor(1,7,"a"*40)
            index.append(anchor,GENESIS,[Evidence("bell","player","bell","медный колокольчик лежит на подоконнике",
                "observation",7,1,"fixture","witness")])
            grants=Grants(("bell",),("bell",))
            bound=build(index,anchor,Snapshot(1,7),player_id="player",grants=grants,
                budget=Budget(4096,128),count=count,scene="Сторожка у пустой пристани.",
                request="Осматриваю подоконник. Ответь одним коротким предложением о видимом предмете.")
            candidate=runtime_exchange(index,bound,current_anchor=anchor,player_id="player",
                grants=grants,count=count,max_tokens=128,model=a.model,endpoint=a.endpoint)
            assert index.head()==anchor
            print(json.dumps({"diagnostic":"runtime_context_smoke_v1","tokenizer_revision":REVISION,
                "model":a.model,"hf_prompt_tokens":bound.packet.input_tokens,
                "server_preflight_tokens":candidate.prompt_tokens,"server_usage_prompt_tokens":candidate.prompt_tokens,
                "completion_tokens":candidate.completion_tokens,"finish_reason":candidate.finish_reason,
                "index_unchanged":True,"raw_output_saved":False,"semantic_review":False,"training":False,
                "committed":False},ensure_ascii=False),flush=True)
        finally:
            index.close()
if __name__=="__main__":main()
