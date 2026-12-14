"""Model packages: framework models (trained by a job or imported) and how they are served.

  GET  /workspaces/{ws}/model-packages               list
  POST /workspaces/{ws}/model-packages/import        import an externally trained model (raw body)
  GET  /model-packages/{id}                          detail: flavor, signature, files, serving
  DELETE /model-packages/{id}                        delete (not while served / deployed / in production)
  POST /model-packages/{id}/serve | /stop            serve on a compute agent (GPU optional) / stop
  POST /model-packages/{id}/predict                  REST prediction relayed to that agent
  POST /model-packages/{id}/batch                    score a dataset on an agent (CSV out)
  GET  /model-packages/{id}/batches                  batch scoring jobs
  GET  /package-batches/{job_id}/download            the scored CSV
  POST /model-packages/{id}/server-model             ONNX only: a model the server itself serves

The server never opens a package's model files; see ``dltrain/packages.py``.
"""

from __future__ import annotations

import tempfile
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.training import _spool, _unlink
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Job, ModelPackage, get_db
from pycaret_server.dltrain import environments as envsvc
from pycaret_server.dltrain import packages as pkgsvc
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["training"])

DbDep = Annotated[Session, Depends(get_db)]


class ServeIn(BaseModel):
    agent_id: str | None = Field(default=None, max_length=64, description="Empty = any online agent that can serve.")
    gpu: bool = Field(default=False, description="Load the model on a GPU of the agent.")
    environment_id: str | None = Field(
        default=None, max_length=64,
        description="Environment the model runs in; empty = the package's own (from its job or import).",
    )


class PredictIn(BaseModel):
    rows: list[dict[str, Any]] = Field(min_length=1, description="Records to score, one object per row.")


class BatchInput(BaseModel):
    kind: Literal["dataset", "data_source"]
    id: str = Field(max_length=64)


class BatchIn(BaseModel):
    input: BatchInput
    agent_id: str | None = Field(default=None, max_length=64)


class ServerModelIn(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    input_columns: list[str] | None = Field(default=None, max_length=10_000)
    classes: list[Any] | None = Field(default=None, max_length=10_000)
    task: Literal["classification", "regression"] | None = None


def _pkg(db: Session, user: Any, package_id: str, write: bool = False) -> ModelPackage:
    p = pkgsvc.get_package(db, package_id)
    try:
        if write:
            require_workspace_writer(user, db, p.workspace_id)
        else:
            _require_access(user, db, p.workspace_id)
    except ApiError as err:
        if err.status_code == status.HTTP_404_NOT_FOUND:
            raise pkgsvc.not_found() from err
        raise
    return p


@router.get("/workspaces/{workspace_id}/model-packages")
def list_packages(workspace_id: str, user: CurrentUser, db: DbDep, limit: int = Query(200, ge=1, le=500)) -> list[dict[str, Any]]:
    """Framework models of the workspace, newest first."""
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ModelPackage).where(ModelPackage.workspace_id == workspace_id)
        .order_by(ModelPackage.created_at.desc()).limit(limit)
    ).all()
    return [pkgsvc.serialise(db, p) for p in rows]


