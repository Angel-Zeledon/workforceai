"""PDF of a model card, laid out with the same writer as the model report."""

from __future__ import annotations

from typing import Any

from pycaret_server.model_report.pdfdoc import INK4, Document

MAX_FIELD = 1500

T: dict[str, dict[str, str]] = {
    "en": {
        "title": "Model card: {name}",
        "subtitle": "Documentation of a deployed model, generated from the data stored in the platform.",
        "footer": "{app} - documentation support, not legal advice or a certification.",
        "page": "Page",
        "h_id": "Identity",
        "model": "Model",
        "algorithm": "Algorithm",
        "task": "Task",
        "version": "Version",
        "endpoint": "Endpoint",
        "status": "Status",
        "live": "Live since",
        "h_use": "Intended use and limits",
        "intended_use": "Intended use",
        "out_of_scope": "Out of scope",
        "limitations": "Known limitations",
        "human_oversight": "Human oversight",
        "contact": "Contact",
        "not_filled": "Not filled in yet.",
        "h_train": "Training",
        "trained_by": "Trained by",
        "trained_at": "Trained on",
        "folds": "Validation",
        "folds_value": "{folds} folds ({strategy}); {train}% of rows for training",
        "steps": "Data preparation",
        "h_data": "Data",
        "source": "Dataset",
        "rows": "Rows",
        "features": "Input columns",
        "target": "Target",
        "dates": "Date range",
        "classes": "Class balance",
        "warnings": "Data warnings",
        "h_perf": "Performance (held-out data)",
        "baseline": "Baseline reference",
        "h_expl": "What weighs most",
        "h_fair": "Fairness check",
        "fair_none": "No fairness analysis has been run for this model.",
        "fair_line": "{col}: {verdict}",
        "v_ok": "no relevant gap found",
        "v_warn": "some gaps, review them",
        "v_fail": "large gaps, act before use",
        "v_unknown": "not conclusive",
        "h_mon": "Monitoring",
        "drift_on": "Drift monitoring",
        "on": "on",
        "off": "off",
        "last_check": "Last drift check",
        "alerts": "Open drift alerts",
        "served": "Predictions served",
        "h_appr": "Approval",
        "promoted": "Promoted by",
        "approvers": "Approved by",
        "h_val": "Independent validation",
        "val_status": "Result",
        "val_by": "Validated by",
        "val_when": "Decided on",
        "val_why": "Rationale",
        "val_open": "Open findings",
        "val_override": "EMERGENCY OVERRIDE: put live without independent validation",
        "val_s_none": "Not validated yet",
        "val_s_open": "Validation in progress",
        "val_s_approved": "Approved",
        "val_s_approved_conditions": "Approved with conditions",
        "val_s_rejected": "Rejected",
        "h_rk": "Record keeping",
        "rk_inputs": "Inputs stored",
        "rk_outputs": "Outputs stored",
        "rk_ret": "Retention",
        "rk_mask": "Masked columns",
        "yes": "yes",
        "no": "no",
        "forever": "kept until deleted",
        "days": "{n} days",
        "none": "none",
        "h_risk": "AI risk self-assessment (EU AI Act)",
        "risk_none": "No self-assessment has been completed.",
        "risk_cat": "Category",
        "risk_when": "Assessed on",
        "h_missing": "Not available",
        "missing_line": "These parts have no stored data: {names}.",
        "m_intended_use": "intended use",
        "m_limitations": "limitations",
        "m_training": "training",
        "m_data": "data",
        "m_performance": "performance",
        "m_explainability": "explainability",
        "m_fairness": "fairness",
        "ids": "Technical ids: deployment {dep}, run {run}, trial {trial}.",
        "truncated": "The card was shortened because of its size.",
    },
    "es": {
        "title": "Ficha del modelo: {name}",
        "subtitle": "Documentación de un modelo desplegado, generada con los datos guardados en la plataforma.",
        "footer": "{app} - apoyo a la documentación, no es asesoramiento jurídico ni una certificación.",
        "page": "Página",
        "h_id": "Identidad",
        "model": "Modelo",
        "algorithm": "Algoritmo",
        "task": "Tarea",
        "version": "Versión",
        "endpoint": "Endpoint",
        "status": "Estado",
        "live": "En producción desde",
        "h_use": "Uso previsto y límites",
        "intended_use": "Uso previsto",
        "out_of_scope": "Fuera de alcance",
        "limitations": "Limitaciones conocidas",
        "human_oversight": "Supervisión humana",
        "contact": "Contacto",
        "not_filled": "Aún sin rellenar.",
        "h_train": "Entrenamiento",
        "trained_by": "Entrenado por",
        "trained_at": "Entrenado el",
        "folds": "Validación",
        "folds_value": "{folds} particiones ({strategy}); {train}% de las filas para entrenar",
        "steps": "Preparación de datos",
        "h_data": "Datos",
        "source": "Conjunto de datos",
        "rows": "Filas",
        "features": "Columnas de entrada",
        "target": "Objetivo",
        "dates": "Rango de fechas",
        "classes": "Reparto de clases",
        "warnings": "Avisos sobre los datos",
        "h_perf": "Rendimiento (datos reservados)",
        "baseline": "Referencia base",
        "h_expl": "Lo que más pesa",
        "h_fair": "Revisión de equidad",
        "fair_none": "No se ha hecho ningún análisis de equidad de este modelo.",
        "fair_line": "{col}: {verdict}",
        "v_ok": "sin diferencias relevantes",
        "v_warn": "algunas diferencias, revísalas",
        "v_fail": "diferencias grandes, actúa antes de usarlo",
        "v_unknown": "no concluyente",
        "h_mon": "Seguimiento",
        "drift_on": "Vigilancia de deriva",
        "on": "activa",
        "off": "inactiva",
        "last_check": "Última revisión de deriva",
        "alerts": "Alertas de deriva abiertas",
        "served": "Predicciones servidas",
        "h_appr": "Aprobación",
        "promoted": "Promovido por",
        "approvers": "Aprobado por",
        "h_val": "Validación independiente",
        "val_status": "Resultado",
        "val_by": "Validado por",
        "val_when": "Decidido el",
        "val_why": "Justificación",
        "val_open": "Hallazgos abiertos",
        "val_override": "ANULACIÓN DE EMERGENCIA: puesto en marcha sin validación independiente",
        "val_s_none": "Aún sin validar",
        "val_s_open": "Validación en curso",
        "val_s_approved": "Aprobado",
        "val_s_approved_conditions": "Aprobado con condiciones",
        "val_s_rejected": "Rechazado",
        "h_rk": "Registro de predicciones",
        "rk_inputs": "Entradas guardadas",
        "rk_outputs": "Salidas guardadas",
        "rk_ret": "Conservación",
        "rk_mask": "Columnas enmascaradas",
        "yes": "sí",
        "no": "no",
        "forever": "hasta que se borren",
        "days": "{n} días",
        "none": "ninguna",
        "h_risk": "Autoevaluación de riesgo de IA (Reglamento de IA de la UE)",
        "risk_none": "No se ha completado la autoevaluación.",
        "risk_cat": "Categoría",
        "risk_when": "Evaluado el",
        "h_missing": "No disponible",
        "missing_line": "Estas partes no tienen datos guardados: {names}.",
        "m_intended_use": "uso previsto",
        "m_limitations": "limitaciones",
        "m_training": "entrenamiento",
        "m_data": "datos",
        "m_performance": "rendimiento",
        "m_explainability": "explicabilidad",
        "m_fairness": "equidad",
        "ids": "Ids técnicos: despliegue {dep}, ejecución {run}, prueba {trial}.",
        "truncated": "La ficha se acortó por su tamaño.",
    },
}


