# R3-G1 — local corpus admission
29.11.2026. No approved data created. This gate replaces the flag-only path in the actual QLoRA CLI. Existing legacy exporters remain historical tooling and cannot authorize a pilot through train_qlora. No private case material is sent to public CI.

1. Prepare candidate pool locally, pending only:
```sh
python -m npr_gm.admission prepare-public --output private_data/pool.jsonl
```
47 editorial candidates from 54 groups (24 prose: 18 original + 6 new; 23 prefetch including 15 alternate and 8 optional). Exclude the seven existing holds; no approved examples. Source/group and author identity preserved. Separate historical legacy rendering can be deliberately added as an alternative with same group and source, not a second independent example. Private archive extraction remains local; create envelopes {id, author_id, mode, row} with pending source-reviewed context. Do not invent missing archival inputs.

2. Owner specifies complete group-to-split map in private_data/groups.json, e.g. {"group-a":"train","group-b":"dev"}. Allowed train/dev/holdout/exclude. Owner also specifies applicable competence IDs for each candidate in private_data/applicability.json, before scoring, following ANNOTATION_GUIDE. Mandatory C01–C04, also C10 for structured; C11 when applicable, key competence must be listed. Group near-paraphrases/related arcs manually, same source must not cross groups. No random assignments from the tool.
```sh
python -m npr_gm.admission freeze --candidates private_data/pool.jsonl --assignments private_data/groups.json --applicability private_data/applicability.json --output private_data/plan.json
```
Record exact output SHA256 externally before assessment. Plan binds each entire candidate envelope, mode, source, group, split, applicability and frozen private holdout checksum. Revisions require new plan and review, not hash substitution.

3. Generate blank review template:
```sh
python -m npr_gm.admission review-template --plan private_data/plan.json --plan-sha256 PLAN_SHA --output private_data/reviews.jsonl
```
An independent reviewer supplies real per-code evidence and soft reasons, verifies provenance/snapshot and rights; a separate leakage reviewer checks semantic proximity to public regression, public paired diagnostic, other groups and private frozen holdout, keeping its contents away from training authors. Review IDs are local pseudonyms, distinct from author and leakage reviewer. Hold/reject are explicit decisions; no forced scores for rejected examples. A distinct string cannot prove genuine independence or truth, so this is a procedural gate, not a signature or formal audit. No automatic approvals. For domain-critical scenes C11 applicable mandatory by reviewer; missing science authorization blocks any model-facing material independently.

4. Export or validate pilot locally (same gate):
```sh
python -m npr_gm.admission export --candidates private_data/pool.jsonl --plan private_data/plan.json --plan-sha256 PLAN_SHA --reviews private_data/reviews.jsonl --holdout private_data/holdout.jsonl --mode prefetch --output private_data/train-prefetch.jsonl
python -m npr_gm.train_qlora --revision FULL_HF_SHA --candidates private_data/pool.jsonl --admission-plan private_data/plan.json --plan-sha256 PLAN_SHA --reviews private_data/reviews.jsonl --holdout private_data/holdout.jsonl --contract prefetch --output private_data/pilot-prefetch
```
Without --run: only local verification, no model downloads or CUDA. No old flag-only bypass in actual trainer; smoke remains separate. Only approved train dialogues of selected mode, at least one approved dev dialogue of same mode required (not sufficient for meaningful validation). Dev/holdout never exported to training. Exact public and private overlap and cross-split exact text blocked; semantic review remains a human obligation. Mandatory sources are host context and masked; optional calls remain assistant targets. 1024 default based on measured 545-token maximum; actual tokenizer rejects overlength without truncation. No actual model training. Run only on trusted isolated local files, no protection from intentional tampering by owner. Review template and outputs non-overwriting under private_data. Actual private holdout checksum is verified before export, never printed in error contents. Public tests use only synthetic placeholders.

Admission receipt records exact bytes of pool/reviews/plan used and hash of rendered training dialogs, not a later reread after GPU run. Strict JSON parser rejects duplicate object keys and nonfinite numbers. Synthetic file-bound regression does not use real private holdout.
