"""Responsible AI scorecard PDF (en / es), rendered from :func:`rai.service.scorecard_facts`.

Fixed templates, no LLM. Every number comes from the facts; a part with no data is listed under
"Not assessed". Only Windows-1252 characters (the PDF font).
"""

from __future__ import annotations

from typing import Any

from pycaret_server.model_report.pdfdoc import Document
from pycaret_server.rai.error_analysis import condition_text

T: dict[str, dict[str, str]] = {
    "en": {
        "title": "Responsible AI scorecard",
        "sub": "{name} - predicts {target} ({task}). Generated {date}.",
        "footer": "Computed from the model's holdout rows and stored analyses. Not legal advice.",
        "page": "Page",
        "h_perf": "Performance",
        "perf_intro": "Measured again on {rows} holdout rows the model did not see in training.",
        "h_fair": "Fairness",
        "fair_none": "No fairness check has been run for this model yet.",
        "fair_status": "Overall: {status} ({source}).",
        "fair_attr": "{col}: {overall}",
        "h_expl": "What drives the predictions",
        "expl_intro": "Average absolute contribution of each input ({method}, {rows} rows).",
        "h_err": "Where the model fails most",
        "err_intro": "Overall error rate {rate} on {rows} rows ({definition}). Worst groups:",
        "err_row": "{conds}: {n} rows, error rate {rate} ({cov} of all errors)",
        "err_skip": "The error analysis could not run on this model's holdout.",
        "def_mis": "wrong class",
        "def_abs": "absolute error above {thr}",
        "h_bal": "Data balance",
        "bal_classes": "Target classes: {classes}.",
        "bal_flag": "Check {col}: groups are small or their outcome rates differ a lot.",
        "bal_ok": "No protected-looking column shows a small group or a large rate gap.",
        "h_mon": "Production monitoring",
        "mon_row": "{slug}: last {gran} window {metrics}; open alerts: {alerts}.",
        "h_te": "Treatment effect",
        "te_note": "The training data has columns that look like an action someone received ({cols}). "
        "The effect of that action per person can be estimated on the run's Uplift page; "
        "this scorecard makes no causal claim.",
        "h_na": "Not assessed",
        "na_fairness": "Fairness (run the fairness check on the model page).",
        "na_explanations": "Explanations (could not be computed within the limits).",
        "na_monitoring": "Production monitoring (the model is not deployed or has no windows yet).",
    },
    "es": {
        "title": "Ficha de IA responsable",
        "sub": "{name} - predice {target} ({task}). Generada el {date}.",
        "footer": "Calculada con las filas de prueba del modelo y los análisis guardados. No es asesoramiento legal.",
        "page": "Página",
        "h_perf": "Rendimiento",
        "perf_intro": "Medido de nuevo en {rows} filas de prueba que el modelo no vio al entrenar.",
        "h_fair": "Equidad",
        "fair_none": "Todavía no se ha revisado la equidad de este modelo.",
        "fair_status": "En conjunto: {status} ({source}).",
        "fair_attr": "{col}: {overall}",
        "h_expl": "Qué mueve las predicciones",
        "expl_intro": "Contribución absoluta media de cada dato de entrada ({method}, {rows} filas).",
        "h_err": "Dónde falla más el modelo",
        "err_intro": "Tasa de error total {rate} en {rows} filas ({definition}). Grupos peores:",
        "err_row": "{conds}: {n} filas, tasa de error {rate} ({cov} de todos los errores)",
        "err_skip": "El análisis de errores no pudo hacerse con las filas de prueba de este modelo.",
        "def_mis": "clase equivocada",
        "def_abs": "error absoluto mayor que {thr}",
        "h_bal": "Equilibrio de los datos",
        "bal_classes": "Clases del objetivo: {classes}.",
        "bal_flag": "Revisa {col}: hay grupos pequeños o con tasas de resultado muy distintas.",
        "bal_ok": "Ninguna columna que parezca protegida tiene grupos pequeños ni grandes diferencias de tasa.",
        "h_mon": "Monitorización en producción",
        "mon_row": "{slug}: última ventana ({gran}) {metrics}; alertas abiertas: {alerts}.",
        "h_te": "Efecto de una acción",
        "te_note": "Los datos de entrenamiento tienen columnas que parecen una acción recibida ({cols}). "
        "El efecto de esa acción por persona se puede estimar en la página Uplift de la ejecución; "
        "esta ficha no afirma ninguna causalidad.",
        "h_na": "Sin evaluar",
        "na_fairness": "Equidad (revisa la equidad en la página del modelo).",
        "na_explanations": "Explicaciones (no se pudieron calcular dentro de los límites).",
        "na_monitoring": "Monitorización en producción (el modelo no está desplegado o aún no tiene ventanas).",
    },
}

_TASK = {"en": {"classification": "classification", "regression": "regression"},
         "es": {"classification": "clasificación", "regression": "regresión"}}  # fmt: skip
_STATUS = {
    "en": {"ok": "no important gaps", "review": "gaps to review", "flag": "large gaps",
           "insufficient": "not enough rows per group", "inconclusive": "inconclusive",
           "not_assessed": "not assessed", "risk": "risk", "unknown": "no data"},
    "es": {"ok": "sin diferencias importantes", "review": "diferencias a revisar", "flag": "diferencias grandes",
           "insufficient": "pocas filas por grupo", "inconclusive": "no concluyente",
           "not_assessed": "sin evaluar", "risk": "riesgo", "unknown": "sin datos"},
}  # fmt: skip
_METRIC_NAMES = {
    "accuracy": "Accuracy", "precision": "Precision", "recall": "Recall", "f1": "F1", "auc": "AUC",
    "log_loss": "Log loss", "mae": "MAE", "rmse": "RMSE", "mape": "MAPE", "r2": "R2", "bias": "Bias",
}  # fmt: skip


