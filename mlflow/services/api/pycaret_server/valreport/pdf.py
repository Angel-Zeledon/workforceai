"""PDF of a validation or monitoring report, laid out with the model-report writer.

Only stored numbers and the validator's texts are written; nothing is
recomputed here. Sections follow a model validation report: summary of
tests, scope and purpose, data, methodology, performance, stability,
calibration, rank ordering, segments, sensitivity, limitations and
assumptions, the validator's conclusion and an appendix with the ids and the
content hash.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.model_report.pdfdoc import INK4, Document
from pycaret_server.valreport.service import DISCLAIMER

MAX_PAGES = 14
MAX_FIELD = 3000
LIGHT_COLOR = {"green": "#16a34a", "amber": "#d97706", "red": "#dc2626", "grey": "#a1a1aa"}

TEST_NAMES = {
    "en": {
        "auc": "Discrimination (AUC / Gini)",
        "ks": "Separation (KS)",
        "pr_auc_lift": "Rare positives (PR-AUC lift)",
        "auc_drop": "AUC drop vs development",
        "calibration": "Calibration (Hosmer-Lemeshow p)",
        "calibration_ratio": "Observed vs expected (gap)",
        "rank_ordering": "Rank ordering (breaks)",
        "psi_score": "Score stability (PSI)",
        "csi_max": "Variable stability (worst CSI)",
        "segment_auc_min": "Weakest segment (AUC)",
        "sensitivity_max": "Sensitivity (+/-10% of drivers)",
        "override_rate": "Override rate",
        "r2": "Explained variance (R2)",
        "r2_drop": "R2 drop vs development",
        "segment_mae_ratio": "Weakest segment (MAE ratio)",
    },
    "es": {
        "auc": "Discriminación (AUC / Gini)",
        "ks": "Separación (KS)",
        "pr_auc_lift": "Positivos raros (lift PR-AUC)",
        "auc_drop": "Caída de AUC frente a desarrollo",
        "calibration": "Calibración (p de Hosmer-Lemeshow)",
        "calibration_ratio": "Observado frente a esperado (brecha)",
        "rank_ordering": "Ordenación (rupturas)",
        "psi_score": "Estabilidad de la puntuación (PSI)",
        "csi_max": "Estabilidad de variables (peor CSI)",
        "segment_auc_min": "Segmento más débil (AUC)",
        "sensitivity_max": "Sensibilidad (+/-10% de los factores)",
        "override_rate": "Tasa de anulaciones",
        "r2": "Varianza explicada (R2)",
        "r2_drop": "Caída de R2 frente a desarrollo",
        "segment_mae_ratio": "Segmento más débil (ratio de MAE)",
    },
}

REASONS = {
    "en": {
        "one_class_only": "only one outcome class in the sample",
        "not_measurable": "cannot be measured on this sample",
        "no_out_of_time_sample": "no out-of-time sample chosen",
        "no_out_of_time_rows": "the out-of-time sample has no usable rows",
        "no_holdout_rows": "the holdout has no usable rows",
        "not_enough_bands": "too few score bands",
        "no_expected_rate": "no expected rate",
        "not_enough_rows": "too few rows to compare",
        "no_inputs_compared": "no input column could be compared",
        "no_segments_chosen": "no segment column chosen",
        "segments_too_small": "every group is too small to measure",
        "no_numeric_drivers": "no numeric input to shift",
        "no_override_data": "no human decisions recorded",
        "no_decision_rule": "the deployment has no action rule",
        "not_enough_outcomes": "too few real outcomes yet",
    },
    "es": {
        "one_class_only": "solo hay una clase de resultado en la muestra",
        "not_measurable": "no se puede medir en esta muestra",
        "no_out_of_time_sample": "no se eligió muestra fuera de tiempo",
        "no_out_of_time_rows": "la muestra fuera de tiempo no tiene filas útiles",
        "no_holdout_rows": "la muestra reservada no tiene filas útiles",
        "not_enough_bands": "demasiado pocas bandas de puntuación",
        "no_expected_rate": "sin tasa esperada",
        "not_enough_rows": "demasiado pocas filas para comparar",
        "no_inputs_compared": "no se pudo comparar ninguna columna de entrada",
        "no_segments_chosen": "no se eligió columna de segmento",
        "segments_too_small": "todos los grupos son demasiado pequeños",
        "no_numeric_drivers": "no hay entradas numéricas que mover",
        "no_override_data": "no hay decisiones humanas registradas",
        "no_decision_rule": "el despliegue no tiene regla de acción",
        "not_enough_outcomes": "aún hay pocos resultados reales",
    },
}

T: dict[str, dict[str, str]] = {
    "en": {
        "title_validation": "Model validation report: {name}",
        "title_monitoring": "Model monitoring report: {name}",
        "subtitle": "Version {version} - {status} - computed {date}",
        "draft": "DRAFT (can still change)",
        "final": "final",
        "footer": "{app} - evidence for your model risk review, not a certification or legal advice.",
        "page": "Page",
        "overall": "Overall result",
        "light_green": "green",
        "light_amber": "amber",
        "light_red": "red",
        "light_grey": "not measured",
        "h_summary": "Summary of tests",
        "c_test": "Test",
        "c_value": "Value",
        "c_light": "Result",
        "c_limits": "Green / amber limits",
        "c_note": "Detail",
        "h_scope": "Scope and model purpose",
        "scope": "Scope",
        "purpose": "Model purpose",
        "not_filled": "Not written by the validator.",
        "h_data": "Data",
        "c_sample": "Sample",
        "c_rows": "Rows",
        "c_rate": "Target rate",
        "c_mean": "Target mean",
        "c_period": "Period",
        "s_development": "Development",
        "s_holdout": "Holdout",
        "s_out_of_time": "Out of time",
        "missing": "Missing values in development (share of rows)",
        "exclusions": "Exclusions: {n} rows without a known outcome were left out.",
        "exclusions_oot": "Out-of-time sample: {n} rows without an outcome were left out.",
        "live": "Live data: {scored} scored rows in the window, {period} in the last period, {matured} with a real outcome.",
        "h_method": "Methodology",
        "algorithm": "Model type",
        "target": "Target",
        "positive": "Class acted on (score = its probability)",
        "threshold": "Decision cut-off",
        "inputs": "Inputs ({n})",
        "split": "Holdout split",
        "split_random": "random, {pct}% for training, seed {seed}",
        "split_time": "time-ordered: newest rows from {date} held out",
        "steps": "Data preparation",
        "hyper": "Hyperparameters",
        "artifact": "Model file sha256",
        "notes": "Validator's notes",
        "h_perf": "Performance",
        "c_metric": "Measure",
        "p_holdout": "Holdout",
        "p_out_of_time": "Out of time",
        "p_current": "Live (matured)",
        "h_stab": "Stability",
        "stab_lead": "PSI against the development sample ({cmp}); deciles of development; 0.10 and 0.25 are the usual limits.",
        "cmp_holdout": "holdout",
        "cmp_out_of_time": "out-of-time sample",
        "cmp_current": "live data",
        "c_bin": "Bin",
        "c_dev": "Development",
        "c_cur": "Compared",
        "c_column": "Input",
        "c_psi": "PSI / CSI",
        "score_psi": "Score PSI: {v}",
        "h_calib": "Calibration by score band",
        "calib_lead": "Expected = mean predicted probability; observed = real rate. Hosmer-Lemeshow chi2 {chi2} with {dof} df, p = {p}.",
        "c_band": "Band",
        "c_scores": "Scores",
        "c_expected": "Expected",
        "c_observed": "Observed",
        "c_binom": "Binomial p",
        "h_rank": "Rank ordering",
        "rank_lead": "Deciles from the highest score down; a break is a decile with a higher rate than the one above. Breaks: {n}.",
        "c_decile": "Decile",
        "c_break": "Break",
        "yes": "yes",
        "no": "no",
        "h_seg": "Performance by segment",
        "seg_none": "No segment column was chosen.",
        "c_group": "Group",
        "c_auc": "AUC",
        "c_mae": "MAE",
        "h_sens": "Sensitivity",
        "sens_lead": "Each top numeric driver moved by +/-{pct}% (others unchanged) on {rows} holdout rows.",
        "c_up": "Mean change +",
        "c_down": "Mean change -",
        "c_flips": "Decisions changed",
        "h_override": "Overrides",
        "override_line": "{rate} of {rows} decisions differ from the rule at {thr} (column {col}).",
        "h_limits": "Limitations and assumptions",
        "limitations": "Limitations",
        "assumptions": "Assumptions",
        "h_conclusion": "Validator's conclusion",
        "signed": "Finalized by {who} on {date}.",
        "unsigned": "Not finalized yet: this draft can still change.",
        "h_appendix": "Appendix",
        "ids": "Report {id}, version {version}; run {run}; model {trial}; deployment {dep}.",
        "hash": "Content sha256: {h}",
        "integrity_ok": "The stored content matches its hash.",
        "integrity_bad": "The stored content does NOT match its hash.",
        "truncated": "The report was shortened because of its size; the JSON export has every number.",
    },
    "es": {
        "title_validation": "Informe de validación del modelo: {name}",
        "title_monitoring": "Informe de seguimiento del modelo: {name}",
        "subtitle": "Versión {version} - {status} - calculado el {date}",
        "draft": "BORRADOR (aún puede cambiar)",
        "final": "final",
        "footer": "{app} - evidencia para tu revisión de riesgo de modelo, no es una certificación ni asesoramiento jurídico.",
        "page": "Página",
        "overall": "Resultado global",
        "light_green": "verde",
        "light_amber": "ámbar",
        "light_red": "rojo",
        "light_grey": "sin medir",
        "h_summary": "Resumen de pruebas",
        "c_test": "Prueba",
        "c_value": "Valor",
        "c_light": "Resultado",
        "c_limits": "Límites verde / ámbar",
        "c_note": "Detalle",
        "h_scope": "Alcance y propósito del modelo",
        "scope": "Alcance",
        "purpose": "Propósito del modelo",
        "not_filled": "El validador no lo ha escrito.",
        "h_data": "Datos",
        "c_sample": "Muestra",
        "c_rows": "Filas",
        "c_rate": "Tasa objetivo",
        "c_mean": "Media objetivo",
        "c_period": "Periodo",
        "s_development": "Desarrollo",
        "s_holdout": "Reservada",
        "s_out_of_time": "Fuera de tiempo",
        "missing": "Valores vacíos en desarrollo (proporción de filas)",
        "exclusions": "Exclusiones: se dejaron fuera {n} filas sin resultado conocido.",
        "exclusions_oot": "Muestra fuera de tiempo: se dejaron fuera {n} filas sin resultado.",
        "live": "Datos en vivo: {scored} filas puntuadas en la ventana, {period} en el último periodo, {matured} con resultado real.",
        "h_method": "Metodología",
        "algorithm": "Tipo de modelo",
        "target": "Objetivo",
        "positive": "Clase sobre la que se actúa (puntuación = su probabilidad)",
        "threshold": "Punto de corte",
        "inputs": "Entradas ({n})",
        "split": "Muestra reservada",
        "split_random": "aleatoria, {pct}% para entrenar, semilla {seed}",
        "split_time": "por fecha: se reservan las filas más recientes desde {date}",
        "steps": "Preparación de datos",
        "hyper": "Hiperparámetros",
        "artifact": "sha256 del archivo del modelo",
        "notes": "Notas del validador",
        "h_perf": "Rendimiento",
        "c_metric": "Medida",
        "p_holdout": "Reservada",
        "p_out_of_time": "Fuera de tiempo",
        "p_current": "En vivo (maduros)",
        "h_stab": "Estabilidad",
        "stab_lead": "PSI frente a la muestra de desarrollo ({cmp}); deciles de desarrollo; 0,10 y 0,25 son los límites habituales.",
        "cmp_holdout": "muestra reservada",
        "cmp_out_of_time": "muestra fuera de tiempo",
        "cmp_current": "datos en vivo",
        "c_bin": "Tramo",
        "c_dev": "Desarrollo",
        "c_cur": "Comparada",
        "c_column": "Entrada",
        "c_psi": "PSI / CSI",
        "score_psi": "PSI de la puntuación: {v}",
        "h_calib": "Calibración por banda de puntuación",
        "calib_lead": "Esperada = probabilidad media predicha; observada = tasa real. Chi2 de Hosmer-Lemeshow {chi2} con {dof} gl, p = {p}.",
        "c_band": "Banda",
        "c_scores": "Puntuaciones",
        "c_expected": "Esperada",
        "c_observed": "Observada",
        "c_binom": "p binomial",
        "h_rank": "Ordenación",
        "rank_lead": "Deciles de mayor a menor puntuación; una ruptura es un decil con tasa mayor que el de arriba. Rupturas: {n}.",
        "c_decile": "Decil",
        "c_break": "Ruptura",
        "yes": "sí",
        "no": "no",
        "h_seg": "Rendimiento por segmento",
        "seg_none": "No se eligió columna de segmento.",
        "c_group": "Grupo",
        "c_auc": "AUC",
        "c_mae": "MAE",
        "h_sens": "Sensibilidad",
        "sens_lead": "Cada factor numérico principal se movió +/-{pct}% (el resto igual) en {rows} filas reservadas.",
        "c_up": "Cambio medio +",
        "c_down": "Cambio medio -",
        "c_flips": "Decisiones cambiadas",
        "h_override": "Anulaciones",
        "override_line": "{rate} de {rows} decisiones difieren de la regla en {thr} (columna {col}).",
        "h_limits": "Limitaciones y supuestos",
        "limitations": "Limitaciones",
        "assumptions": "Supuestos",
        "h_conclusion": "Conclusión del validador",
        "signed": "Finalizado por {who} el {date}.",
        "unsigned": "Aún sin finalizar: este borrador puede cambiar.",
        "h_appendix": "Anexo",
        "ids": "Informe {id}, versión {version}; ejecución {run}; modelo {trial}; despliegue {dep}.",
        "hash": "sha256 del contenido: {h}",
        "integrity_ok": "El contenido guardado coincide con su hash.",
        "integrity_bad": "El contenido guardado NO coincide con su hash.",
        "truncated": "El informe se acortó por su tamaño; la exportación JSON tiene todas las cifras.",
    },
}

PERF_KEYS = {
    "classification": ("rows", "positives", "auc", "gini", "ks", "ks_score", "pr_auc", "base_rate", "pr_auc_lift", "brier"),
    "regression": ("rows", "r2", "mae", "rmse", "mape", "mean_actual", "mean_predicted"),
}


def fmt(v: Any, digits: int = 3) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return f"{v:,}".replace(",", " ")
    if isinstance(v, float):
        if v.is_integer() and abs(v) >= 1000:
            return f"{int(v):,}".replace(",", " ")
        return f"{v:.{digits}f}" if abs(v) < 1000 else f"{v:,.0f}".replace(",", " ")
    return str(v)


def pct(v: Any) -> str:
    return "-" if v is None else f"{float(v) * 100:.1f}%"


def _clip(text: Any, n: int = MAX_FIELD) -> str:
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[: n - 3] + "..."


def limits(row: dict[str, Any]) -> str:
    strict = row.get("key") in ("psi_score", "csi_max", "sensitivity_max")
    op = ">=" if row.get("direction") == "higher" else "<" if strict else "<="
    return f"{op} {fmt(row.get('green'), 2)} / {op} {fmt(row.get('amber'), 2)}"


def build(report: dict[str, Any], lang: str, app_name: str) -> Document:
    """The PDF document of a serialised report (``service.serialise``)."""
    lang = lang if lang in T else "en"
    t, names, reasons = T[lang], TEST_NAMES[lang], REASONS[lang]
    res = report.get("results") or {}
    model = res.get("model") or {}
    texts = report.get("texts") or {}
    brand = app_name[:1].upper() + app_name[1:]
    name = _clip(report.get("title") or model.get("name") or report.get("trial_id") or "-", 80)
    title = t["title_monitoring" if report.get("kind") == "monitoring" else "title_validation"].format(name=name)
    doc = Document(
        title=title,
        brand=brand,
        footer_note=t["footer"].format(app=brand),
        page_label=t["page"],
        compact=True,
        max_pages=MAX_PAGES,
    )
    status_text = t["final"] if report.get("status") == "final" else t["draft"]
    doc.title_block(
        title,
        t["subtitle"].format(
            version=report.get("version"), status=status_text, date=(report.get("computed_at") or "-")[:10]
        ),
    )
    doc.note(DISCLAIMER[lang])
    overall = report.get("overall") or "grey"
    doc.key_values([(t["overall"], t[f"light_{overall}"])])

    # Summary of tests
    tests = res.get("tests") or []
    if tests:
        doc.heading(t["h_summary"])
        rows, marks = [], []
        for row in tests:
            note = reasons.get(row.get("reason") or "", "") if row.get("light") == "grey" else _detail(row, lang)
            rows.append(
                [
                    names.get(row["key"], row["key"]),
                    fmt(row.get("value")),
                    t[f"light_{row.get('light', 'grey')}"],
                    limits(row),
                    note,
                ]
            )
            marks.append(LIGHT_COLOR.get(row.get("light", "grey")))
        doc.table([t["c_test"], t["c_value"], t["c_light"], t["c_limits"], t["c_note"]], rows, [3.2, 1.0, 1.1, 1.8, 2.6], marks=marks)

    def text_block(key: str, label: str) -> None:
        doc.paragraph(label, bold=True)
        doc.paragraph(_clip(texts.get(key)) if texts.get(key) else t["not_filled"], size=9.5)

    if report.get("kind") != "monitoring":
        doc.heading(t["h_scope"])
        text_block("scope", t["scope"])
        text_block("purpose", t["purpose"])

    # Data
    data = res.get("data") or {}
    if data:
        doc.heading(t["h_data"])
        reg = res.get("task") == "regression"
        rows = []
        for smp in data.get("samples") or []:
            period = smp.get("period") or {}
            rows.append(
                [
                    t.get(f"s_{smp.get('sample')}", str(smp.get("sample"))),
                    fmt(smp.get("rows")),
                    fmt(smp.get("target_mean")) if reg else pct(smp.get("target_rate")),
                    f"{period.get('from')} - {period.get('to')}" if period else "-",
                ]
            )
        doc.table([t["c_sample"], t["c_rows"], t["c_mean"] if reg else t["c_rate"], t["c_period"]], rows, [2, 1.2, 1.4, 2.4])
        live = data.get("live")
        if live:
            doc.note(
                t["live"].format(
                    scored=fmt(live.get("scored_rows")),
                    period=fmt(live.get("scored_rows_period", live.get("scored_rows"))),
                    matured=fmt(live.get("matured_rows")),
                )
            )
        if data.get("missing"):
            doc.paragraph(t["missing"], bold=True, size=9.5)
            doc.note(", ".join(f"{_clip(m['column'], 30)} {pct(m['missing'])}" for m in data["missing"]))
        exc = data.get("exclusions") or {}
        if exc.get("rows_without_target"):
            doc.note(t["exclusions"].format(n=fmt(exc["rows_without_target"])))
        if exc.get("out_of_time_rows_without_target"):
            doc.note(t["exclusions_oot"].format(n=fmt(exc["out_of_time_rows_without_target"])))

    # Methodology
    if model:
        doc.heading(t["h_method"])
        split = model.get("split") or {}
        split_text = (
            t["split_time"].format(date=split.get("test_from") or "-")
            if split.get("kind") == "time"
            else t["split_random"].format(pct=round(float(split.get("train_size") or 0.7) * 100), seed=split.get("seed", 0))
        )
        kv = [
            (t["algorithm"], model.get("algorithm") or model.get("model_id")),
            (t["target"], model.get("target")),
            (t["positive"], model.get("positive_class")),
            (t["threshold"], fmt(model.get("decision_threshold")) if model.get("decision_threshold") is not None else None),
            (t["split"], split_text),
            (t["artifact"], model.get("artifact_sha256") or report.get("artifact_sha256")),
        ]
        doc.key_values([(k, _clip(v, 300)) for k, v in kv if v not in (None, "")], size=9.5)
        inputs = model.get("inputs") or []
        if inputs:
            doc.paragraph(t["inputs"].format(n=model.get("n_inputs", len(inputs))), bold=True, size=9.5)
            doc.note(_clip(", ".join(inputs), 1500))
        if model.get("preparation_steps"):
            doc.paragraph(t["steps"], bold=True, size=9.5)
            doc.note(_clip(", ".join(model["preparation_steps"]), 600))
        hp = model.get("hyperparameters") or {}
        if hp:
            doc.paragraph(t["hyper"], bold=True, size=9.5)
            doc.note(_clip(", ".join(f"{k}={v}" for k, v in hp.items()), 1500))
        if texts.get("methodology_notes"):
            text_block("methodology_notes", t["notes"])

    # Performance
    perf = res.get("performance") or {}
    cols = [k for k in ("holdout", "out_of_time", "current") if perf.get(k)]
    if cols:
        doc.heading(t["h_perf"])
        keys = PERF_KEYS["regression" if res.get("task") == "regression" else "classification"]
        rows = [[k] + [fmt(perf[c].get(k)) for c in cols] for k in keys]
        doc.table([t["c_metric"]] + [t[f"p_{c}"] for c in cols], rows, [2] + [1.3] * len(cols))

    # Stability
    stab = res.get("stability") or {}
    if stab:
        doc.heading(t["h_stab"])
        doc.note(t["stab_lead"].format(cmp=t.get(f"cmp_{stab.get('comparison')}", "-")))
        score = stab.get("score")
        if score:
            doc.paragraph(t["score_psi"].format(v=fmt(score.get("psi"))), bold=True, size=9.5)
            doc.table(
                [t["c_bin"], t["c_dev"], t["c_cur"], "PSI"],
                [[b["bin"], pct(b["dev_share"]), pct(b["cur_share"]), fmt(b["contribution"], 4)] for b in score["bins"]],
                [2.6, 1.2, 1.2, 1.0],
            )
        variables = stab.get("variables") or []
        if variables:
            doc.table(
                [t["c_column"], t["c_psi"]],
                [[_clip(v["column"], 60), fmt(v["psi"])] for v in variables[:25]],
                [4, 1.2],
                marks=[LIGHT_COLOR["green"] if v["psi"] < 0.1 else LIGHT_COLOR["amber"] if v["psi"] < 0.25 else LIGHT_COLOR["red"] for v in variables[:25]],
            )

    # Calibration
    cal = res.get("calibration") or {}
    if cal.get("bands"):
        doc.heading(t["h_calib"])
        doc.note(t["calib_lead"].format(chi2=fmt(cal.get("hl_chi2")), dof=cal.get("hl_dof") or "-", p=fmt(cal.get("hl_p"), 4)))
        doc.table(
            [t["c_band"], t["c_scores"], t["c_rows"], t["c_expected"], t["c_observed"], t["c_binom"]],
            [
                [
                    str(b["band"]),
                    f"{fmt(b['score_from'])} - {fmt(b['score_to'])}",
                    fmt(b["n"]),
                    pct(b["expected_rate"]),
                    pct(b["observed_rate"]),
                    fmt(b["binomial_p"], 4),
                ]
                for b in cal["bands"]
            ],
            [0.8, 2.0, 1.0, 1.2, 1.2, 1.2],
            marks=[LIGHT_COLOR["amber"] if b.get("flag") else None for b in cal["bands"]],
        )

    # Rank ordering
    rank = res.get("rank_ordering") or {}
    if rank.get("deciles"):
        doc.heading(t["h_rank"])
        doc.note(t["rank_lead"].format(n=rank.get("breaks", 0)))
        reg = res.get("task") == "regression"
        doc.table(
            [t["c_decile"], t["c_scores"], t["c_rows"], t["c_mean"] if reg else t["c_rate"], t["c_break"]],
            [
                [
                    str(d["decile"]),
                    f"{fmt(d['score_from'])} - {fmt(d['score_to'])}",
                    fmt(d["n"]),
                    fmt(d["rate"]) if reg else pct(d["rate"]),
                    t["yes"] if d.get("break") else "",
                ]
                for d in rank["deciles"]
            ],
            [0.8, 2.2, 1.0, 1.2, 0.8],
            marks=[LIGHT_COLOR["red"] if d.get("break") else None for d in rank["deciles"]],
        )

    # Segments
    if report.get("kind") != "monitoring":
        doc.heading(t["h_seg"])
        segs = res.get("segments") or []
        if not segs:
            doc.paragraph(t["seg_none"], size=9.5)
        reg = res.get("task") == "regression"
        for seg in segs:
            doc.paragraph(_clip(seg["column"], 60), bold=True, size=9.5)
            if reg:
                rows = [[g["group"], fmt(g["n"]), fmt(g["mean_actual"]), fmt(g["mae"])] for g in seg["groups"]]
                doc.table([t["c_group"], t["c_rows"], t["c_mean"], t["c_mae"]], rows, [2.6, 1, 1.2, 1.2])
            else:
                rows = [[g["group"], fmt(g["n"]), pct(g["rate"]), fmt(g["auc"])] for g in seg["groups"]]
                doc.table([t["c_group"], t["c_rows"], t["c_rate"], t["c_auc"]], rows, [2.6, 1, 1.2, 1.2])

    # Sensitivity
    sens = res.get("sensitivity")
    if sens and sens.get("drivers"):
        doc.heading(t["h_sens"])
        doc.note(t["sens_lead"].format(pct=round(float(sens.get("shift", 0.1)) * 100), rows=fmt(sens.get("rows"))))
        has_flips = any("decision_flips_up" in d for d in sens["drivers"])
        header = [t["c_column"], t["c_up"], t["c_down"]] + ([t["c_flips"]] if has_flips else [])
        rows = []
        for d in sens["drivers"]:
            row = [_clip(d["column"], 50), fmt(d.get("mean_change_up"), 4), fmt(d.get("mean_change_down"), 4)]
            if has_flips:
                row.append(f"{pct(d.get('decision_flips_up'))} / {pct(d.get('decision_flips_down'))}")
            rows.append(row)
        doc.table(header, rows, [2.6, 1.2, 1.2] + ([1.6] if has_flips else []))

    override = res.get("override") or {}
    if override.get("rate") is not None:
        doc.heading(t["h_override"])
        doc.paragraph(
            t["override_line"].format(
                rate=pct(override["rate"]),
                rows=fmt(override.get("rows")),
                thr=fmt(override.get("threshold")),
                col=override.get("column"),
            ),
            size=9.5,
        )

    if report.get("kind") != "monitoring":
        doc.heading(t["h_limits"])
        text_block("limitations", t["limitations"])
        text_block("assumptions", t["assumptions"])
        doc.heading(t["h_conclusion"])
        doc.paragraph(_clip(texts["conclusion"]) if texts.get("conclusion") else t["not_filled"])
    if report.get("status") == "final" and report.get("finalized_at"):
        doc.note(t["signed"].format(who=report.get("finalized_by") or "-", date=report["finalized_at"][:10]))
    elif report.get("status") != "final":
        doc.note(t["unsigned"])

    doc.heading(t["h_appendix"])
    doc.paragraph(
        t["ids"].format(
            id=report.get("id"),
            version=report.get("version"),
            run=report.get("run_id") or "-",
            trial=report.get("trial_id") or "-",
            dep=report.get("deployment_id") or "-",
        ),
        size=7.5,
        color=INK4,
    )
    if report.get("content_sha256"):
        doc.paragraph(t["hash"].format(h=report["content_sha256"]), size=7.5, color=INK4)
        if report.get("integrity_ok") is not None:
            doc.paragraph(t["integrity_ok" if report["integrity_ok"] else "integrity_bad"], size=7.5, color=INK4)
    if doc.truncated:
        doc.note(t["truncated"])
    return doc


def _detail(row: dict[str, Any], lang: str) -> str:
    parts = []
    if row.get("gini") is not None:
        parts.append(f"Gini {fmt(row['gini'])}")
    if row.get("column"):
        parts.append(str(row["column"])[:40] + (f" = {row['group']}"[:30] if row.get("group") else ""))
    if row.get("reference") is not None and row.get("current") is not None:
        parts.append(f"{fmt(row['reference'])} -> {fmt(row['current'])}")
    if row.get("ratio") is not None:
        parts.append(("ratio " if lang == "en" else "ratio ") + fmt(row["ratio"]))
    return "; ".join(parts)
