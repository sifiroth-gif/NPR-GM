"""Synthetic SQLite diagnostic. No actual campaign data, network or model."""
import json
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path
from .memory_index import MemoryIndex,Anchor,GENESIS
from .memory_projection import Snapshot
from .episode_memory import Event,Delivery

def run():
    rows=[]
    for size in (128,1024,8192):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"private_data"/"memory.sqlite"
            start=time.perf_counter()
            prev=GENESIS
            with MemoryIndex(p,"synthetic") as db:
                # 128 events per accepted receipt: storage stress, not real turn counts.
                for offset in range(0,size,128):
                    revision=offset//128+1
                    end=min(size,offset+128)
                    anchor=Anchor(revision,end,format(revision,"040x"))
                    records=[]
                    for i in range(offset,end):
                        tag="promise" if i==0 or i>=size-3 else "noise"
                        records.extend([Event("e"+str(i),i,revision,"synthetic event","fixture"),
                            Delivery("d"+str(i),"e"+str(i),"player",i,revision,"letter",
                                     "Синтетическое воспоминание "+str(i),"report",("npc",),(tag,))])
                    db.append(anchor,prev,records);prev=anchor.blob
            ingest=(time.perf_counter()-start)*1000
            start=time.perf_counter()
            with MemoryIndex(p,"synthetic") as db:
                reopen=(time.perf_counter()-start)*1000
                snapshot=Snapshot(anchor.revision,anchor.minute)
                allowed=tuple("d"+str(i) for i in range(size))
                times=[]
                for _ in range(20):
                    start=time.perf_counter()
                    found=db.find_deliveries(anchor,snapshot,actor="player",allowed=allowed,topics=("promise",),required=("d0",))
                    times.append((time.perf_counter()-start)*1000)
                    assert found==("d0",*("d"+str(i) for i in range(size-1,size-4,-1)))
                start=time.perf_counter()
                m,e=db.projection(anchor,snapshot)
                projection=(time.perf_counter()-start)*1000
                assert len(e.visible_deliveries("player",snapshot))==size
            rows.append({"episodes":size,"records":size*2,"receipts":anchor.revision,"bytes":p.stat().st_size,
                         "ingest_ms":round(ingest,3),"reopen_verify_ms":round(reopen,3),
                         "indexed_query_median_ms":round(statistics.median(times),3),
                         "full_projection_ms":round(projection,3),"selected":len(found)})
    return {"diagnostic":"sqlite_memory_v1","sqlite_version":sqlite3.sqlite_version,"cases":rows,
            "synthetic":True,"inference":False,"training":False}

if __name__=="__main__":print(json.dumps(run()),flush=True)
