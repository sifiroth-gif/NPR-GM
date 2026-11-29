# Local handoff — R2/R3/R5/R6
29.11.2026. Laptop is now the next genuine dependency, not a mandatory inference server. The owner should first report only non-identifying output from the following commands on the laptop, no private archives or closed holdout:
```sh
nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version --format=csv
python --version
git --version
```
Also report OS and available disk capacity in GiB. If NVIDIA query fails, report error type. Actual dedicated VRAM may differ from previously reported 8 GB. Do not install packages, download full weights or run CUDA until environment and storage confirmed. No cloud subscriptions, no model training on phone.

After OS check, clone public NPR-GM locally into a separate directory; run python -m npr_gm.hardware and python -m unittest discover -s tests -v. For original engine integration, owner uses a deliberately isolated read-only NPR clone and full code SHA, then python -m npr_gm.original_smoke --isolated-copy --root PATH --code-rev FULL_CODE_SHA. It extracts only engine code into a synthetic temporary repo. It must not publish a turn or modify the original clone. See LOCAL_INTEGRATION.md. Aggregate receipt only, no raw state.

In parallel, owner-local preparation of private corpus: python -m npr_gm.admission prepare-public --output private_data/pool.jsonl; extract archive candidates using CORPUS_PIPELINE.md if authorized, reconstruct as-of-turn context; preserve original provenance, exclude incomplete snapshots. Owner and independent reviewer assign groups and applicable competencies before assessment; leakage reviewer compares with frozen holdout privately. See ADMISSION.md. No review credentials/holdout/raw data in public Git or CI. If only one reviewer is available, mark limitation; do not pretend two independent reviewers or authorize pilot using invented attestations.

GPU tooling smoke is a separate three-step synthetic fixture, not training on game data. After hardware confirmation, choose model/quant and dependencies compatible with the measured VRAM/OS. Use pinned official model revision and command from QLORA_PILOT.md (smoke only; max_length 128–512 initially, --steps <=3, --accum 1), then inspect actual receipt. Do not start the reviewed pilot until enough approved independent train and dev groups exist, private holdout remains frozen, and GPU smoke succeeds. R3-K science clearance remains outstanding. Pixel runtime test later.
