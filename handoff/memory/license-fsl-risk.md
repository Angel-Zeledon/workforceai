---
name: license-fsl-risk
description: The pycaret repo is FSL-1.1-MIT since 2026-04-27; owner chose a clean-room rewrite into a new repo mlflow-es (GO given 2026-11-22)
metadata:
  node_type: memory
  type: project
  originSessionId: da0da158-dc39-4aa3-b25a-b60001baaaba
  modified: 2026-11-23T00:17:31.897Z
---

The repo (C:\Users\Jahir\Documents\mymlflow\pycaret) was relicensed by the upstream author on 2026-04-27 (commit 99adbd64) from MIT to FSL-1.1-MIT. FSL forbids "Competing Use"; each version converts to MIT two years after release. Code before 2026-04-27 is MIT (keep its notices).

**Why:** the owner sells "mlflow" (built on this code) as a $20,000 license — likely Competing Use. Renaming/removing "PyCaret" alone does not cure it.

2026-11-22 ~18:40 OWNER GO ("solo me importa poder vender mi codigo y no usarla"): execute the clean-room plan (branch feat/studio-v2-prov, docs/superpowers/specs/2026-11-22-cleanroom-plan.md); de-PyCaret rename is folded into the import tool's codemod (plan on feat/studio-v2-depyc).
- New product repo: C:\Users\Jahir\Documents\mlflow-es (clean team only; deny rules on the old repo).
- Evidence/clerk tools repo: C:\Users\Jahir\Documents\mlflow-es-evidence.
- Phase 0 (P0 corpus, I0 skeleton+gate, I1 import tool) dispatched 2026-11-22; freeze the baseline after the current polish/BF wave merges and deploys.

**How to apply:** implementation agents get briefs built only from clerk-approved specs, never forked, never told to look at the old repo. Don't sell new licences until cut-over; recommend counsel review (not legal advice). Related: [[studio-v2-effort]], [[prod-mlflow-es]].

2026-11-23: R1/R2 independence reviews done (evidence repo reviews/: 1,205 KEEP, 285 rewrite), corpus v3 + gate procedure + import-tool rules done (P0b). Next: freeze baseline at main e882bf73 -> real import into mlflow-es -> SP-API-0/H, SP-WEB-0.
