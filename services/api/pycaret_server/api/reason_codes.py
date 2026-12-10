"""Adverse-action reason codes of a deployment.

  GET    /deployments/{id}/reason-codes           the table and settings (or a suggested draft)
  PUT    /deployments/{id}/reason-codes           save them (workspace writers)
  DELETE /deployments/{id}/reason-codes           forget them
  POST   /deployments/{id}/reason-codes/suggest   a deterministic draft table from the input names
  POST   /deployments/{id}/reason-codes/preview   explain sample rows with the (possibly unsaved) table
  POST   /deployments/{id}/reason-codes/check     stability of the reasons on the model's holdout
  POST   /deployments/{id}/reason-codes/notice    a printable notice of reasons (HTML, en or es)

With reason codes on, every output of the deployment (online predictions, batch files, scheduled
lists) gives the top N reasons for each adverse decision. The method and baseline are part of
the answer; nothing here is decided by an LLM.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, DeploymentReasonCodes, Trial, get_db
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.reasoncodes import notice as notice_mod
from pycaret_server.reasoncodes import select as sel
from pycaret_server.reasoncodes import service as svc
from pycaret_server.reasoncodes import stability as stab
from pycaret_server.reasoncodes import table as tbl

router = APIRouter(tags=["reason-codes"])

DB = Annotated[Session, Depends(get_db)]


class EntryIn(BaseModel):
    """One reason code: the model inputs it covers and the text a person reads."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=16, description="Short code shown next to the text, e.g. `R03`.")
    features: list[str] = Field(
        max_length=tbl.MAX_FEATURES_PER_ENTRY,
        description="Model inputs this reason covers. An input is in at most one code.",
    )
    allowed: bool = Field(
        True,
        description="False = not allowed as a reason (a protected input or a proxy): it is never returned.",
    )
    text: dict[str, str] = Field(
        default_factory=dict, description="The reason in `en` and `es` (both needed when allowed)."
    )
    note: str | None = Field(None, max_length=tbl.MAX_NOTE)
    generic: bool = Field(False, description="True while the text is an unreviewed suggestion.")


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adverse_decision: Literal["yes", "no"] | None = Field(
        None,
        description="Which answer of the deployment's yes/no rule is the adverse one (default `yes`).",
    )
    top_n: int | None = Field(None, ge=1, le=tbl.TOP_N_MAX)
    method: Literal["shapley", "occlusion", "points_below_max"] | None = None
    baseline: Literal["approved", "all"] | None = None
    language: Literal["en", "es"] | None = Field(None, description="Language of `text` in outputs.")
    min_contribution: float | None = Field(None, ge=0, le=0.5)
    dominant_share: float | None = Field(None, ge=0.3, le=1.0)


class ReasonCodesIn(SettingsIn):
    """Body of ``PUT``."""

    enabled: bool = Field(
        False, description="Add reasons to every output. Needs the yes/no decision on."
    )
    entries: list[EntryIn] = Field(max_length=tbl.MAX_ENTRIES)


class PreviewIn(SettingsIn):
    """Body of ``POST .../preview``: sent rows, or a holdout sample; the table may be unsaved."""

    rows: list[dict[str, Any]] | None = Field(None, description="Rows to explain (at most 25).")
    sample: int | None = Field(
        None, ge=1, le=200, description="Without `rows`: this many holdout rows."
    )
    entries: list[EntryIn] | None = Field(None, description="Try a table without saving it.")


class CheckIn(SettingsIn):
    model_config = ConfigDict(extra="forbid")

    entries: list[EntryIn] | None = None


class NoticeIn(BaseModel):
    """Body of ``POST .../notice``. Nothing here is stored or written to the audit log."""

    model_config = ConfigDict(extra="forbid")

    language: Literal["en", "es"]
    kind: Literal["denial", "hold"] = "denial"
    codes: list[str] | None = Field(
        None, max_length=tbl.TOP_N_MAX, description="Codes from a prediction."
    )
    row: dict[str, Any] | None = Field(
        None, description="Or the inputs: they are scored and explained now."
    )
    organization: str | None = None
    applicant_name: str | None = None
    reference: str | None = None
    decision_date: str | None = Field(None, description="YYYY-MM-DD; today when empty.")
    contact: str | None = None
    footer_text: str | None = Field(None, description="Wording your regulator or counsel requires.")


