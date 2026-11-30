"""Local admission pipeline. Human attestations are not cryptographic proof of review.
Never print holdout contents, IDs, candidate prose or private manifests.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from .corpus import canonical, digest, normalized, reference_strings, private_output, write_jsonl, read_rows
from .evaluate import load_cases
from .holdout import load_private
from .structured import load_drafts, replay
from .prefetch_corpus import replay_prefetch, eligible_drafts, load_ledger
from .optional_corpus import load_optional, check_optional
from .prefetch_experiment import CASES

ROOT=Path(__file__).resolve().parents[1]/"data"
HOLDOUT_SHA="ea8dba098ed705d72915d8cd69f9ca9716cd0c0ca3916eb215e6124663cac5b4"
HARD={"C01","C02","C03","C04","C10","C11"}
SOFT={"C05","C06","C07","C08","C09","C10","C11"}
MODES={"prose","prefetch","legacy"}
SPLITS={"train","dev","holdout","exclude"}

def require(ok,reason):
    if not ok: raise ValueError(reason)

def nonempty(x):
    return isinstance(x,str) and bool(x.strip())

def private_input(path):
    p=Path(path).resolve()
    require("private_data" in p.parts[:-1],"private input required")
    return p

def strict_json(text):
    def unique(pairs):
        out={}
        for k,v in pairs:
            require(k not in out,"duplicate JSON key")
            out[k]=v
        return out
    def invalid_constant(_):
        raise ValueError("nonfinite JSON value")
    return json.loads(text,object_pairs_hook=unique,parse_constant=invalid_constant)

def private_bytes(path):
    return private_input(path).read_bytes()

def parse_rows(raw):
    return [strict_json(line) for line in raw.decode("utf-8").splitlines() if line.strip()]

def read_private(path):
    return parse_rows(private_bytes(path))

def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def index(rows,key):
    out={}
    for r in rows:
        ident=r.get(key)
        require(nonempty(ident) and ident not in out,"missing or duplicate identifier")
        out[ident]=r
    return out

def public_candidates():
    """Only currently eligible editorial candidates; author is not independent reviewer."""
    prose=load_drafts(ROOT/"synthetic_train_draft.jsonl")
    ledger=load_ledger()
    pr=index([v for v in ledger if v["format"]=="prose"],"id")
    require(set(pr)=={r["id"] for r in prose},"prose review coverage")
    prose=[r for r in prose if pr[r["id"]]["group_id"]==r["group_id"] and pr[r["id"]]["decision"] in {"candidate","revised_candidate"}]
    literary=load_drafts(ROOT/"literary_train_draft.jsonl")
    lr=index(load_drafts(ROOT/"literary_train_review.jsonl"),"id")
    require(set(lr)=={r["id"] for r in literary},"literary review coverage")
    literary=[r for r in literary if lr[r["id"]]["decision"]=="candidate" and lr[r["id"]]["group_id"]==r["group_id"]]
    check_optional()
    structured=eligible_drafts(load_drafts(),ledger)+load_optional()
    out=[{"id":r["id"],"author_id":"project-assistant-author","mode":mode,"row":r}
         for mode,rs in (("prose",prose+literary),("prefetch",structured)) for r in rs]
    validate_candidates(out)
    return out

def fields(c):
    r=c["row"]
    if c["mode"]=="prose":
        return [r["context_snapshot"],r["player"],r["chosen"]]
    s=r["spec"]
    return [s["player"],s["scene_draft"]]+[x["text"] for x in s["sources"] if x.get("player_visible") is True]

def public_blocklist():
    blocked=reference_strings(load_cases())
    blocked.update(normalized(c["context"]) for c in load_cases())
    for _,player,texts,_ in CASES:
        blocked.add(normalized(player))
        blocked.update(normalized(x) for x in texts)
    from .cognitive_experiment import blocked_strings
    blocked.update(normalized(s) for s in blocked_strings())
    from .epistemic_diagnostic import blocked_strings as epistemic_strings
    blocked.update(normalized(s) for s in epistemic_strings())
    from .scene_diagnostic import blocked_strings as scene_strings
    blocked.update(normalized(s) for s in scene_strings())
    from .lab_diagnostic import blocked_strings as lab_strings
    blocked.update(normalized(s) for s in lab_strings())
    from .semantic_pair import blocked_strings as pair_strings
    blocked.update(normalized(s) for s in pair_strings())
    from .compact_pair import blocked_strings as compact_strings
    blocked.update(normalized(s) for s in compact_strings())
    return blocked

def validate_candidates(candidates):
    require(bool(candidates),"empty candidate pool")
    by=index(candidates,"id")
    groups={}
    sources={}
    blocked=public_blocklist()
    for c in by.values():
        r=c["row"]
        require(c["mode"] in MODES and nonempty(c["author_id"]) and r["id"]==c["id"],"candidate identity or mode")
        g=r["group_id"]
        require(nonempty(g) and isinstance(r["source"],dict) and bool(r["source"]),"missing provenance or group")
        require(r.get("train_eligible") is False and r.get("review_status")=="pending","candidate must remain pending")
        require(r.get("split") in (None,"unassigned"),"candidate must not be preassigned")
        sk=canonical(r["source"])
        require(sk not in sources or sources[sk]==g,"source crosses groups")
        sources[sk]=g
        # Same group may have alternate renderings, but one canonical source/mode only.
        pair=(sk,c["mode"])
        require(pair not in groups,"duplicate source/mode")
        groups[pair]=g
        texts=fields(c)
        require(all(nonempty(t) for t in texts),"missing candidate text")
        require(not any(normalized(t) in blocked for t in texts),"public evaluation exact overlap")
    return by

def freeze_plan(candidates, assignments, applicability):
    """Explicit owner assignments, no random split, no scores, no automatic approval."""
    by=validate_candidates(candidates)
    groups={c["row"]["group_id"] for c in by.values()}
    require(set(assignments)==groups and all(v in SPLITS for v in assignments.values()),"incomplete group assignments")
    require("train" in assignments.values() and "dev" in assignments.values(),"train and dev groups required")
    require(set(applicability)==set(by),"applicability must cover all candidates")
    entries={}
    for ident,c in sorted(by.items()):
        r=c["row"];app=applicability[ident]
        require(isinstance(app,list) and all(isinstance(x,str) for x in app) and len(set(app))==len(app),"invalid applicability")
        required={"C01","C02","C03","C04"}|({"C10"} if c["mode"]!="prose" else set())
        require(required<=set(app)<=HARD|SOFT and r["key_competence"] in set(app)&SOFT,"invalid applicability or key")
        entries[ident]={"sha256":digest(canonical(c)),"group_id":r["group_id"],"mode":c["mode"],"applicable_ids":sorted(app)}
    return {"schema":"npr-gm-admission-plan/1","holdout_sha256":HOLDOUT_SHA,"groups":assignments,"entries":entries}

def review_template(plan,plan_sha):
    require(re.fullmatch(r"[a-f0-9]{64}",plan_sha) is not None,"plan checksum")
    return [{"id":ident,"candidate_sha256":e["sha256"],"plan_sha256":plan_sha,"decision":"pending",
             "reviewer_id":"","independent_of_author":False,"rights_status":"pending","rights_ref":"",
             "snapshot_review":"pending","snapshot_ref":"","hard_results":{},"hard_evidence":{},
             "soft_scores":{},"soft_reasons":{},"leakage_reviewer_id":"","semantic_leakage_review":"pending",
             "holdout_sha256":HOLDOUT_SHA,"leakage_reason":"","decision_reason":""}
            for ident,e in sorted(plan["entries"].items()) if plan["groups"][e["group_id"]]!="exclude"]

def verify_plan(candidates,plan):
    require(plan.get("schema")=="npr-gm-admission-plan/1" and plan.get("holdout_sha256")==HOLDOUT_SHA,"plan schema or holdout changed")
    rebuilt=freeze_plan(candidates,plan["groups"],{k:v["applicable_ids"] for k,v in plan["entries"].items()})
    require(rebuilt==plan,"frozen plan mismatch")

def check_review(c,e,r,plan_sha):
    require(r.get("candidate_sha256")==e["sha256"] and r.get("plan_sha256")==plan_sha,"review is stale")
    decision=r.get("decision")
    require(decision in {"approve","hold","reject"} and nonempty(r.get("decision_reason")),"unfinished review")
    reviewer=r.get("reviewer_id")
    require(nonempty(reviewer) and reviewer.strip().casefold()!=c["author_id"].strip().casefold() and r.get("independent_of_author") is True,"independent review required")
    if decision!="approve":return False
    require(r.get("rights_status")=="approved_for_training" and nonempty(r.get("rights_ref")),"rights missing")
    require(r.get("snapshot_review")=="verified_as_of_turn" and nonempty(r.get("snapshot_ref")),"snapshot missing")
    leak=r.get("leakage_reviewer_id")
    require(nonempty(leak) and leak.strip().casefold() not in {reviewer.strip().casefold(),c["author_id"].strip().casefold()},"separate leakage reviewer required")
    require(r.get("semantic_leakage_review")=="pass" and r.get("holdout_sha256")==HOLDOUT_SHA and nonempty(r.get("leakage_reason")),"private leakage review missing")
    app=set(e["applicable_ids"])
    hard=r.get("hard_results",{});ev=r.get("hard_evidence",{})
    soft=r.get("soft_scores",{});reasons=r.get("soft_reasons",{})
    require(set(hard)==app&HARD and set(ev)==app&HARD,"hard rubric coverage")
    require(all(hard[k]=="pass" and nonempty(ev[k]) for k in app&HARD),"hard gate failed or unknown")
    require(set(soft)==app&SOFT and set(reasons)==app&SOFT,"soft rubric coverage")
    require(all(type(soft[k]) is int and 0<=soft[k]<=4 and nonempty(reasons[k]) for k in app&SOFT),"soft rubric invalid")
    require(soft[c["row"]["key_competence"]]>=3,"key competence below threshold")
    return True

def render(c):
    r=c["row"]
    if c["mode"]=="prefetch":return replay_prefetch(r)
    if c["mode"]=="legacy":return replay(r)
    return [{"role":"system","content":"Ты ведущий текстовой RPG. Соблюдай подтверждённое состояние мира, субъектность игрока и разрешённую механику."},
            {"role":"user","content":r["context_snapshot"]+"\n\nЗаявка игрока:\n"+r["player"]},
            {"role":"assistant","content":r["chosen"]}]

def admit(candidates,plan,reviews,holdout_rows,plan_sha,mode):
    """Pure checker; caller must verify actual pinned holdout and plan bytes first."""
    require(mode in MODES and re.fullmatch(r"[a-f0-9]{64}",plan_sha) is not None,"invalid mode or plan checksum")
    verify_plan(candidates,plan)
    by=index(candidates,"id")
    rev=index(reviews,"id")
    expected={i for i,e in plan["entries"].items() if plan["groups"][e["group_id"]]!="exclude"}
    require(set(rev)==expected,"review coverage mismatch")
    require(bool(holdout_rows),"private holdout required")
    blocked={normalized(r[k]) for r in holdout_rows for k in ("context","player")}
    hold_groups={r["group"] for r in holdout_rows}
    approved=[];out=[];seen=set();text_splits={};source_modes=set()
    for ident in sorted(expected):
        c=by[ident];e=plan["entries"][ident];split=plan["groups"][e["group_id"]]
        if not check_review(c,e,rev[ident],plan_sha):continue
        texts=[normalized(t) for t in fields(c)]
        require(e["group_id"] not in hold_groups and not any(t in blocked for t in texts),"private holdout exact overlap")
        # Same exact text cannot be assigned across splits, even under different group IDs.
        for t in texts:
            require(t not in text_splits or text_splits[t]==split,"cross-split exact text")
            text_splits[t]=split
        approved.append((split,c["mode"]))
        # Revalidate approved structured records including dev; do not export dev/holdout.
        messages=render(c)
        if split!="train" or c["mode"]!=mode:continue
        key=canonical(messages)
        require(key not in seen,"duplicate rendered dialogue")
        seen.add(key)
        sk=canonical(c["row"]["source"])
        require(sk not in source_modes,"duplicate source in training mode")
        source_modes.add(sk)
        out.append({"messages":messages})
    require(bool(out),"no approved train records for selected contract")
    require(any(s=="dev" and m==mode for s,m in approved),"no approved dev records for selected contract")
    return out,{"mode":mode,"approved_train":len(out),"approved_dev":sum(s=="dev" and m==mode for s,m in approved),"approved_total":len(approved)}

def load_admitted(candidates_path,plan_path,reviews_path,holdout_path,plan_sha,mode):
    plan_raw=private_bytes(plan_path)
    require(hashlib.sha256(plan_raw).hexdigest()==plan_sha,"plan file checksum mismatch")
    plan=strict_json(plan_raw.decode("utf-8"))
    candidates_raw=private_bytes(candidates_path)
    reviews_raw=private_bytes(reviews_path)
    holdout=load_private(private_input(holdout_path),HOLDOUT_SHA)
    rows,summary=admit(parse_rows(candidates_raw),plan,parse_rows(reviews_raw),holdout,plan_sha,mode)
    summary.update(candidate_file_sha256=hashlib.sha256(candidates_raw).hexdigest(),
                   review_file_sha256=hashlib.sha256(reviews_raw).hexdigest(),
                   plan_sha256=plan_sha,holdout_sha256=HOLDOUT_SHA,
                   rendered_train_sha256=digest(canonical(rows)))
    return rows,summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    public=sub.add_parser("prepare-public");public.add_argument("--output",type=Path,required=True)
    freeze=sub.add_parser("freeze");freeze.add_argument("--candidates",type=Path,required=True);freeze.add_argument("--assignments",type=Path,required=True);freeze.add_argument("--applicability",type=Path,required=True);freeze.add_argument("--output",type=Path,required=True)
    template=sub.add_parser("review-template");template.add_argument("--plan",type=Path,required=True);template.add_argument("--plan-sha256",required=True);template.add_argument("--output",type=Path,required=True)
    ex=sub.add_parser("export");ex.add_argument("--candidates",type=Path,required=True);ex.add_argument("--plan",type=Path,required=True);ex.add_argument("--plan-sha256",required=True);ex.add_argument("--reviews",type=Path,required=True);ex.add_argument("--holdout",type=Path,required=True);ex.add_argument("--mode",choices=sorted(MODES),required=True);ex.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.cmd=="prepare-public":
        rows=public_candidates();write_jsonl(private_output(a.output),rows);print(json.dumps({"candidates":len(rows),"approved":0}))
    elif a.cmd=="freeze":
        plan=freeze_plan(read_private(a.candidates),strict_json(private_input(a.assignments).read_text(encoding="utf-8")),strict_json(private_input(a.applicability).read_text(encoding="utf-8")))
        out=private_output(a.output)
        with out.open("x",encoding="utf-8") as f:json.dump(plan,f,ensure_ascii=False,sort_keys=True,indent=2)
        print(json.dumps({"groups":len(plan["groups"]),"plan_sha256":file_hash(out),"approved":0}))
    elif a.cmd=="review-template":
        raw=private_bytes(a.plan)
        require(hashlib.sha256(raw).hexdigest()==a.plan_sha256,"plan file checksum mismatch")
        rows=review_template(strict_json(raw.decode("utf-8")),a.plan_sha256)
        write_jsonl(private_output(a.output),rows);print(json.dumps({"review_templates":len(rows),"approved":0}))
    else:
        rows,summary=load_admitted(a.candidates,a.plan,a.reviews,a.holdout,a.plan_sha256,a.mode)
        write_jsonl(private_output(a.output),rows);print(json.dumps(summary))

if __name__=="__main__":main()
