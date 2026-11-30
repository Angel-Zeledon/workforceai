# Design: Vision phase 1 — image classification on CPU

Branch `feat/studio-v2-vision`. Owner goal: a developer who does not do ML uploads a
ZIP of photos, one folder per class, and gets a working classifier with an HTTP
endpoint in minutes, reusing ranking, charts, report, deploy and MCP. The server has
no GPU (shared 4-core VPS), so phase 1 is **frozen pretrained embeddings + classic
models**. No torch at runtime.

## 1. Shape of the feature (one picture)

```
ZIP (folders = classes)  or  CSV + ZIP
   |  POST /workspaces/{ws}/image-sources            (validate, extract safely, strip EXIF, store)
   v
DataSource kind="images"  (manifest.json + files/<sha256>.<ext> in the object store)
   |  Job kind="image_embed" (worker, ONNX Runtime CPU, cached per image sha256)
   v
DataSource kind="csv_upload"  "<name> (features)"   one row per image: emb_0..emb_383, label, image_sha256
   |  the EXISTING classification flow (project/experiment/run, ranking, charts, report)
   v
Pipeline -> Deployment  --  POST /deployments/{slug}/predict-image  (multipart or base64 JSON)
```

Why a derived CSV table: every consumer (run dispatch, profile, plots, batch,
registry, drift, MCP) already reads `csv_upload`. The images source stays the
owner of the pixels; the features table is just another dataset. Its `config`
carries `image_features = {source_id, model_id, model_sha256, dim, classes}`, which is
how a deployment recognises itself as an image model, even if the images source
is later deleted.

No new tables, no migration: image source state lives in `DataSource.config` and
the embedding work is a `Job` row (`kind="image_embed"`), same pattern as
`batch_predict_file`.

## 2. Embedding model (licence first)

Chosen: **DINOv2 ViT-S/14** (`facebook/dinov2-small`), ONNX published as
`Xenova/dinov2-small/onnx/model.onnx` at commit
`c2bb04a51fab207c420665f1946016107bffc701`, sha256
`83141175ec78b4ff9a2bb58a4c7c264ba0054d1c2e122e5a8114b79a8d4179ea`, 88,459,888 bytes.
Apache-2.0 for code and weights (HF model card: `license: apache-2.0`; Meta
re-licensed DINOv2 from CC-BY-NC to Apache-2.0 in 2023). Output `last_hidden_state`
[B,257,384]; the embedding is the CLS token (384 floats), L2 normalised.
Preprocessing as the card: resize short side 256 (bicubic), centre crop 224,
ImageNet mean/std.

Evaluated and rejected:

| Candidate | Verdict |
|---|---|
| OpenCLIP ViT-B/32 LAION-2B | Weights MIT, but the model card states "Any deployed use case of the model - whether commercial or not - is currently out of scope" and the data is uncurated LAION-5B. A paid product serving it is exactly a deployed use. Also 350 MB fp32 and 2-3x slower. Rejected. |
| torchvision / timm ImageNet models (MobileNet, EfficientNet, ResNet) | Code BSD/Apache, but the weights are trained on ImageNet-1k whose terms are non-commercial research; torchvision does not grant a weights licence. Rejected. |
| MobileCLIP (Apple) | Apple sample-code licence, not OSI. Rejected. |
| Ultralytics / YOLO | AGPL. Excluded by the brief. |
| DINOv2 ViT-S/14 | Apache-2.0 weights; chosen. Residual risk below. |

Residual risk, said plainly: the model card does not enumerate the training set;
the DINOv2 paper describes LVD-142M, curated from a web crawl by retrieval against
several public datasets. Apache-2.0 is the licence Meta grants for the weights;
whether upstream data terms add obligations to a downstream user is a legal
question the licence file does not answer. Owner decision recorded in the ADR.

Delivery: the Docker build downloads the file by commit-pinned URL and verifies the
sha256 (build fails on mismatch) into `/opt/models/dinov2-small.onnx`; a
`manifest.json` next to it records source, licence, hash. At runtime the file is
re-hashed once at first load (`PYCARET_IMAGES_MODEL_PATH`, default
`/opt/models/dinov2-small.onnx`). Torch is never installed. If the file is absent
the feature answers a coded 503 `image_model_unavailable` and the UI hides itself
(capability flag in `GET /image-sources/capabilities`).