def _clip(text: Any, n: int = MAX_FIELD) -> str:
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[: n - 3] + "..."


def build(card: dict[str, Any], app_name: str) -> Document:
    lang = card["lang"] if card.get("lang") in T else "en"
    t = T[lang]
    brand = app_name[:1].upper() + app_name[1:]
    model = card.get("model") or {}
    dep = card["deployment"]
    name = _clip(model.get("name") or dep["slug"], 80)
    doc = Document(
        title=t["title"].format(name=name),
        brand=brand,
        footer_note=t["footer"].format(app=brand),
        page_label=t["page"],
    )
    doc.title_block(t["title"].format(name=name), t["subtitle"])
    doc.note(card["disclaimer"])

    def kv(rows: list[tuple[str, Any]]) -> None:
        shown = [(k, _clip(v, 300)) for k, v in rows if v not in (None, "", [])]
        if shown:
            doc.key_values(shown)

    doc.heading(t["h_id"])
    kv(
        [
            (t["model"], model.get("name")),
            (t["version"], model.get("version")),
            (t["algorithm"], model.get("algorithm")),
            (t["task"], model.get("task")),
            (t["endpoint"], dep["slug"]),
            (t["status"], dep["status"]),
            (t["live"], (dep.get("live_since") or "")[:10]),
        ]
    )

    use = card["intended_use"]
    doc.heading(t["h_use"])
    filled = False
    for key in ("intended_use", "out_of_scope", "limitations", "human_oversight", "contact"):
        if use.get(key):
            filled = True
            doc.paragraph(t[key], bold=True)
            doc.paragraph(_clip(use[key]))
    if not filled:
        doc.paragraph(t["not_filled"])

    tr = card.get("training")
    if tr:
        doc.heading(t["h_train"])
        val = tr.get("validation") or {}
        rows: list[tuple[str, Any]] = [
            (t["trained_by"], tr.get("trained_by")),
            (t["trained_at"], (tr.get("trained_at") or "")[:10]),
        ]
        if val.get("folds"):
            train = round(float(val["train_size"]) * 100) if val.get("train_size") else "-"
            rows.append(
                (
                    t["folds"],
                    t["folds_value"].format(
                        folds=val["folds"], strategy=val.get("strategy") or "-", train=train
                    ),
                )
            )
        kv(rows)
        if tr.get("pipeline_steps"):
            doc.paragraph(t["steps"], bold=True)
            doc.bullets([_clip(s, 90) for s in tr["pipeline_steps"][:12]])

    data = card.get("data")
    if data:
        doc.heading(t["h_data"])
        src = data.get("source") or {}
        dr = data.get("date_range") or {}
        kv(
            [
                (t["source"], src.get("name")),
                (t["rows"], data.get("n_rows")),
                (t["features"], data.get("n_features")),
                (t["target"], data.get("target")),
                (t["dates"], f"{dr['min']} - {dr['max']}" if dr else None),
            ]
        )
        classes = data.get("classes") or []
        if classes:
            doc.paragraph(t["classes"], bold=True)
            doc.bullets([f"{_clip(c['value'], 30)}: {round(c['pct'] * 100)}%" for c in classes[:6]])
        if data.get("warnings"):
            doc.paragraph(t["warnings"], bold=True)
            doc.bullets(
                [
                    _clip(f"{w.get('kind')}" + (f" ({w['column']})" if w.get("column") else ""), 80)
                    for w in data["warnings"][:6]
                ]
            )

    perf = card.get("performance")
    if perf:
        doc.heading(t["h_perf"])
        doc.key_values([(_clip(k, 24), f"{v:g}") for k, v in list(perf["metrics"].items())[:10]])
        if perf.get("baseline"):
            doc.paragraph(t["baseline"], bold=True)
            doc.note(", ".join(f"{_clip(k, 20)} {v:g}" for k, v in list(perf["baseline"].items())[:6]))

    expl = card.get("explainability")
    if expl:
        doc.heading(t["h_expl"])
        top = max((f["importance"] for f in expl["top_features"]), default=0) or 1.0
        doc.bars(
            [
                (_clip(f["column"], 28), f["importance"] / top, f"{round(f['importance'] * 100)} %")
                for f in expl["top_features"]
            ]
        )

    doc.heading(t["h_fair"])
    fair = card.get("fairness")
    if fair:
        verdicts = {"ok": t["v_ok"], "review": t["v_warn"], "risk": t["v_fail"]}
        doc.bullets(
            [
                t["fair_line"].format(
                    col=_clip(a.get("column"), 30), verdict=verdicts.get(a.get("overall"), t["v_unknown"])
                )
                for a in fair["attributes"]
            ]
        )
    else:
        doc.paragraph(t["fair_none"])

    mon = card["monitoring"]
    doc.heading(t["h_mon"])
    kv(
        [
            (t["drift_on"], t["on"] if mon["drift_monitoring"] else t["off"]),
            (t["last_check"], (mon.get("last_drift_check") or "")[:10]),
            (t["alerts"], mon["open_drift_alerts"]),
            (t["served"], mon["predictions_served"]),
        ]
    )

    appr = card["approvals"]
    if appr.get("promoted_by") or appr.get("approvers"):
        doc.heading(t["h_appr"])
        kv(
            [
                (t["promoted"], appr.get("promoted_by")),
                (t["approvers"], ", ".join(a["name"] for a in appr["approvers"] if a.get("name"))),
            ]
        )

    val = card.get("validation") or {}
    if val.get("required") or val.get("validated_by") or val.get("override"):
        doc.heading(t["h_val"])
        kv(
            [
                (t["val_status"], t.get(f"val_s_{val.get('status')}", val.get("status"))),
                (t["val_by"], (val.get("validated_by") or {}).get("name")),
                (t["val_when"], (val.get("decided_at") or "")[:10]),
                (t["val_why"], _clip(val.get("rationale") or "", 400)),
                (t["val_open"], (val.get("findings") or {}).get("open")),
            ]
        )
        ov = val.get("override")
        if ov:
            doc.paragraph(t["val_override"])
            doc.note(
                _clip(f"{(ov.get('by') or {}).get('name', '')} {(ov.get('at') or '')[:10]}: {ov.get('reason') or ''}", 500),
                size=8.5,
            )

    rk = card["record_keeping"]
    doc.heading(t["h_rk"])
    kv(
        [
            (t["rk_inputs"], t["yes"] if rk["log_inputs"] else t["no"]),
            (t["rk_outputs"], t["yes"] if rk["log_outputs"] else t["no"]),
            (
                t["rk_ret"],
                t["days"].format(n=rk["retention_days"]) if rk["retention_days"] else t["forever"],
            ),
            (t["rk_mask"], ", ".join(rk["masked_columns"]) or t["none"]),
        ]
    )

    risk = card.get("risk")
    doc.heading(t["h_risk"])
    if risk:
        kv([(t["risk_cat"], risk["name"]), (t["risk_when"], (risk.get("assessed_at") or "")[:10])])
        doc.bullets([_clip(o, 400) for o in risk["obligations"]], size=9.5)
        for note in risk["notes"]:
            doc.note(_clip(note, 500), size=8.5)
    else:
        doc.paragraph(t["risk_none"])

    missing = card.get("missing") or []
    if missing:
        names = ", ".join(t.get(f"m_{m}", m) for m in missing)
        doc.note(t["missing_line"].format(names=names), size=8)
    tech = card.get("training") or {}
    doc.paragraph(
        t["ids"].format(dep=dep["id"], run=tech.get("run_id", "-"), trial=tech.get("trial_id", "-")),
        size=7.5,
        color=INK4,
    )
    if doc.truncated:
        doc.note(t["truncated"])
    return doc
