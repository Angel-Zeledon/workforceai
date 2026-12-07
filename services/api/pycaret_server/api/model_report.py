"""Plain-language PDF report of one trained model ("explain it to my boss")."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from pycaret_server.agency.core import project_of_run
from pycaret_server.agency.pdfbrand import white_label_for_project
from pycaret_server.api.runs import _trial_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.model_report import facts as report_facts
from pycaret_server.model_report.text import build
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["runs"])

MAX_REPORT_BYTES = 2_000_000


@router.get(
    "/runs/{run_id}/trials/{trial_id}/report.pdf",
    responses={200: {"content": {"application/pdf": {}}}},
)
def trial_report_pdf(
    run_id: str,
    trial_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    lang: Annotated[str, Query(pattern="^(es|en)$")] = "es",
) -> Response:
    """A 2-3 page PDF explaining the model to a non-technical decision maker.

    Same access as viewing the trial. Built from stored data with fixed
    templates (no LLM); a part without data is left out and listed at the end.
    """
    settings = get_settings()
    enforce_limit(
        request,
        "model-report",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_model_report,
        settings.rate_limit_model_report_window_seconds,
    )
    run, trial = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    if trial.status != "succeeded":
        raise ApiError(
            409,
            "trial_not_finished_no_report",
            "the model has not finished training, so there is no report yet",
        )
    facts = report_facts.gather(run, trial, db, timeout=settings.model_report_timeout_seconds)
    # Agency mode: a client's project gets the client's colour and logo (Team plan).
    white_label = white_label_for_project(db, project_of_run(db, run.id))
    db.close()
    pdf = build(facts, lang, settings.app_name, white_label).render()
    if len(pdf) > MAX_REPORT_BYTES:
        raise ApiError(413, "report_too_large", "the report is too large")
    stem = "".join(c if c.isalnum() or c in "-_" else "_" for c in trial.model_id) or "model"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{stem}_report_{lang}.pdf"'},
    )
