"""What a client sees through a view link: data (scoped to the client) and the overview page.

Every query starts from the client's own projects (``projects.client_id``), so a
run, trial or deployment that does not belong to one of them cannot be reached
whatever ids are asked for. Strings are cleaned and escaped like the share page.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agency import core
from pycaret_server.agency import html as brand_html
from pycaret_server.agency.core import Brand
from pycaret_server.db import (
    Client,
    Deployment,
    Experiment,
    Pipeline,
    PredictionLog,
    Project,
    Run,
    Trial,
)
from pycaret_server.sharing import page as share_page
from pycaret_server.sharing.snapshot import clean_metrics, clean_text, task_of

MAX_PROJECTS = 30
RUNS_PER_PROJECT = 3
MAX_DEPLOYMENTS = 60
WINDOW_DAYS = 30


def client_projects(db: Session, client: Client) -> list[Project]:
    """The client's projects, by name (nothing else of the workspace)."""
    return list(
        db.scalars(
            select(Project)
            .where(Project.client_id == client.id, Project.workspace_id == client.workspace_id)
            .order_by(func.lower(Project.name))
            .limit(MAX_PROJECTS)
        ).all()
    )


def run_of_client(db: Session, client: Client, run_id: str) -> tuple[Run, Experiment, Project] | None:
    """The run when it belongs to one of the client's projects, else ``None``."""
    row = db.execute(
        select(Run, Experiment, Project)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(
            Run.id == run_id,
            Project.client_id == client.id,
            Project.workspace_id == client.workspace_id,
        )
    ).first()
    return None if row is None else (row[0], row[1], row[2])


def _main_metrics(trial: Trial) -> dict[str, float]:
    return dict(list(clean_metrics(trial.metrics).items())[:2])


def overview(db: Session, client: Client) -> dict[str, Any]:
    """Projects with their latest finished runs, and the predictions of their deployments."""
    from pycaret_server.sharing.charts import ranked_trials

    projects = client_projects(db, client)
    since = datetime.now(UTC) - timedelta(days=WINDOW_DAYS)
    out_projects: list[dict[str, Any]] = []
    for p in projects:
        rows = db.execute(
            select(Run, Experiment)
            .join(Experiment, Experiment.id == Run.experiment_id)
            .where(Experiment.project_id == p.id, Run.status == "succeeded", Run.source.is_(None))
            .order_by(Run.created_at.desc())
            .limit(RUNS_PER_PROJECT)
        ).all()
        runs = []
        for run, exp in rows:
            ranked = ranked_trials(db, run.id)
            if not ranked:
                continue
            best = ranked[0]
            runs.append(
                {
                    "run_id": run.id,
                    "name": clean_text(exp.name, 80) or "",
                    "task": task_of(run, exp),
                    "date": (run.created_at.date().isoformat() if run.created_at else None),
                    "best_model": clean_text(best.name, 80) or clean_text(best.model_id, 64),
                    "best_trial_id": best.id,
                    "metrics": _main_metrics(best),
                    "models": len(ranked),
                }
            )
        out_projects.append(
            {
                "id": p.id,
                "name": clean_text(p.name, 128) or "",
                "description": clean_text(p.description, 400),
                "runs": runs,
            }
        )
    by_project = {p.id for p in projects}
    dep_project = {
        d: pid for d, pid in core.deployment_projects(db, client.workspace_id).items() if pid in by_project
    }
    deployments: list[dict[str, Any]] = []
    if dep_project:
        counts = dict(
            db.execute(
                select(PredictionLog.deployment_id, func.coalesce(func.sum(PredictionLog.n_rows), 0))
                .where(
                    PredictionLog.deployment_id.in_(list(dep_project)),
                    PredictionLog.status == "ok",
                    PredictionLog.created_at >= since,
                )
                .group_by(PredictionLog.deployment_id)
            ).all()
        )
        for dep in db.scalars(
            select(Deployment)
            .where(Deployment.id.in_(list(dep_project)))
            .order_by(Deployment.created_at.desc())
            .limit(MAX_DEPLOYMENTS)
        ).all():
            pipe = db.get(Pipeline, dep.pipeline_id) if dep.pipeline_id else None
            deployments.append(
                {
                    "project_id": dep_project[dep.id],
                    "name": clean_text(pipe.name if pipe else dep.endpoint_slug, 80) or "",
                    "status": dep.status if dep.status in ("active", "paused", "archived") else "",
                    "predictions_30d": int(counts.get(dep.id, 0)),
                    "last_prediction_at": dep.last_inference_at.isoformat()
                    if dep.last_inference_at
                    else None,
                }
            )
    return {"projects": out_projects, "deployments": deployments, "window_days": WINDOW_DAYS}