Runtime: `onnxruntime` is already in the image (`export` extra) and Pillow comes with
matplotlib; no lockfile change. Both imports are lazy.

## 3. Ingest and safety

Settings (env, `PYCARET_IMAGES_*`), with plan overrides on `PlanLimits`
(`max_images`, `max_image_zip_bytes`, `max_embed_seconds`; free 5,000 images / 200 MB /
15 min, pro 20,000 / 400 MB / 40 min, team 50,000 / 500 MB / 2 h; self-hosted uses the
env defaults 20,000 / 200 MB / 1 h):

| Cap | Default |
|---|---|
| zip upload bytes | 200 MB |
| images | 20,000 (plan) |
| per image bytes | 8 MB |
| max pixels | 12 MP (`Image.MAX_IMAGE_PIXELS` set, `DecompressionBombError` caught) |
| total uncompressed bytes | 2 GB |
| zip entries (files + dirs) | images + 2,000, hard 50,000 |
| compression ratio per entry | 200x with min 1 MB slack |
| classes | 2..200; min 1 image to keep, warn under 10 |

Extraction never uses `ZipFile.extract`. We iterate `infolist()` and, per entry:
reject symlinks (`external_attr` mode S_IFLNK), absolute paths, drive letters,
`..` components, backslash tricks, NUL, over-long names, encrypted entries; read
through a counting reader that stops at `min(declared, per-image cap)+1` so a lying
header cannot expand; never write the entry name to disk. Files are stored under
`images/<workspace_id>/<source_id>/files/<sha256>.<ext>`; the entry name only appears
in the manifest as data. Format is decided by magic bytes (JPEG `FFD8FF`, PNG
`89504E47...`, WebP `RIFF....WEBP`), never the extension or client mime; Pillow
`open` + `verify` is not enough, so each image is fully decoded once (`load()`) in
the worker thread with a pixel cap, then **re-encoded** (EXIF and all metadata
dropped; EXIF orientation applied first). Re-encode: JPEG q90 for JPEG, PNG for PNG,
WebP lossless-ish q90 for WebP; images over 1024 px on the long side are downscaled
to 1024 (keeps storage and embedding cost bounded, the model only sees 224 anyway).
Duplicates by sha256 of the stored bytes are kept once per class, flagged as warnings
(`duplicate_in_class`) or conflicts (`duplicate_across_classes`, the later copy
dropped). Unreadable files are listed as warnings, not fatal, unless nothing is left.

Folder layout rules: ZIP with `class/img.jpg` (macOS `__MACOSX/`, dotfiles and
`Thumbs.db` ignored; a single wrapping folder is unwrapped). Images at the zip root
without a CSV: coded 422 `images_zip_no_classes`. CSV + ZIP: the CSV has two
columns (`file`, `label`; header names `file|filename|image|path` and
`label|class|target|category` recognised), matched on the entry path or base name.
Unmatched rows and unlabelled images become warnings.

Concurrency: a per-workspace ingest semaphore (default 2 concurrent) and a global one
(default 3), taken after the stream to disk; a refusal is 429 `image_ingest_busy`
(retry-after). Upload route is rate limited per user. Writes need workspace writer
role; demo accounts blocked from writes like neighbours (`demo.*`).

Thumbnails: `GET /image-sources/{id}/images/{sha}/thumb?size=160` — authenticated
(workspace member), the sha must belong to that source's manifest, never a public
path, `Cache-Control: private`. Thumbnails are generated lazily and cached in the object
store (`.../thumbs/<sha>-160.jpg`). 404 is the same for "no source" and "other
workspace".

## 4. Embeddings job

