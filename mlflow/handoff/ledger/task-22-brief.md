## Task 22: Batch predictions (API)

**Do:** `POST /deployments/{id}/batch` accepting CSV / Excel / Parquet
upload (size limit from settings) → background job (reuse the jobs/queue
machinery) that validates columns against the model's input schema, predicts
(plus class probabilities for classifiers), and stores a result file in the
object store; `GET /batch-jobs/{id}` status and `GET /batch-jobs/{id}/download`.
Clear errors for missing/extra columns. Tests including a 10 000-row file.

