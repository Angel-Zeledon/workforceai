# Design: data labeling (WAVE11-LABELING)

## Found and extended
- `llm_extract` (AI labeling over a dataset, review queue): reused as a pre-label source (`prelabel_from_llm` reads a finished job's results). `runner._write_version` gained a `trigger` argument so the labeling export writes a dataset version through the same path.
- `image_sources` / `text_features`: image projects reference an image source (sha256, name, size per item; image served through an authenticated route); text projects read a text column of a stored CSV.
- `data_refresh` (`active_snapshot`, version registration): export registers a new immutable version; the source version is pinned by hash at project creation.
- Roles (`workspaces.py`, `members.py`, `project_access.py`): new workspace role `annotator`, read-only and without project visibility. Per-project roles (manager, reviewer, annotator) live in `labeling_members`.
- Limits (`PlanLimits`): new `max_labeling_items` (evaluation/free 2,000); no plan gating, only a cap.
- Error catalogue: `LabelingError` added to the scanner HELPERS; 49 codes in en/es.

## Model
`labeling_projects`, `labeling_members`, `labeling_items` (payload, status open|agreed|conflict|adjudicated, priority, suggestion, final label/source/by/at), `labeling_assignments`, `labeling_annotations`. One migration `a7d3e9c1b5f2` after `f1a3c5e7b9d2`.

## Rules (pure, `labeling/core.py`)
Schema/label validation per task; consensus (unanimous or majority) with K annotators per item; percent agreement, Cohen (pairs) and Fleiss kappa, object F1 overlap for spans/boxes; kappa bands.

## Active learning (`labeling/activelearn.py`)
TF-IDF + logistic regression on labeled items (min 20 labels, 2 per class), uncertainty by least confidence, margin or entropy; strategy `prelabel_confidence` as a fallback. Hook: every N final labels the queue is re-ranked.

## Export
New dataset version: label column plus `_source`, `_by`, `_at`, `_prelabel`, `_annotators`. Earlier version untouched.

## Licensing
Own implementation; no Label Studio code; no new dependency.

## Known limits
The `annotator` role is read-only and sees no projects, but other workspace-scoped read endpoints still admit any member, so it is not a hard lockdown.