# ---------------------------------------------------------------------------- helpers


def _deployment(
    request: Request, db: Session, user: Any, deployment_id: str, *, write: bool
) -> Deployment:
    from pycaret_server.api.deployments import _get_internal_deployment, _key_workspace_mismatch

    d = _get_internal_deployment(db, deployment_id)
    if write:
        require_workspace_writer(user, db, d.workspace_id)
    else:
        _require_access(user, db, d.workspace_id)
    if _key_workspace_mismatch(request, db, d.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_api_key_is_bound_to_another",
            "this API key is bound to another workspace",
        )
    return d


def _limit(request: Request, user: Any, *, heavy: bool) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "reasoncodes-check" if heavy else "reasoncodes",
        str(user.id),
        s.rate_limit_reasoncodes_check if heavy else s.rate_limit_reasoncodes,
        s.rate_limit_reasoncodes_window_seconds,
    )


def _importance(db: Session, d: Deployment) -> dict[str, float]:
    trial = db.get(Trial, d.trial_id) if d.trial_id else None
    imp = (trial.explain or {}).get("importance") if trial is not None else None
    out: dict[str, float] = {}
    if isinstance(imp, list):
        for r in imp:
            if isinstance(r, dict) and r.get("column") is not None:
                try:
                    out[str(r["column"])] = float(r.get("mean") or 0.0)
                except (TypeError, ValueError):
                    continue
    return out


def _features(db: Session, d: Deployment) -> tuple[list[str], dict[str, Any] | None]:
    """Inputs of the model, or ``([], error)`` when they cannot be read."""
    try:
        return svc.model_features(db, d), None
    except ApiError as exc:
        return [], {"code": exc.code, "message": str(exc.detail), "params": dict(exc.params)}
    except Exception as exc:  # noqa: BLE001
        return [], {"code": "reasoncodes_no_reference", "message": str(exc)[:200], "params": {}}


def _cfg_from(base: dict[str, Any], body: SettingsIn) -> dict[str, Any]:
    cfg = dict(base)
    for key in (
        "adverse_decision",
        "top_n",
        "method",
        "baseline",
        "language",
        "min_contribution",
        "dominant_share",
    ):
        v = getattr(body, key)
        if v is not None:
            cfg[key] = v
    return cfg


def _entries(items: list[EntryIn], features: list[str] | None) -> list[dict[str, Any]]:
    return tbl.normalize_entries([e.model_dump() for e in items], features or None)


def _json(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (str, int)):
        return v
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return str(v)[:200]


def _conform(ctx: Any, rows: list[dict[str, Any]]) -> pd.DataFrame:
    """The rows as model inputs; a missing column is the caller's 422 (same code as predict)."""
    from pycaret.core.errors import PredictSchemaError

    from pycaret_server.serving import conform_input

    try:
        return conform_input(ctx.pipe, pd.DataFrame.from_records(rows)).reset_index(drop=True)
    except PredictSchemaError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc


def _working_cfg(
    db: Session,
    d: Deployment,
    body: SettingsIn,
    entries_in: list[EntryIn] | None,
    features: list[str],
) -> dict[str, Any]:
    """The saved config (or defaults) with the request's settings and unsaved table laid over it."""
    row = svc.load(db, d.id)
    if row is not None:
        base = svc.cfg_of(row)
    else:
        base = svc.default_cfg(tbl.suggest_entries(features, _importance(db, d)))
    cfg = _cfg_from(base, body)
    if entries_in is not None:
        cfg["entries"] = _entries(entries_in, features)
    return cfg


def _read(db: Session, d: Deployment) -> dict[str, Any]:
    from pycaret_server.api.decision import active_rule

    row = svc.load(db, d.id)
    features, features_error = _features(db, d)
    imp = _importance(db, d)
    if row is not None:
        cfg = svc.cfg_of(row)
    else:
        cfg = svc.default_cfg(tbl.suggest_entries(features, imp))
    rule = active_rule(d)
    return {
        "saved": row is not None,
        "deployment_id": d.id,
        **{
            k: cfg[k]
            for k in (
                "enabled",
                "adverse_decision",
                "top_n",
                "method",
                "baseline",
                "language",
                "min_contribution",
                "dominant_share",
                "entries",
            )
        },
        "table_version": cfg["version"],
        "features": features,
        "features_error": features_error,
        "importance": imp,
        "warnings": tbl.table_warnings(cfg["entries"], features, imp) if features else [],
        "decision_rule": (
            {"positive_class": rule["positive_class"], "threshold": rule["threshold"]}
            if rule
            else None
        ),
        "last_check": row.last_check if row is not None else None,
        "last_check_at": row.last_check_at.isoformat()
        if row is not None and row.last_check_at
        else None,
        "updated_at": row.updated_at.isoformat() if row is not None and row.updated_at else None,
        "methods": {
            "shapley": "Sampled Shapley values against the baseline population",
            "occlusion": "One input at a time replaced by baseline values",
            "points_below_max": "Distance of each input from its best baseline value",
        },
    }


