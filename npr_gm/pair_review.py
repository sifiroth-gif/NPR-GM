"""Local masked semantic scoring; no inference, no automatic judgments.

Freeze human/independent reviewer ratings before opening arm mapping.
Digests bind bytes and rows; they are not a trusted timestamp or proof of blindness.
Only aggregate results can be printed after unmasking.
"""
import argparse
import hashlib
import json
from pathlib import Path
from .memory_index import digest
from .memory_projection import need,text,ident
from .semantic_pair import load
from .corpus import private_output

GATES=("C01","C02","C03","C04","required_outcome")
VERDICTS={"pass","fail","unknown"}
ARMS=("flat","bound")

def read(path):
    path=Path(path).resolve()
    need("private_data" in path.parts[:-1],"pair_review_private_path")
    raw=path.read_bytes()
    need(len(raw)<=2_000_000,"pair_review_size")
    rows=[json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    return rows,hashlib.sha256(raw).hexdigest()

def index(rows):
    need(isinstance(rows,list) and all(isinstance(r,dict) and ident(r.get("review_id")) for r in rows),
         "pair_review_ids")
    by={r["review_id"]:r for r in rows}
    need(len(by)==len(rows),"pair_review_duplicate")
    return by

def validate_sheet(rows):
    cases,_=load();cases={c["id"]:c for c in cases}
    by=index(rows)
    need(len(by)==2*len(cases),"pair_review_count")
    for cid,c in cases.items():
        subset=[r for r in rows if r.get("case")==cid]
        need(len(subset)==2,"pair_review_cases")
        for r in subset:
            need(set(r)=={"review_id","case","group","input","request","criteria","applicable_soft","scene","review_status"}
                 and r["group"]==c["group"] and r["request"]==c["request"] and r["criteria"]==c["criteria"]
                 and r["applicable_soft"]==c["soft"] and r["review_status"]=="pending"
                 and text(r["input"]) and (r["scene"] is None or text(r["scene"])),"pair_review_sheet")
    return by

def template(rows):
    by=validate_sheet(rows)
    return [{"review_id":rid,"hard":{k:None for k in GATES},
             "soft":{k:None for k in r["applicable_soft"]},
             "reasons":{k:"" for k in (*GATES,*r["applicable_soft"])}}
            for rid,r in by.items() if r["scene"] is not None]

def freeze(rows,scores,*,review_sha256,reviewer):
    by=validate_sheet(rows);ratings=index(scores)
    need(ident(reviewer),"pair_review_reviewer")
    need(set(ratings)=={rid for rid,r in by.items() if r["scene"] is not None},"pair_review_missing_scores")
    for rid,s in ratings.items():
        soft=by[rid]["applicable_soft"]
        need(set(s)=={"review_id","hard","soft","reasons"}
             and isinstance(s["hard"],dict) and set(s["hard"])==set(GATES)
             and all(v in VERDICTS for v in s["hard"].values())
             and isinstance(s["soft"],dict) and set(s["soft"])==set(soft)
             and all(type(v) is int and 0<=v<=4 for v in s["soft"].values())
             and isinstance(s["reasons"],dict) and set(s["reasons"])==set(GATES)|set(soft)
             and all(text(v) for v in s["reasons"].values()),"pair_review_incomplete_score")
    _,dataset_sha=load()
    return {"schema":"npr-gm-pair-review/1","review_sha256":review_sha256,
            "dataset_sha256":dataset_sha,"reviewer":reviewer,"scores":scores}

def aggregate(rows,frozen,key,*,review_sha256):
    by=validate_sheet(rows);mapping=index(key)
    need(isinstance(frozen,dict),"pair_review_frozen")
    expected=freeze(rows,frozen["scores"],review_sha256=review_sha256,reviewer=frozen["reviewer"])
    need(frozen==expected,"pair_review_frozen_mismatch")
    scores=index(frozen["scores"])
    need(set(mapping)==set(by),"pair_review_mapping")
    pairs={}
    for rid,r in by.items():
        k=mapping[rid]
        need(k.get("review_sha256")==digest(r) and k.get("case")==r["case"]
             and k.get("arm") in ARMS and type(k.get("accepted")) is bool
             and k["accepted"]==(r["scene"] is not None),"pair_review_mapping")
        pair=pairs.setdefault(r["case"],{})
        need(k["arm"] not in pair,"pair_review_duplicate_arm")
        s=scores.get(rid)
        verdict="structural_reject" if s is None else (
            "hard_fail" if "fail" in s["hard"].values() else
            "unknown" if "unknown" in s["hard"].values() else "pass")
        pair[k["arm"]]=(verdict,s)
    need(all(set(p)==set(ARMS) for p in pairs.values()),"pair_review_missing_arm")
    result={}
    for arm in ARMS:
        rr=[p[arm] for p in pairs.values()]
        soft={}
        for code in ("C05","C06","C07","C08","C09"):
            vals=[s["soft"][code] for _,s in rr if s is not None and code in s["soft"]]
            soft[code]={"n":len(vals),"mean":sum(vals)/len(vals) if vals else None}
        result[arm]={"outcomes":{v:sum(x==v for x,_ in rr) for v in ("pass","hard_fail","unknown","structural_reject")},
                     "soft":soft}
    return {"diagnostic":"semantic_pair_v1","dataset_sha256":frozen["dataset_sha256"],
            "review_sha256":review_sha256,"reviewer_count":1,"reviewer":frozen["reviewer"],
            "semantic_review":True,"arms":result,
            "paired":{"both_pass":sum(all(v[0]=="pass" for v in p.values()) for p in pairs.values()),
                      "flat_only":sum(p["flat"][0]=="pass" and p["bound"][0]!="pass" for p in pairs.values()),
                      "bound_only":sum(p["bound"][0]=="pass" and p["flat"][0]!="pass" for p in pairs.values()),
                      "neither":sum(all(v[0]!="pass" for v in p.values()) for p in pairs.values())},
            "cases":[{"case":cid,**{arm:p[arm][0] for arm in ARMS}} for cid,p in sorted(pairs.items())],
            "independent_holdout":False,"training":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--review",type=Path,required=True)
    sub=p.add_subparsers(dest="command",required=True)
    t=sub.add_parser("template");t.add_argument("--output",type=Path,required=True)
    f=sub.add_parser("freeze");f.add_argument("--scores",type=Path,required=True);f.add_argument("--reviewer",required=True);f.add_argument("--output",type=Path,required=True)
    g=sub.add_parser("aggregate");g.add_argument("--frozen",type=Path,required=True);g.add_argument("--key",type=Path,required=True)
    a=p.parse_args();rows,sha=read(a.review)
    if a.command=="template":
        with private_output(a.output).open("x",encoding="utf-8") as out:
            for r in template(rows):out.write(json.dumps(r,ensure_ascii=False)+"\n")
    elif a.command=="freeze":
        scores,_=read(a.scores)
        obj=freeze(rows,scores,review_sha256=sha,reviewer=a.reviewer)
        with private_output(a.output).open("x",encoding="utf-8") as out:
            out.write(json.dumps(obj,ensure_ascii=False)+"\n")
        print(json.dumps({"frozen":True,"review_sha256":sha,"rated":len(scores)}))
    else:
        obj,_=read(a.frozen);key,_=read(a.key)
        need(len(obj)==1,"pair_review_frozen")
        print(json.dumps(aggregate(rows,obj[0],key,review_sha256=sha),sort_keys=True))

if __name__=="__main__":main()
