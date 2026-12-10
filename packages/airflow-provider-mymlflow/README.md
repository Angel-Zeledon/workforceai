# airflow-provider-mymlflow

Trigger and monitor DAG pipeline runs of a PyCaret / mymlflow.com control plane from Apache Airflow.
A thin `httpx` client: the control plane executes the steps; Airflow starts the run, waits and
reports the failing step.

```bash
pip install airflow-provider-mymlflow   # Airflow itself comes from your environment
```

Connection (type `pycaret`): Host = control plane URL, Password = bearer token (API key with
the `write` scope), Extra = `{"api_prefix": "/api/v1"}` (optional).

```python
from airflow_provider_mymlflow.operators import PyCaretRunPipelineOperator

PyCaretRunPipelineOperator(
    task_id="churn",
    workspace_id="WS", pipeline_name="churn-weekly",     # or pipeline_id="..."
    pipeline_params={"min_auc": 0.85},
    wait_for_completion=True, poll_interval=15, timeout=7200,
)
```

`PyCaretRunSensor(run_id=...)` waits for a run started by a webhook or git trigger. The control
plane can generate a ready DAG file: `GET /api/v1/orchestration/pipelines/{id}/export?format=airflow`.