# ---------------------------------------------------------------------------- routes


@router.get(
    "/deployments/{deployment_id}/reason-codes",
    summary="Reason code table of a deployment",
)
def get_reason_codes(
    deployment_id: str, request: Request, user: CurrentUser, db: DB
) -> dict[str, Any]:
    """The saved table and settings, or (`saved: false`) a suggested draft built from the model's input names.

    Also the model's inputs, the warnings a reviewer should look at (inputs not allowed as reasons that
    the model uses, inputs with no code, unreviewed generic texts) and the last stability check.
    """
    d = _deployment(request, db, user, deployment_id, write=False)
    return _read(db, d)


@router.put("/deployments/{deployment_id}/reason-codes", summary="Save the reason code table")
def put_reason_codes(
    deployment_id: str, body: ReasonCodesIn, request: Request, user: CurrentUser, db: DB
) -> dict[str, Any]:
    """Save the table and settings. Turning it on needs the deployment's yes/no decision to be on.

    The table version goes up when anything but `enabled` changes, so an outcome can be tied to the
    table that produced it. Writers of the workspace only.
    """
    from pycaret_server.api.decision import active_rule

    d = _deployment(request, db, user, deployment_id, write=True)
    features, _err = _features(db, d)
    entries = _entries(body.entries, features or None)
    if body.enabled and active_rule(d) is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "reasoncodes_needs_decision_rule",
            "reason codes need the deployment's yes/no decision turned on first",
        )
    if body.enabled and not any(e["allowed"] for e in entries):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_bad_table",
            "the reason code table is not valid: at least one code must be allowed",
            detail="at least one code must be allowed",
        )
    settings = tbl.clean_settings(
        {"min_contribution": body.min_contribution, "dominant_share": body.dominant_share}
    )
    row = svc.load(db, d.id)
    new = {
        "adverse_decision": body.adverse_decision or "yes",
        "top_n": body.top_n or tbl.TOP_N_DEFAULT,
        "method": body.method or "shapley",
        "baseline": body.baseline or "approved",
        "language": body.language or "en",
        "settings": settings,
        "entries": entries,
    }
    if row is None:
        row = DeploymentReasonCodes(deployment_id=d.id, workspace_id=d.workspace_id, version=1)
        db.add(row)
    else:
        before = (
            row.adverse_decision,
            row.top_n,
            row.method,
            row.baseline,
            row.language,
            row.settings,
            row.entries,
        )
        after = tuple(
            new[k]
            for k in (
                "adverse_decision",
                "top_n",
                "method",
                "baseline",
                "language",
                "settings",
                "entries",
            )
        )
        if before != after:
            row.version = int(row.version or 1) + 1
    row.enabled = bool(body.enabled)
    for k, v in new.items():
        setattr(row, k, v)
    row.reference = None
    row.updated_by = getattr(user, "id", None)
    audit.record_event(
        db,
        "reasoncodes.save",
        request=request,
        user_id=getattr(user, "id", None),
        workspace_id=d.workspace_id,
        target_type="deployment",
        target_id=d.id,
        payload={
            "enabled": row.enabled,
            "table_version": row.version,
            "codes": len(entries),
            "method": row.method,
            "top_n": row.top_n,
        },
    )
    db.commit()
    svc.clear_cache()
    return _read(db, d)


