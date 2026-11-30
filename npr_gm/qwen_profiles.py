"""Explicit pinned tokenizer profiles; not runtime or GGUF identity attestation."""
from dataclasses import dataclass
from pathlib import Path
from .memory_projection import need
from .tokenizer_preflight import MODEL,REVISION,FILES

@dataclass(frozen=True)
class TokenizerProfile:
    model:str
    revision:str

PROFILES={
    "4b":TokenizerProfile(MODEL,REVISION),
    "9b":TokenizerProfile("Qwen/Qwen3.5-9B","c202236235762e1c871ad0ccb60c8ee5ba337b9a"),
}

def profile(name):
    need(isinstance(name,str) and name in PROFILES,"unknown_qwen_profile")
    return PROFILES[name]

def load_tokenizer(name):
    """Only allowlisted tokenizer/config files, no weights or remote code."""
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer
    p=profile(name)
    directory=Path(snapshot_download(p.model,revision=p.revision,allow_patterns=FILES,token=False))
    tok=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    return tok,directory
