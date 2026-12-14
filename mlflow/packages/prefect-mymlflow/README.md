# prefect-mymlflow

Prefect tasks and a flow that trigger and monitor pipeline runs of a PyCaret / mymlflow.com
control plane. A thin `httpx` client: the control plane runs the steps.

```bash
pip install prefect-mymlflow    # Prefect comes from your environment
export PYCARET_URL=https://pycaret.example.com PYCARET_TOKEN=pck_...
```

```python
from prefect import flow
from prefect_mymlflow import trigger_pipeline, wait_for_run, run_pipeline

@flow
def nightly():
    run_id = trigger_pipeline(workspace_id="WS", pipeline_name="churn-weekly", params={"min_auc": 0.85})
    wait_for_run(run_id, poll_interval=15, timeout=7200)   # raises PyCaretRunFailed with the failing step

# or in one call
run_pipeline("PIPELINE_ID", {"min_auc": 0.85})
```

`PyCaretCredentials(base_url=..., token=...)` overrides the environment. A run waiting for a
model approval keeps `wait_for_run` polling until it is decided (or the timeout passes).
The control plane can generate a flow file: `GET /api/v1/orchestration/pipelines/{id}/export?format=prefect`.