# ------------------------------------------------------------------- HTML

PORTAL_CSS = (
    ".proj{margin:0 0 18px}.proj h3{margin:0 0 2px;font-size:16px;overflow-wrap:anywhere}"
    ".proj p{margin:0 0 8px;color:var(--mute);font-size:13px}"
    "table.sm{font-size:13px}table.sm th,table.sm td{text-align:left}"
    "table.sm td.n,table.sm th.n{text-align:right}"
    "a.btn{display:inline-block;margin:0 8px 8px 0;padding:6px 12px;border:1px solid var(--line);"
    "border-radius:9px;background:var(--card);color:var(--acc);text-decoration:none;font-size:13px;font-weight:600}"
)

T: dict[str, dict[str, str]] = {
    "en": {
        "title": "{name} - results",
        "sub": "Results of the projects prepared for you. Read-only.",
        "projects": "Projects",
        "none": "No finished results yet.",
        "date": "Date",
        "experiment": "Experiment",
        "best": "Best model",
        "models": "Models",
        "open": "Open",
        "predictions": "Predictions",
        "pred_sub": "Rows predicted in the last {days} days.",
        "model": "Model",
        "status": "Status",
        "count": "Rows",
        "no_deps": "No models in use yet.",
        "valid": "Link valid until {date}",
        "back": "All results",
        "report": "Download report (PDF)",
        "gone_t": "This link is not available",
        "gone_p": "It may have expired, been turned off, or never existed.",
        "prepared": "Prepared by {agency}",
        "active": "Active",
        "paused": "Paused",
        "archived": "Archived",
    },
    "es": {
        "title": "{name} - resultados",
        "sub": "Resultados de los proyectos preparados para ti. Solo lectura.",
        "projects": "Proyectos",
        "none": "Aún no hay resultados terminados.",
        "date": "Fecha",
        "experiment": "Experimento",
        "best": "Mejor modelo",
        "models": "Modelos",
        "open": "Abrir",
        "predictions": "Predicciones",
        "pred_sub": "Filas predichas en los últimos {days} días.",
        "model": "Modelo",
        "status": "Estado",
        "count": "Filas",
        "no_deps": "Aún no hay modelos en uso.",
        "valid": "Enlace válido hasta el {date}",
        "back": "Todos los resultados",
        "report": "Descargar informe (PDF)",
        "gone_t": "Este enlace no está disponible",
        "gone_p": "Puede haber caducado, haberse desactivado o no existir.",
        "prepared": "Preparado por {agency}",
        "active": "Activo",
        "paused": "En pausa",
        "archived": "Archivado",
    },
}

esc = share_page.escape


def style_of(brand: Brand) -> str:
    return share_page.CSS + brand_html.css_extra(brand.color) + PORTAL_CSS


def csp_of(brand: Brand) -> str:
    return brand_html.csp_for(share_page.CSP, share_page.CSS_HASH, style_of(brand))


def _num(v: float) -> str:
    return share_page._num(v)  # noqa: SLF001 - the same number format as the share page


def render_gone(lang: str) -> str:
    return share_page.render_gone(lang)