@router.post("/workspaces/{workspace_id}/model-packages/import", status_code=status.HTTP_201_CREATED)
async def import_package(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: DbDep,
    name: str = Query(..., min_length=1, max_length=128),
    filename: str = Query(..., min_length=1, max_length=200, description="Original file name; its extension matters."),
    flavor: str | None = Query(None, max_length=32, description="Library the model was trained with."),
    signature: str | None = Query(None, max_length=16384, description="JSON {inputs, outputs}."),
    gpu: bool = False,
    register: bool = True,
    environment_id: str | None = Query(None, max_length=64, description="Environment the model is served in."),
) -> dict[str, Any]:
    """Bring a model trained elsewhere: pickle / joblib (scikit-learn), TorchScript, Keras,
    native XGBoost / LightGBM / CatBoost files, ONNX, or a zip / tar.gz of a package folder,
    a SavedModel or a Hugging Face model folder. Stored as is, never opened by the server.
    """
    s = get_settings()

    def check() -> None:
        require_workspace_writer(user, db, workspace_id)
        enforce_limit(request, "package-import", workspace_id, s.rate_limit_package_imports, 3600)
        cl = request.headers.get("content-length", "")
        if cl.isdigit() and int(cl) > s.dltrain_max_package_bytes:
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                "training_upload_too_large",
                "the file is larger than allowed",
                max=s.dltrain_max_package_bytes,
            )
        db.rollback()

    await run_in_threadpool(check)
    with tempfile.NamedTemporaryFile(dir=envsvc.spool_dir(), delete=False) as tmp:
        path = tmp.name
        size, sha = await _spool(request, tmp, s.dltrain_max_package_bytes)
    try:
        def store() -> dict[str, Any]:
            p = pkgsvc.import_model(
                db, user, workspace_id, name=name, flavor=flavor, filename=filename, tmp_path=path,
                size=size, sha=sha, signature_raw=signature, gpu=gpu, register=register,
                environment_id=environment_id,
            )
            return pkgsvc.serialise(db, p)

        return await run_in_threadpool(store)
    finally:
        _unlink(path)