`POST /image-sources/{id}/features` (editor) queues `image_embed`. The worker:
reads the manifest, loads each image, preprocesses with Pillow (`draft()` for JPEG to
decode fast), batches of 16, runs the session (`intra_op_num_threads` =
`PYCARET_IMAGES_THREADS`, default 2; sequential execution mode), caches each vector as
`images/<ws>/_emb/<model8>/<aa>/<sha>.npy`. Memory is O(batch). A per-plan time
budget (`max_embed_seconds`) aborts with the cache kept, so a re-run resumes
(`image_embed_time_budget`). Progress `{done,total,cached,images_per_s}` is written to
the source's `config.features` at most every 2 s. On finish the worker writes the
CSV (float32 as `%.5g`), stores it like an upload, registers the derived
`csv_upload` DataSource (or replaces the file of the previous derived one with
a new Dataset version when re-run), and links `config.features.data_source_id`.
Corrupt-at-embed-time images are skipped with a warning count.

## 5. Training

Reuses everything. `POST /image-sources/{id}/train` (editor) is a convenience:
creates (or reuses) a project, one classification experiment on the features
source (`target=label`, ignored `image_sha256`), a pipeline spec with recipe `auto`
and the algorithm list suited to dense embeddings (`lr`, `svm`, `knn`, `mlp`,
`lightgbm`), and dispatches a compare run; returns `{project_id, experiment_id,
run_id}`. The UI navigates to the normal Results page. Run dispatch on an `images` source
answers 409 `image_source_use_features`.

## 6. Results (image view)

`GET /runs/{run_id}/image-results?trial_id=` returns, from the holdout predictions
of the chosen trial: class list, confusion matrix, and for each off-diagonal cell up to
6 example image refs (`sha`, predicted, actual, confidence), plus the 12 most confident
mistakes. Thumbnails come from the authorised thumb route. Needs the run's features
table (`image_sha256` column) so rows map back to files. The web adds an "Images" tab on
Results for image runs.

## 7. Predict

New routes beside the tabular ones (same auth, rate limit, logging, `model` block):
`POST /deployments/{slug}/predict-image` and
`POST /inference/{workspace_id}/{model}/predict-image`.
Inputs: `multipart/form-data` with one or more `file` parts, or JSON
`{"images": [{"name": "a.jpg", "base64": "..."}]}` (data URLs accepted). Caps per
request: 8 images, 8 MB each, 12 MP, body 32 MB (`PYCARET_IMAGES_PREDICT_*`); same magic
byte sniffing and decode caps as ingest. Embedding runs in the API process in a bounded
`ThreadPoolExecutor(max_workers=PYCARET_IMAGES_PREDICT_THREADS=2)` with a queue limit
(429 `image_predict_busy`); one ONNX session shared. Response:
`{predictions:[{index,name,prediction,probabilities}], model, latency_ms, ...}`.
A tabular `/predict` on an image deployment answers 422 `image_deployment_use_predict_image`;
an image on a tabular deployment 422 `deployment_not_image_model`.
`GET /deployments/{id}/endpoint` gains `input_kind: "image"`, the image URL and an
image example; the web tester shows a file picker and the snippets (curl, fetch,
requests) send an image. ONNX export of the whole pipeline (embedding + classifier)
is out of scope for phase 1; the export button for an image run says so, in en and es.

## 8. Other surfaces

* MCP `quick_train`: accepts `images_zip_url` (HTTPS, SSRF-pinned as the existing URL
  fetch) when cheap; otherwise listed as phase 2 in the report.
* Use case card "Classify product photos": sample set generated with Pillow at click
  time (3 classes of synthetic fabric patterns, deterministic seed, ~45 images, no
  third-party images shipped). The docs state it is synthetic.
* Docs pages en + es: guide `vision` and API additions.
* Web: Data page "Upload images" entry, image source page (grid per class with counts,
  warnings, features progress, Train button), Results "Images" tab, deployment tester
  and snippets. HelpTips on embedding, class, imbalance.

## 9. Not in phase 1

Fine-tuning, detection/segmentation, GPU, ONNX export of image pipelines, video, image
augmentation, per-image labels editing, active learning.

## 10. Open questions (owner)

1. Accept the DINOv2 data-provenance residual risk (section 2).
2. Plan numbers (section 3) are placeholders until pricing is set.
3. Phase 2 candidates: ONNX export of the full pipeline; larger model on paid plans.