@router.delete(
    "/deployments/{deployment_id}/reason-codes",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Forget the reason code table",
)
def delete_reason_codes(
    deployment_id: str, request: Request, user: CurrentUser, db: DB
) -> Response:
    """Delete the table; outputs stop carrying reasons."""
    d = _deployment(request, db, user, deployment_id, write=True)
    row = svc.load(db, d.id)
    if row is not None:
        db.delete(row)
        audit.record_event(
            db,
            "reasoncodes.delete",
            request=request,
            user_id=getattr(user, "id", None),
            workspace_id=d.workspace_id,
            target_type="deployment",
            target_id=d.id,
        )
        db.commit()
        svc.clear_cache()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/deployments/{deployment_id}/reason-codes/suggest", summary="Suggest a reason code table"
)
def suggest_reason_codes(
    deployment_id: str, request: Request, user: CurrentUser, db: DB
) -> dict[str, Any]:
    """A draft table generated from the input names (a fixed keyword list, English and Spanish).

    Deterministic and not saved. Inputs that look like a protected characteristic or a proxy for
    one come back as not allowed. Texts with `generic: true` need a person to rewrite them.
    """
    d = _deployment(request, db, user, deployment_id, write=False)
    features, err = _features(db, d)
    if err is not None and not features:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_no_reference",
            "the model's inputs could not be read",
            why=err["message"][:200],
        )
    imp = _importance(db, d)
    entries = tbl.suggest_entries(features, imp)
    return {
        "entries": entries,
        "warnings": tbl.table_warnings(entries, features, imp),
        "advisory": False,
    }


@router.post(
    "/deployments/{deployment_id}/reason-codes/preview", summary="Preview reasons on sample rows"
)
def preview_reason_codes(
    deployment_id: str, body: PreviewIn, request: Request, user: CurrentUser, db: DB
) -> dict[str, Any]:
    """Explain up to 25 rows (the ones you send, or a holdout sample, denials first).

    Nothing is saved or logged. Shows, for each denied row, the reasons that would be given and the inputs
    that pushed hardest toward the denial, with why one was left out (`not_allowed`, `unmapped`). Rows
    you send are not stored and not written to the audit log. Needs the yes/no decision on.
    """
    d = _deployment(request, db, user, deployment_id, write=False)
    _limit(request, user, heavy=False)
    cap = get_settings().reasoncodes_preview_rows
    features, _err = _features(db, d)
    cfg = _working_cfg(db, d, body, body.entries, features)
    ctx = svc.build_ctx(db, d, cfg)
    budget = svc.new_budget()
    if body.rows is not None:
        if len(body.rows) > cap:
            raise ApiError(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                "reasoncodes_too_many_rows",
                f"a preview takes at most {cap} rows",
                max=cap,
            )
        if not body.rows:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "reasoncodes_too_many_rows",
                "a preview takes at most 0 rows",
                max=0,
            )
        from pycaret_server.reasoncodes.engine import adverse_score

        X = _conform(ctx, body.rows)

        p_pos = adverse_score(ctx.pipe, X, ctx.positive, "yes")
        source = "sent"
    else:
        n = min(body.sample or 10, cap)
        yes = ctx.p_pos >= ctx.threshold
        adv = yes if cfg["adverse_decision"] == "yes" else ~yes
        order = np.concatenate([np.flatnonzero(adv), np.flatnonzero(~adv)])[:n]
        X = ctx.holdout.iloc[order].reset_index(drop=True)
        p_pos = ctx.p_pos[order]
        source = "holdout"
    yes = p_pos >= ctx.threshold
    adverse_rows = yes if cfg["adverse_decision"] == "yes" else ~yes
    idx = np.flatnonzero(adverse_rows)
    reasons: list[list[dict[str, Any]]] = []
    contrib = np.zeros((0, len(ctx.features)))
    if len(idx):
        reasons, contrib, _f = svc.explain_frame(ctx, X.iloc[idx], cfg, budget)
    out_rows = []
    k = 0
    for i in range(len(X)):
        values = {f: _json(X.iloc[i][f]) for f in ctx.features}
        item: dict[str, Any] = {
            "index": i,
            "values": values,
            "score": round(float(p_pos[i]), 4),
            "decision": "yes" if yes[i] else "no",
            "adverse": bool(adverse_rows[i]),
            "reasons": [],
            "top_inputs": [],
        }
        if adverse_rows[i]:
            item["reasons"] = reasons[k]
            item["top_inputs"] = sel.top_features(contrib[k], values, ctx.features, cfg["entries"])
            k += 1
        out_rows.append(item)
    return {
        "source": source,
        "rule": svc.rule_info(cfg, ctx),
        "baseline": ctx.ref.info,
        "positive_class": ctx.positive,
        "threshold": ctx.threshold,
        "evaluations": budget.used,
        "rows": out_rows,
    }