def _pct(v: Any) -> str:
    return "-" if not isinstance(v, (int, float)) else f"{100 * v:.1f} %"


def _num(v: Any) -> str:
    return "-" if not isinstance(v, (int, float)) else f"{v:.4g}"


def _safe(text: str) -> str:
    """Keep the text inside Windows-1252 (the PDF font)."""
    return text.encode("cp1252", errors="replace").decode("cp1252")


def render(facts: dict[str, Any], lang: str, app_name: str) -> bytes:
    """The scorecard PDF bytes for ``facts`` in ``lang``."""
    t = T["es" if lang == "es" else "en"]
    lang = "es" if lang == "es" else "en"
    m = facts["model"]
    doc = Document(
        title=t["title"],
        brand=app_name,
        footer_note=t["footer"],
        page_label=t["page"],
    )
    doc.title_block(
        _safe(t["title"]),
        _safe(
            t["sub"].format(
                name=m.get("name") or m.get("model_id"),
                target=m.get("target"),
                task=_TASK[lang].get(m.get("task"), m.get("task")),
                date=str(facts.get("generated_at", ""))[:10],
            )
        ),
    )

    perf = facts.get("performance") or {}
    doc.heading(t["h_perf"])
    doc.paragraph(_safe(t["perf_intro"].format(rows=perf.get("rows", 0))))
    rows = []
    for k, v in (perf.get("metrics") or {}).items():
        if v is None:
            continue
        rows.append((_METRIC_NAMES.get(k, k), _num(v)))
    doc.key_values(rows)

    fair = facts.get("fairness") or {}
    doc.heading(t["h_fair"])
    if fair.get("status") in (None, "not_assessed"):
        doc.paragraph(_safe(t["fair_none"]))
    else:
        doc.paragraph(
            _safe(
                t["fair_status"].format(
                    status=_STATUS[lang].get(fair.get("status"), fair.get("status")),
                    source=fair.get("source"),
                )
            )
        )
        doc.bullets(
            [
                _safe(
                    t["fair_attr"].format(
                        col=a.get("column"),
                        overall=_STATUS[lang].get(a.get("overall"), a.get("overall")),
                    )
                )
                for a in (fair.get("attributes") or [])[:6]
                if isinstance(a, dict)
            ]
        )

    imp = facts.get("explanations")
    if imp and imp.get("features"):
        doc.heading(t["h_expl"])
        doc.paragraph(_safe(t["expl_intro"].format(method=imp.get("method"), rows=imp.get("rows"))))
        feats = imp["features"][:10]
        top = max((f["mean_abs"] for f in feats), default=0) or 1.0
        doc.bars(
            [(_safe(str(f["feature"])), f["mean_abs"] / top, _num(f["mean_abs"])) for f in feats]
        )

    err = facts.get("error_analysis") or {}
    doc.heading(t["h_err"])
    if err.get("skipped") or "error_rate" not in err:
        doc.paragraph(_safe(t["err_skip"]))
    else:
        d = err.get("error_definition") or {}
        definition = (
            t["def_mis"]
            if d.get("kind") == "misclassified"
            else t["def_abs"].format(thr=_num(d.get("threshold")))
        )
        doc.paragraph(
            _safe(
                t["err_intro"].format(
                    rate=_pct(err["error_rate"]), rows=err["rows"], definition=definition
                )
            )
        )
        doc.bullets(
            [
                _safe(
                    t["err_row"].format(
                        conds="; ".join(condition_text(c, lang) for c in co["conditions"]) or "-",
                        n=co["n"],
                        rate=_pct(co["error_rate"]),
                        cov=_pct(co["coverage"]),
                    )
                )
                for co in (err.get("cohorts") or [])[:5]
            ]
        )

    bal = facts.get("data_balance") or {}
    doc.heading(t["h_bal"])
    tgt = bal.get("target") or {}
    if tgt.get("kind") == "classes":
        doc.paragraph(
            _safe(
                t["bal_classes"].format(
                    classes=", ".join(
                        f"{c['value']} {_pct(c['share'])}" for c in tgt.get("classes", [])[:8]
                    )
                )
            )
        )
    flags = bal.get("flags") or []
    doc.bullets([_safe(t["bal_flag"].format(col=c)) for c in flags[:6]] or [_safe(t["bal_ok"])])

    mon = facts.get("monitoring") or []
    if mon:
        doc.heading(t["h_mon"])
        items = []
        for d in mon:
            w = d.get("window") or {}
            mets = w.get("metrics") or {}
            shown = ", ".join(
                f"{k} {_num(mets[k])}"
                for k in list(mets)[:5]
                if isinstance(mets.get(k), (int, float))
            )
            items.append(
                _safe(
                    t["mon_row"].format(
                        slug=d.get("endpoint_slug"),
                        gran=w.get("granularity", "-"),
                        metrics=shown or "-",
                        alerts=len(d.get("open_alerts") or []),
                    )
                )
            )
        doc.bullets(items)

    te = facts.get("treatment_effect") or {}
    if te.get("available"):
        doc.heading(t["h_te"])
        doc.paragraph(_safe(t["te_note"].format(cols=", ".join(te.get("columns") or []))))

    na = facts.get("not_assessed") or []
    if na:
        doc.heading(t["h_na"])
        doc.bullets([_safe(t[f"na_{k}"]) for k in na if f"na_{k}" in t])
    return doc.render()
