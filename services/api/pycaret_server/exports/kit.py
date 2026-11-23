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
from importlib.metadata import PackageNotFoundError, version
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
    """Return a resource name safe on every target platform.

    Strictly ``[a-z0-9-]``, starting and ending alphanumeric, at most 28
    characters: Azure Container Apps limits app names to 32 and the kit adds
    ``-env``; Kubernetes, SageMaker and Cloud Run accept this DNS-1123 subset.
    """
    name = re.sub(r"[^a-z0-9]+", "-", model_id.lower()).strip("-")[:28].strip("-")
    return name or "model"


def _display_id(model_id: str) -> str:
    """``model_id`` reduced to characters that cannot break a docstring,
    a Markdown heading or a code span."""
    return re.sub(r"[^A-Za-z0-9 ._-]", "_", model_id)[:80] or "model"


def _asset(name: str) -> str:
    return (resources.files("pycaret_server.exports.serving") / name).read_text(encoding="utf-8")


def _sub(text: str, tokens: dict[str, str]) -> str:
    for key, value in tokens.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _python_minor(requirements: str) -> str:
    m = re.search(r"^# python==(\d+\.\d+)", requirements, re.M)
    return m.group(1) if m else "3.12"


def _pin(dist: str) -> str:
    try:
        return f"{dist}=={version(dist)}"
    except PackageNotFoundError:  # pragma: no cover - server always has both
        return dist


def _kit_requirements(bundle_requirements: str) -> str:
    extra = [_pin("fastapi"), _pin("uvicorn")]
    return bundle_requirements.rstrip("\n") + "\n# Serving app\n" + "\n".join(extra) + "\n"


def _readme(ctx: ExportContext, target: str, tokens: dict[str, str]) -> str:
    title = _TARGET_TITLES[target]
    head = f"""# Deployment kit: `{tokens["MODEL_ID"]}` -> {title}

Everything in this zip is generated; nothing here contains credentials.
Placeholders like `<REGION>` are yours to fill in.

**Only load or deploy kits and models you trust.** `pipeline.joblib` is a
pickle: loading it executes code, so a tampered model or kit can run anything
inside your container.

## Security

The serving app has **no authentication** and no TLS. Do not expose it to the
internet directly. Put it behind something that authenticates callers: an
Application Load Balancer or API Gateway (AWS), Front Door / API Management
(Azure), IAP or IAM (Google Cloud), or a private ingress (Kubernetes). The
manifests in `deploy/` default to private exposure where the platform allows.
Requests are capped at 5 MB (`MAX_BODY_BYTES`) and 1000 rows (`MAX_BATCH_SIZE`).
`GET /schema` returns column names and dtypes only. Errors never include
exception text; details go to the server logs.

| File | Purpose |
|---|---|
| `app.py` | FastAPI serving app: `GET /health`, `GET /schema`, `POST /predict` |
| `pipeline.joblib` | The fitted model (preprocessing + estimator) |
| `input_schema.json` | The feature columns `/predict` validates against (also holds one sample row; never served) |
| `sample.json` | One example request body for `curl` |
| `requirements.txt` | Pinned dependencies (model + serving) |
| `Dockerfile`, `.dockerignore`, `serve` | Container build (non-root, port 8080, HEALTHCHECK) |
| `deploy/{target}/` | Platform manifests for this target |
| `BUNDLE_README.md`, `predict.py`, `model.onnx` | The portable bundle (run without a server) |

## The API

`POST /predict` takes a JSON list of records (or `{{"records": [...]}}`), at
most 1000 per call (`MAX_BATCH_SIZE`), with exactly the columns in
`input_schema.json`; missing or extra columns answer 422 (the hosted control-plane endpoint is more
lenient: it drops extra columns and lists them in `ignored_columns`). The response is
`{{"predictions": [...]}}` plus `probabilities` and `classes` for classifiers.

Optional monitoring: set `MLFLOW_MONITOR_URL` and `MLFLOW_MONITOR_KEY` to
batch prediction records to an http(s) monitoring endpoint. It is off unless
both are set and can never slow down or fail a prediction. `PORT` changes the
listen port (default 8080); `MLFLOW_KIT_DIR` overrides where the app looks for
`pipeline.joblib` and `input_schema.json`.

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
    safe_tag = re.sub(r"[^a-z0-9]", "", ctx.trial_id.lower())[:12] or "1"
    tokens = {
        "MODEL_ID": _display_id(ctx.model_id),
        "MODEL_TITLE_JSON": json.dumps(f"{_display_id(ctx.model_id)} model server"),
        "IMAGE_NAME": image_name(ctx.model_id),
        "IMAGE_TAG": f"v-{safe_tag}",
        "PY_MINOR": _python_minor(bundle_requirements),
        "SAMPLE_JSON": json.dumps(ctx.sample_row),
    }
    if target == "aws-sagemaker":
        tokens["LAUNCH"] = 'ENTRYPOINT ["/app/serve"]'
    else:
        tokens["LAUNCH"] = 'CMD ["/app/serve"]'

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
        zf.writestr("sample.json", json.dumps([ctx.sample_row], indent=2) + "\n")
        for path, body in templates.FILES[target].items():
            zf.writestr(path, _sub(body, tokens))
    return buf.getvalue()