@router.post(
    "/deployments/{deployment_id}/reason-codes/check",
    summary="Check how informative and stable the reasons are",
)
def check_reason_codes(
    deployment_id: str, body: CheckIn, request: Request, user: CurrentUser, db: DB
) -> dict[str, Any]:
    """Run the table on the model's holdout: how often each reason appears among denials, whether one
    reason covers more than `dominant_share` of them (so it tells nothing), denials with no reason, and
    whether near-identical rows (numeric inputs moved by up to 1% of their spread) get the same reasons.

    Stored with the saved table when you did not send a different one. Writers only (it is the evidence you keep).
    """
    d = _deployment(request, db, user, deployment_id, write=True)
    _limit(request, user, heavy=True)
    features, _err = _features(db, d)
    cfg = _working_cfg(db, d, body, body.entries, features)
    ctx = svc.build_ctx(db, d, cfg)
    report = stab.run_check(ctx, cfg, svc.new_budget(), features=features)
    report["checked_at"] = datetime.now(UTC).isoformat()
    row = svc.load(db, d.id)
    unchanged = body.entries is None and all(
        getattr(body, k) is None for k in SettingsIn.model_fields
    )
    if row is not None and unchanged:
        row.last_check = report
        row.last_check_at = datetime.now(UTC)
        row.reference = ctx.ref.info
        db.commit()
    return report


@router.post(
    "/deployments/{deployment_id}/reason-codes/notice",
    summary="A printable notice of reasons",
    responses={200: {"content": {"text/html": {}}, "description": "The notice as an HTML page."}},
)
def reason_codes_notice(
    deployment_id: str, body: NoticeIn, request: Request, user: CurrentUser, db: DB
) -> Response:
    """The notice for one person, in English or Spanish, as a self-contained HTML page (print it or
    save it as PDF from the browser).

    Give either `codes` (from a prediction) or `row` (the inputs, scored and explained now; they must be
    an adverse case). The person's name, reference and date are only used to fill the page: they are
    not stored and not written to the audit log. The wording makes no legal claim; add what your
    regulator requires in `footer_text`.
    """
    d = _deployment(request, db, user, deployment_id, write=False)
    _limit(request, user, heavy=False)
    if (body.codes is None) == (body.row is None):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_notice_bad_input",
            "the notice input 'codes' is not valid: send either codes or row",
            field="codes",
        )
    row = svc.load(db, d.id)
    if row is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "reasoncodes_not_configured",
            "this deployment has no reason code table yet",
        )
    cfg = svc.cfg_of(row)
    by_code = {e["code"]: e for e in cfg["entries"]}
    picked: list[dict[str, Any]] = []
    if body.codes is not None:
        for c in body.codes:
            e = by_code.get(c)
            if e is None or not e.get("allowed", True):
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "reasoncodes_unknown_code",
                    f"{c!r} is not an allowed reason code of this deployment",
                    code_=c,
                )
            picked.append({"code": c, "text": e["text"].get(body.language, "")})
    else:
        from pycaret_server.reasoncodes.engine import adverse_score

        ctx = svc.build_ctx(db, d, cfg)
        X = _conform(ctx, [body.row])
        p = float(adverse_score(ctx.pipe, X, ctx.positive, "yes")[0])
        is_yes = p >= ctx.threshold
        if is_yes != (cfg["adverse_decision"] == "yes"):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "reasoncodes_not_adverse",
                "this row is not an adverse decision, so there are no reasons to give",
            )
        reasons, _c, _f = svc.explain_frame(ctx, X, cfg)
        picked = [
            {"code": r["code"], "text": r["text_en"] if body.language == "en" else r["text_es"]}
            for r in reasons[0]
        ]
    html = notice_mod.render(
        language=body.language,
        kind=body.kind,
        reasons=picked,
        organization=notice_mod.clean("organization", body.organization),
        applicant_name=notice_mod.clean("applicant_name", body.applicant_name),
        reference=notice_mod.clean("reference", body.reference),
        decision_date=notice_mod.clean_date(body.decision_date),
        contact=notice_mod.clean("contact", body.contact),
        footer_text=notice_mod.clean("footer_text", body.footer_text),
    )
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