def render_overview(
    data: dict[str, Any],
    *,
    brand: Brand,
    lang: str,
    token: str,
    expires_on: str,
    logo_url: str | None,
    agency_logo_url: str | None,
) -> str:
    t = T[lang]
    tasks = share_page._map(lang, "tasks")  # noqa: SLF001
    base = f"/c/{token}"
    cur = ' aria-current="true"'
    lang_links = " ".join(
        f'<a href="{base}?lang={c}"{cur if c == lang else ""}>{c.upper()}</a>'
        for c in share_page.LANGS
    )
    parts = []
    head = "".join(
        f"<th{cls}>{esc(h)}</th>"
        for cls, h in (
            ("", t["date"]),
            ("", t["experiment"]),
            ("", t["best"]),
            ("", ""),
            (' class="n"', ""),
        )
    )
    for p in data["projects"]:
        row_html = []
        for r in p["runs"]:
            metrics = ", ".join(f"{k} {_num(v)}" for k, v in r["metrics"].items())
            href = f"{base}/runs/{esc(r['run_id'])}?lang={lang}"
            row_html.append(
                f"<tr><td>{esc(r['date'] or '')}</td>"
                f'<td>{esc(r["name"])} <span class="badge">{esc(tasks.get(r["task"], ""))}</span></td>'
                f"<td>{esc(r['best_model'] or '')}</td><td>{esc(metrics)}</td>"
                f'<td class="n"><a href="{href}">{esc(t["open"])}</a></td></tr>'
            )
        if row_html:
            table = (
                f'<div class="scroll"><table class="sm"><thead><tr>{head}</tr></thead>'
                f"<tbody>{''.join(row_html)}</tbody></table></div>"
            )
        else:
            table = f'<p class="empty">{esc(t["none"])}</p>'
        desc = f"<p>{esc(p['description'])}</p>" if p["description"] else ""
        parts.append(f'<section class="proj"><h3>{esc(p["name"])}</h3>{desc}{table}</section>')
    if data["deployments"]:
        names = {p["id"]: p["name"] for p in data["projects"]}
        rows = "".join(
            f"<tr><td>{esc(names.get(d['project_id'], ''))}</td><td>{esc(d['name'])}</td>"
            f"<td>{esc(t.get(d['status'], ''))}</td>"
            f'<td class="n">{share_page._int(d["predictions_30d"], lang)}</td></tr>'  # noqa: SLF001
            for d in data["deployments"]
        )
        pred = (
            f'<h2>{esc(t["predictions"])}</h2><p class="sub">'
            f'{esc(t["pred_sub"].format(days=data["window_days"]))}</p>'
            '<div class="scroll"><table class="sm"><thead><tr>'
            f'<th>{esc(t["projects"])}</th><th>{esc(t["model"])}</th><th>{esc(t["status"])}</th>'
            f'<th class="n">{esc(t["count"])}</th></tr></thead><tbody>{rows}</tbody></table></div>'
        )
    else:
        pred = f'<h2>{esc(t["predictions"])}</h2><p class="empty">{esc(t["no_deps"])}</p>'
    projects_html = "".join(parts) or f'<p class="empty">{esc(t["none"])}</p>'
    prepared = brand_html.prepared_by(
        brand, t["prepared"].format(agency=brand.agency_name or ""), agency_logo_url
    )
    title = t["title"].format(name=brand.client_name)
    body = (
        '<main><header class="top">'
        f'{brand_html.brand_mark(brand, logo_url)}<span class="lang">{lang_links}</span></header>'
        f"<h1>{esc(brand.client_name)}</h1>"
        f'<p class="sub">{esc(t["sub"])} · {esc(t["valid"].format(date=expires_on))}</p>'
        f'<h2>{esc(t["projects"])}</h2>{projects_html}'
        f"{pred}{prepared}</main>"
    )
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow,noarchive">'
        '<meta name="referrer" content="no-referrer">'
        f"<title>{esc(title)}</title><style>{style_of(brand)}</style></head><body>{body}</body></html>"
    )
