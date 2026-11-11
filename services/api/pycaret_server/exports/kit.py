"""Deployment kit: the portable bundle plus a serving app and platform files.

Builds on :mod:`pycaret_server.exports.bundle` (composition, not a second
exporter) and adds, as *generated files inside the zip*:

- ``app.py`` -- a minimal FastAPI serving app (``/health``, ``/schema``,
  ``/predict``, plus SageMaker's ``/ping`` and ``/invocations``);
- ``Dockerfile`` / ``.dockerignore`` / ``serve``;
- ``deploy/<target>/...`` manifests and a README with copy-pasteable steps.

The serving app is never imported by the server or the engine; it exists
only in the user's kit. (The engine's old ``create_docker`` /
``create_api`` / ``deploy_model`` helpers stay on the kill list.)
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from importlib import resources
from importlib.metadata import version
from typing import TYPE_CHECKING

from pycaret_server.exports import bundle
from pycaret_server.exports.serving import templates

if TYPE_CHECKING:
    from pycaret_server.exports.common import ExportContext

KIT_TARGETS = (
    "docker",
    "aws-ecs",
    "aws-sagemaker",
    "azure-containerapps",
    "gcp-cloudrun",
    "kubernetes",
)

_TARGET_TITLES = {
    "docker": "Docker",
    "aws-ecs": "AWS ECS (Fargate)",
    "aws-sagemaker": "AWS SageMaker",
    "azure-containerapps": "Azure Container Apps",
    "gcp-cloudrun": "Google Cloud Run",
    "kubernetes": "Kubernetes",
}


def image_name(model_id: str) -> str:
    """Return a container-registry-safe lowercase name for ``model_id``."""
    name = re.sub(r"[^a-z0-9._-]+", "-", model_id.lower()).strip("-._")
    return name[:60] or "model"


def _asset(name: str) -> str:
    return (resources.files("pycaret_server.exports.serving") / name).read_text(encoding="utf-8")


def _sub(text: str, tokens: dict[str, str]) -> str:
    for key, value in tokens.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _python_minor(requirements: str) -> str:
    m = re.search(r"^# python==(\d+\.\d+)", requirements, re.M)
    return m.group(1) if m else "3.12"


def _kit_requirements(bundle_requirements: str) -> str:
    extra = [f"fastapi=={version('fastapi')}", f"uvicorn=={version('uvicorn')}"]
    return bundle_requirements.rstrip("\n") + "\n# Serving app\n" + "\n".join(extra) + "\n"


def _readme(ctx: ExportContext, target: str, tokens: dict[str, str]) -> str:
    title = _TARGET_TITLES[target]
    head = f"""# Deployment kit: `{ctx.model_id}` -> {title}

Everything in this zip is generated; nothing here contains credentials.
Placeholders like `<REGION>` are yours to fill in.

| File | Purpose |
|---|---|
| `app.py` | FastAPI serving app: `GET /health`, `GET /schema`, `POST /predict` |
| `pipeline.joblib` | The fitted model (preprocessing + estimator) |
| `input_schema.json` | The feature columns `/predict` validates against |
| `requirements.txt` | Pinned dependencies (model + serving) |
| `Dockerfile`, `.dockerignore`, `serve` | Container build (non-root, port 8080, HEALTHCHECK) |
| `deploy/{target}/` | Platform manifests for this target |
| `BUNDLE_README.md`, `predict.py`, `model.onnx` | The portable bundle (run without a server) |

## The API

`POST /predict` takes a JSON list of records (or `{{"records": [...]}}`), at
most 1000 per call (`MAX_BATCH_SIZE`), with exactly the columns in
`input_schema.json`; missing or extra columns answer 422. The response is
`{{"predictions": [...]}}` plus `probabilities` and `classes` for classifiers.

Optional monitoring: set `PYCARET_MONITOR_URL` and `PYCARET_MONITOR_KEY` to
batch prediction records to a monitoring endpoint. It is off unless both are
set and can never slow down or fail a prediction.

## Download the model as-is

The control plane also serves the raw model in other formats from
`GET /api/v1/runs/<run_id>/trials/<trial_id>/export/<format>` with
`format` = `joblib`, `pickle`, `onnx` or `bundle`.

"""
    return head + _sub(templates.README[target], tokens)


def render(ctx: ExportContext, target: str) -> bytes:
    """Return zip bytes for the deployment kit of ``target``."""
    if target not in KIT_TARGETS:
        raise ValueError(f"unknown kit target {target!r}; must be one of {KIT_TARGETS}")

    src = zipfile.ZipFile(io.BytesIO(bundle.render(ctx)))
    bundle_requirements = src.read("requirements.txt").decode("utf-8")
    tokens = {
        "MODEL_ID": ctx.model_id.replace('"', "").replace("\\", ""),
        "IMAGE_NAME": image_name(ctx.model_id),
        "PY_MINOR": _python_minor(bundle_requirements),
        "SAMPLE_JSON": json.dumps(ctx.sample_row),
    }
    if target == "aws-sagemaker":
        tokens["LAUNCH"] = 'ENTRYPOINT ["/app/serve"]'
    else:
        tokens["LAUNCH"] = 'CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]'

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in src.namelist():
            if name == "requirements.txt":
                continue
            out = "BUNDLE_README.md" if name == "README.md" else name
            zf.writestr(out, src.read(name))
        zf.writestr("requirements.txt", _kit_requirements(bundle_requirements))
        zf.writestr("README.md", _readme(ctx, target, tokens))
        zf.writestr("app.py", _sub(_asset("app.py.txt"), tokens))
        zf.writestr("Dockerfile", _sub(_asset("Dockerfile.txt"), tokens))
        zf.writestr(".dockerignore", _asset("dockerignore.txt"))
        zf.writestr("serve", _asset("serve.txt"))
        for path, body in templates.FILES[target].items():
            zf.writestr(path, _sub(body, tokens))
    return buf.getvalue()
