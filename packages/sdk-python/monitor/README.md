# pycaret-monitor

Monitor a model deployed on your own platform (AWS, Azure, GCP, Kubernetes,
Docker, ...) from PyCaret Studio. Dependency-light: only `httpx`.

1. In Studio, register an **external deployment** for a trial. You get a
   `monitor_url` (`https://<studio>/api/v1/external-deployments/<id>/predictions`)
   and an ingestion key (`pcm_...`, shown once).
2. Set `PYCARET_MONITOR_URL` and `PYCARET_MONITOR_KEY` in your serving
   environment, or pass them to `Monitor(...)`.

```python
from pycaret_monitor import Monitor

monitor = Monitor("https://studio.example.com/api/v1/external-deployments/<id>/predictions",
                  "pcm_...", batch_size=100, flush_interval=5.0)

def predict(row: dict):
    pred = model.predict(row)
    monitor.log(row, pred, probabilities=None, request_id="order-123")  # never raises
    return pred

monitor.log_actual("order-123", actual=1)   # ground truth, later
monitor.close()                             # also flushed at exit / via `with Monitor(...)`
```

Guarantees: `log` only appends to a bounded in-memory queue (oldest records
are dropped, with a warning, on overflow); a background thread batches and
retries with exponential backoff (honouring `Retry-After`); nothing raises
into your predict path. Feature names must match the trial's input columns;
the server rejects mismatches per record and logs a warning here.

`pycaret_monitor.from_env()` returns a `Monitor` built from the environment
variables, or `None` when they are unset.