@router.get("/model-packages/{package_id}")
def get_package(package_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """One package: flavor, framework, signature, files, registry version and serving state."""
    return pkgsvc.serialise(db, _pkg(db, user, package_id))


@router.delete("/model-packages/{package_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_package(package_id: str, user: CurrentUser, db: DbDep) -> None:
    """Delete a package, its file and its registry version (not while served, deployed or in production)."""
    p = _pkg(db, user, package_id, write=True)
    pkgsvc.delete(db, user, p)


@router.post("/model-packages/{package_id}/serve")
def serve_package(package_id: str, payload: ServeIn, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """Load the model on one of the workspace's compute agents and answer REST predictions."""
    p = _pkg(db, user, package_id, write=True)
    pkgsvc.serve(db, p, payload.agent_id, payload.gpu, payload.environment_id)
    db.refresh(p)
    return pkgsvc.serialise(db, p)


@router.post("/model-packages/{package_id}/stop")
def stop_package(package_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """Stop serving; pending predictions are dropped."""
    p = _pkg(db, user, package_id, write=True)
    pkgsvc.stop(db, p)
    db.refresh(p)
    return pkgsvc.serialise(db, p)


@router.post("/model-packages/{package_id}/predict")
async def predict_package(
    package_id: str, payload: PredictIn, request: Request, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    """Score rows on the agent serving this model (waits for its answer, bounded)."""
    s = get_settings()

    def check() -> str:
        p = _pkg(db, user, package_id)
        enforce_limit(request, "package-predict", p.workspace_id, s.rate_limit_package_predict, 3600)
        db.rollback()
        return p.id

    if len(payload.rows) > s.dltrain_predict_max_rows:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "package_predict_too_many_rows",
            f"send at most {s.dltrain_predict_max_rows} rows per request",
            max=s.dltrain_predict_max_rows,
        )
    pid = await run_in_threadpool(check)
    return await pkgsvc.predict(pid, payload.rows)


@router.post("/model-packages/{package_id}/batch", status_code=status.HTTP_202_ACCEPTED)
def batch_package(package_id: str, payload: BatchIn, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """Score a dataset with this model on a compute agent; the CSV comes back as a download."""
    p = _pkg(db, user, package_id, write=True)
    enforce_limit(request, "package-batch", p.workspace_id, 60, 3600)
    job = pkgsvc.start_batch(db, p, payload.input.model_dump(), payload.agent_id)
    return {"job_id": job.id, "status": job.status}


@router.get("/model-packages/{package_id}/batches")
def list_batches(package_id: str, user: CurrentUser, db: DbDep) -> list[dict[str, Any]]:
    """Batch scoring jobs of this model, newest first."""
    return pkgsvc.batches(db, _pkg(db, user, package_id))


@router.get("/package-batches/{job_id}/download")
def download_batch(job_id: str, user: CurrentUser, db: DbDep) -> StreamingResponse:
    """The scored CSV of a finished batch job."""
    job = db.get(Job, job_id)
    if job is None or job.kind != pkgsvc.BATCH_KIND:
        raise ApiError(status.HTTP_404_NOT_FOUND, "package_batch_not_found", "batch scoring job not found")
    _pkg(db, user, str((job.payload or {}).get("package_id") or ""))
    art = pkgsvc.batch_output(db, job)
    if job.status != "succeeded" or art is None:
        raise ApiError(status.HTTP_409_CONFLICT, "package_batch_not_ready", "the scored file is not ready")
    from pycaret_server.storage import get_object_store

    fp = get_object_store().open(art.stored_path)

    def gen():
        try:
            while chunk := fp.read(1 << 20):
                yield chunk
        finally:
            fp.close()

    return StreamingResponse(
        gen(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="scores-{job.id[:8]}.csv"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/model-packages/{package_id}/server-model", status_code=status.HTTP_201_CREATED)
def server_model(package_id: str, payload: ServerModelIn, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """ONNX packages only: build a model the server serves itself (deploy it like any other)."""
    p = _pkg(db, user, package_id, write=True)
    pipe = pkgsvc.make_server_model(db, user, p, payload.model_dump())
    from pycaret_server.api.deployments import _serialise_pipeline

    return _serialise_pipeline(pipe, db)


__all__ = ["router"]


class FromRunIn(BaseModel):
    name: str = Field(min_length=1, max_length=128, description="Name of the registered model.")
    path: str = Field(default="model", max_length=512, description="Folder of the run's files that holds MLmodel.")
    environment_id: str | None = Field(default=None, max_length=64)
    register: bool = True


@router.post(
    "/tracking/runs/{run_id}/model-package",
    status_code=status.HTTP_201_CREATED,
    summary="Make a model logged in the MLflow format servable",
)
def package_from_run(run_id: str, payload: FromRunIn, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """Zip the run's model folder (its ``MLmodel`` file is read by our own reader) into a model package.

    sklearn, xgboost, lightgbm, catboost and onnx flavors; a custom Python model is refused. The result
    is served on a compute agent like any imported model.
    """
    from pycaret_server.tracking import mlflow_models
    from pycaret_server.tracking import service as tsvc

    _run, _tr, ws = tsvc.code_run(db, user, run_id, "editor")
    require_workspace_writer(user, db, ws)
    files = [(f.name, f.uri, int(f.size_bytes)) for f in tsvc.files_of(db, run_id)]
    p = mlflow_models.package_from_files(
        db, user, ws, files, payload.path.strip("/"), name=payload.name,
        environment_id=payload.environment_id, register=payload.register,
    )
    return pkgsvc.serialise(db, p)


@router.post(
    "/tracking/models/{model_id}/model-package",
    status_code=status.HTTP_201_CREATED,
    summary="Make a logged model (MLflow format) servable",
)
def package_from_logged_model(model_id: str, payload: FromRunIn, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    """Same as the run variant, for a logged model whose files hold ``MLmodel`` at their root."""
    from pycaret_server.tracking import mlflow_models
    from pycaret_server.tracking import service as tsvc

    m = tsvc.logged_model(db, user, model_id, "editor")
    require_workspace_writer(user, db, m.workspace_id)
    files = [(f.name, f.uri, int(f.size_bytes)) for f in tsvc.model_files(db, model_id)]
    p = mlflow_models.package_from_files(
        db, user, m.workspace_id, files, payload.path.strip("/") if payload.path != "model" else "",
        name=payload.name, environment_id=payload.environment_id, register=payload.register,
    )
    return pkgsvc.serialise(db, p)
