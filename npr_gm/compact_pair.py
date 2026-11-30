"""Frozen inputs for the next public paired diagnostic, not training data."""
import hashlib
import json
from pathlib import Path
from .memory_projection import need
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
