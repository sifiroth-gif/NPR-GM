"""Local code-only smoke of pinned original NPR using synthetic Git receipts."""
import argparse
import json
import tempfile
from pathlib import Path
from .original_bridge import OriginalEngine,read_local,ENGINE_REVISION
from .original_fixture import create,git
from .memory_projection import need

def run(code_root):
    with tempfile.TemporaryDirectory() as tmp:
        base,one,head,pack=create(Path(tmp))
        engine=OriginalEngine(code_root)
        result=read_local(tmp,base,head,project=engine.project)
        out=result.packet
        need(result.cursor=="s01.text.003" and out["next_id"]=="s01.text.004"
             and len(result.receipts)==2,"original_smoke_cursor")
        need(out["lag"]["at"]=="0006-01-01T10:10:00"
             and out["lag"]["dice_for"]=="s01.text.004","original_smoke_time")
        # Pinned fight.py: 6/hour, 10 minutes = +1, base cost 8 * 0.25 = 2.
        need(out["chakra"]["value"]==39 and len(out["dice"])==12,
             "original_smoke_resources")
        need("present" not in out and "must" not in out
             and not out["lag_status"]["unresolved_must"],"original_smoke_stale_fields")
        need(git(tmp,"rev-parse","HEAD")==head and not git(tmp,"status","--porcelain"),
             "original_smoke_mutation")
        return {"diagnostic":"original_overlay_v1","engine_revision":ENGINE_REVISION,
                "receipts":2,"ooc_clock_unchanged":True,"chakra":out["chakra"]["value"],
                "dice_count":len(out["dice"]),"old_must_cleared":True,
                "stale_npc_removed":True,"git_unchanged":True,
                "full_fold":False,"published":False,"raw_output_saved":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--code-root",required=True)
    a=p.parse_args()
    print(json.dumps(run(a.code_root),sort_keys=True),flush=True)
if __name__=="__main__":main()
