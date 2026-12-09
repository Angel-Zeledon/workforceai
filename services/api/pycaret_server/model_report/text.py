"""Fixed Spanish / English templates that turn report facts into sentences.

No model writes any of this: each sentence is a template filled with a stored
value, and a section whose data is missing is left out and listed at the end.
Only characters of Windows-1252 are used (the PDF font), so no typographic
dashes or arrows.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.model_report import text_extra as X
from pycaret_server.model_report import text_fairness as XF
from pycaret_server.model_report.names import algorithm_name, looks_internal, step_name
from pycaret_server.model_report.pdfdoc import INK4, Document

FEW_ROWS = 500
SIMPLE_RULE_MARGIN = 0.03
SEGMENT_GAP_CLASS = 0.05
SEGMENT_GAP_REG = 0.10
MAX_TEXT = 60

_MONTHS = {
    "es": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    "en": "January February March April May June July August September October November December",
}

S: dict[str, dict[str, str]] = {
    "es": {
        "title": "Informe del modelo: {name}",
        "subtitle": "Explicado en palabras sencillas para quien toma la decisión. Todo lo que aparece viene de datos guardados de este modelo.",
        "h_summary": "En resumen",
        "h_what": "Qué predice y con qué datos",
        "h_good": "Qué tan bueno es",
        "h_weights": "Qué pesa más en sus respuestas",
        "h_worse": "Dónde funciona peor",
        "h_valid": "Cómo se comprobó",
        "h_prep": "Cómo se prepararon los datos",
        "h_risks": "Límites y riesgos",
        "h_next": "Siguiente paso recomendado",
        "h_id": "Ficha del modelo",
        "h_missing": "Secciones no incluidas",
        "missing_intro": "No hay datos guardados para estas secciones, así que no se incluyen: {names}.",
        "page": "Página",
        "footer": "Informe generado automáticamente con plantillas fijas a partir de datos guardados. No es asesoría legal ni financiera. {app}.",
        "task_classification": "clasificar",
        "task_regression": "estimar un número",
        "task_clustering": "agrupar casos parecidos",
        "what_cls": "Predice a qué categoría pertenece cada caso: «{target}» (puede ser {classes}).",
        "what_reg": "Estima el valor numérico de «{target}» para cada caso.",
        "what_cluster": "Agrupa los casos que se parecen entre sí; no hay una respuesta correcta que adivinar.",
        "what_rows": "Aprendió de {rows} filas con {features} columnas de información.",
        "what_rows_only": "Aprendió de {rows} filas.",
        "what_dates": "Los datos van del {a} al {b} (columna «{col}»).",
        "good_cls": "De cada 100 casos acierta unos {acc}.",
        "good_cls_base": " Una regla muy simple (el modelo de referencia que ignora los datos) acertaría {base}.",
        "good_cls_better": " Mejora a la regla simple en {pts} puntos.",
        "good_cls_same": " Es prácticamente igual que la regla simple: con estos datos no aporta valor claro.",
        "good_cls_worse": " Es peor que la regla simple.",
        "good_reg": "El error típico es de unos {mae} (en las mismas unidades que «{target}»): en promedio sus estimaciones se alejan de la realidad en esa cantidad.",
        "good_reg_base": " Responder siempre el promedio se equivocaría en unos {base}.",
        "good_reg_better": " Eso es un {pct} % menos de error.",
        "good_reg_same": " No mejora el error de esa referencia.",
        "good_r2": "Explica aproximadamente el {pct} % de las variaciones de «{target}».",
        "good_sil": "Calidad de la agrupación (silueta): {value}. Va de -1 a 1; cuanto más cerca de 1, más separados y compactos están los grupos.",
        "good_other": "Otras medidas guardadas, explicadas:",
        "good_none": "No hay medidas de calidad guardadas para este modelo.",
        "conf_head": "Qué acierta y qué se le escapa (sobre datos que no usó para aprender):",
        "conf_line": "De cada 100 casos reales «{label}», lo encuentra en {rec}{extra}",
        "conf_miss": " y se le escapan {miss}",
        "conf_prec": "; cuando dice «{label}», acierta {prec} de cada 100.",
        "conf_end": ".",
        "weights_intro": "Estas columnas son las que más influyen. La barra muestra su peso relativo entre las columnas que importan:",
        "dir_up": "Valores más altos de «{col}» empujan la respuesta {to}hacia arriba.",
        "dir_down": "Valores más altos de «{col}» empujan la respuesta {to}hacia abajo.",
        "dir_to": "(hacia «{pos}») ",
        "dir_note": "Dirección observada en los datos de prueba; indica asociación, no causa.",
        "worse_cls": "Al separar los casos por «{col}», el acierto cambia según el grupo: peor en {worst}; mejor en {best}.",
        "worse_reg": "Al separar los casos por «{col}», el error cambia según el grupo: mayor en {worst}; menor en {best}.",
        "worse_same": "Al separar los casos por «{col}», el rendimiento es parecido en todos los grupos con suficientes casos.",
        "group_cls": "«{v}» ({acc} de cada 100, {n} casos)",
        "group_reg": "«{v}» (error {mae}, {n} casos)",
        "valid_split": "Se entrenó con el {tr} % de las filas y se midió con el {te} % restante, que el modelo no vio al aprender.",
        "valid_split_unknown": "Parte de las filas se reservó para medir el modelo sin que las hubiera visto al aprender.",
        "valid_folds": "Además se usó validación cruzada de {k} partes: el modelo se entrena y se prueba varias veces con partes distintas y se promedia el resultado.",
        "valid_cv": "Además se usó validación cruzada (varias pruebas con partes distintas de los datos), y los números de arriba son su promedio.",
        "valid_overfit": "En los datos con los que aprendió obtiene {tr} y en los reservados {ho} ({metric}).",
        "prep_intro": "Antes de entrenar se aplicaron estas transformaciones, en este orden: {steps}.",
        "risk_rows": "Pocas filas: solo hay {rows}; con menos de {few} los resultados son poco estables.",
        "risk_imb": "Datos desbalanceados: la categoría «{minor}» es solo el {pct} % de los casos, así que acertar «en general» puede ocultar fallos en ella.",
        "risk_rare": "Hay categorías con muy pocos ejemplos; el modelo apenas pudo aprender de ellas.",
        "risk_leak": "Posible fuga de información: la columna «{col}» se relaciona de forma sospechosamente fuerte con lo que se predice. Si no se conoce al momento de decidir, el modelo parecerá mejor de lo que es.",
        "risk_overfit": "Sobreajuste: rinde mucho mejor con los datos que ya vio ({tr}) que con datos nuevos ({ho}). Puede fallar más de lo esperado en la práctica.",
        "risk_drift": "Con el tiempo los datos reales cambian. Conviene comparar periódicamente los datos nuevos con los de entrenamiento (deriva de datos) y reentrenar si se alejan.",
        "risk_people": "Si las decisiones afectan a personas (crédito, empleo, salud, seguros), una persona debe revisarlas: el modelo puede equivocarse o tratar peor a ciertos grupos.",
        "risk_none_data": "Con los datos guardados no se detectaron otras alertas.",
        "next_leak": "Revisar primero la columna «{col}» con quien conozca los datos: confirmar que se conoce antes de decidir. Si no, quitarla y volver a entrenar.",
        "next_nogain": "No usar todavía para decidir: no supera con claridad a la referencia simple. Probar con más datos o mejores columnas.",
        "next_overfit": "Probar el modelo con datos nuevos antes de confiar en él; si el resultado cae, reunir más filas o simplificar el modelo.",
        "next_rows": "Reunir más filas y repetir el entrenamiento antes de apoyarse en el resultado.",
        "next_monitor": "El modelo ya está registrado: vigilar su rendimiento y la deriva de datos con regularidad y mantener revisión humana en decisiones importantes.",
        "next_pilot": "Hacer una prueba piloto con datos nuevos, comparar con el método actual y mantener revisión humana antes de ampliar su uso.",
        "id_model": "Modelo",
        "id_algo": "Algoritmo",
        "id_kind": "Origen",
        "id_date": "Fecha",
        "id_trial": "ID del modelo",
        "id_run": "ID de la ejecución",
        "kind_compare": "comparación de modelos",
        "kind_tuned": "ajustado (tuning)",
        "kind_ensembled": "ensamblado",
        "kind_blended": "mezcla (blend)",
        "kind_stacked": "apilado (stack)",
        "kind_calibrated": "calibrado",
        "kind_manual": "manual",
        "m_Accuracy": "exactitud",
        "m_AUC": "AUC",
        "m_Recall": "recall",
        "m_Prec.": "precisión",
        "m_F1": "F1",
        "m_R2": "R2",
        "m_MAE": "MAE",
        "m_MSE": "MSE",
        "m_RMSE": "RMSE",
        "m_MAPE": "MAPE",
        "m_Silhouette": "silueta",
        "sec_what": "qué predice y con qué datos",
        "sec_good": "qué tan bueno es",
        "sec_weights": "qué pesa más",
        "sec_worse": "dónde funciona peor",
        "sec_valid": "cómo se comprobó",
        "sec_prep": "preparación de los datos",
        "truncated": "El informe se acortó por tamaño.",
        "baseline_model": "Este es el modelo de referencia (ignora los datos); no sirve para decidir.",
    },
    "en": {
        "title": "Model report: {name}",
        "subtitle": "Explained in plain words for the person who decides. Everything here comes from data stored for this model.",
        "h_summary": "In short",
        "h_what": "What it predicts and from which data",
        "h_good": "How good it is",
        "h_weights": "What weighs most in its answers",
        "h_worse": "Where it works worse",
        "h_valid": "How it was checked",
        "h_prep": "How the data was prepared",
        "h_risks": "Limits and risks",
        "h_next": "Recommended next step",
        "h_id": "Model card",
        "h_missing": "Sections not included",
        "missing_intro": "No stored data exists for these sections, so they are left out: {names}.",
        "page": "Page",
        "footer": "Report generated automatically from fixed templates and stored data. It is not legal or financial advice. {app}.",
        "task_classification": "classify",
        "task_regression": "estimate a number",
        "task_clustering": "group similar cases",
        "what_cls": 'It predicts which category each case belongs to: "{target}" (it can be {classes}).',
        "what_reg": 'It estimates the numeric value of "{target}" for each case.',
        "what_cluster": "It groups cases that look alike; there is no right answer to guess.",
        "what_rows": "It learned from {rows} rows with {features} columns of information.",
        "what_rows_only": "It learned from {rows} rows.",
        "what_dates": 'The data runs from {a} to {b} (column "{col}").',
        "good_cls": "Out of every 100 cases it gets about {acc} right.",
        "good_cls_base": " A very simple rule (the baseline model that ignores the data) would get {base} right.",
        "good_cls_better": " It beats the simple rule by {pts} points.",
        "good_cls_same": " It is practically the same as the simple rule: with this data it adds no clear value.",
        "good_cls_worse": " It is worse than the simple rule.",
        "good_reg": 'The typical error is about {mae} (in the same units as "{target}"): on average its estimates are off by that amount.',
        "good_reg_base": " Always answering the average would be off by about {base}.",
        "good_reg_better": " That is {pct}% less error.",
        "good_reg_same": " It does not improve on that reference.",
        "good_r2": 'It explains roughly {pct}% of the variation in "{target}".',
        "good_sil": "Quality of the grouping (silhouette): {value}. It runs from -1 to 1; the closer to 1, the more separated and compact the groups.",
        "good_other": "Other stored measures, explained:",
        "good_none": "No quality measures are stored for this model.",
        "conf_head": "What it gets right and what it misses (on data it did not learn from):",
        "conf_line": 'Out of every 100 real "{label}" cases, it finds {rec}{extra}',
        "conf_miss": " and misses {miss}",
        "conf_prec": '; when it says "{label}", it is right {prec} times out of 100.',
        "conf_end": ".",
        "weights_intro": "These columns influence it the most. The bar shows their relative weight among the columns that matter:",
        "dir_up": 'Higher values of "{col}" push the answer {to}up.',
        "dir_down": 'Higher values of "{col}" push the answer {to}down.',
        "dir_to": '(toward "{pos}") ',
        "dir_note": "Direction seen in the test data; it shows association, not cause.",
        "worse_cls": 'Splitting the cases by "{col}", accuracy changes by group: worse for {worst}; better for {best}.',
        "worse_reg": 'Splitting the cases by "{col}", the error changes by group: larger for {worst}; smaller for {best}.',
        "worse_same": 'Splitting the cases by "{col}", performance is similar across all groups with enough cases.',
        "group_cls": '"{v}" ({acc} out of 100, {n} cases)',
        "group_reg": '"{v}" (error {mae}, {n} cases)',
        "valid_split": "It was trained on {tr}% of the rows and measured on the remaining {te}%, which it never saw while learning.",
        "valid_split_unknown": "Part of the rows was set aside to measure the model on data it had not seen while learning.",
        "valid_folds": "Cross-validation with {k} parts was also used: the model is trained and tested several times on different parts and the results are averaged.",
        "valid_cv": "Cross-validation was also used (several tests on different parts of the data), and the figures above are its average.",
        "valid_overfit": "On the data it learned from it scores {tr}, on the reserved data {ho} ({metric}).",
        "prep_intro": "Before training, these transformations were applied, in this order: {steps}.",
        "risk_rows": "Few rows: there are only {rows}; below {few} rows results are not very stable.",
        "risk_imb": 'Unbalanced data: category "{minor}" is only {pct}% of the cases, so being right "overall" can hide failures on it.',
        "risk_rare": "Some categories have very few examples; the model could hardly learn from them.",
        "risk_leak": 'Possible information leak: column "{col}" is suspiciously tied to what is predicted. If it is not known at the moment of deciding, the model will look better than it is.',
        "risk_overfit": "Overfitting: it does much better on data it already saw ({tr}) than on new data ({ho}). It may fail more than expected in practice.",
        "risk_drift": "Real data changes over time. Compare new data with the training data regularly (data drift) and retrain if they move apart.",
        "risk_people": "If decisions affect people (credit, jobs, health, insurance), a person must review them: the model can be wrong or treat some groups worse.",
        "risk_none_data": "No other warnings were found in the stored data.",
        "next_leak": 'First review column "{col}" with someone who knows the data: confirm it is known before deciding. If not, remove it and retrain.',
        "next_nogain": "Do not use it to decide yet: it does not clearly beat the simple baseline. Try more data or better columns.",
        "next_overfit": "Test the model on new data before trusting it; if the result drops, gather more rows or simplify the model.",
        "next_rows": "Gather more rows and train again before relying on the result.",
        "next_monitor": "The model is already registered: watch its performance and data drift regularly and keep human review on important decisions.",
        "next_pilot": "Run a pilot on new data, compare it with the current method and keep human review before widening its use.",
        "id_model": "Model",
        "id_algo": "Algorithm",
        "id_kind": "Origin",
        "id_date": "Date",
        "id_trial": "Model ID",
        "id_run": "Run ID",
        "kind_compare": "model comparison",
        "kind_tuned": "tuned",
        "kind_ensembled": "ensembled",
        "kind_blended": "blend",
        "kind_stacked": "stack",
        "kind_calibrated": "calibrated",
        "kind_manual": "manual",
        "m_Accuracy": "accuracy",
        "m_AUC": "AUC",
        "m_Recall": "recall",
        "m_Prec.": "precision",
        "m_F1": "F1",
        "m_R2": "R2",
        "m_MAE": "MAE",
        "m_MSE": "MSE",
        "m_RMSE": "RMSE",
        "m_MAPE": "MAPE",
        "m_Silhouette": "silhouette",
        "sec_what": "what it predicts and from which data",
        "sec_good": "how good it is",
        "sec_weights": "what weighs most",
        "sec_worse": "where it works worse",
        "sec_valid": "how it was checked",
        "sec_prep": "data preparation",
        "truncated": "The report was shortened because of its size.",
        "baseline_model": "This is the baseline model (it ignores the data); it is not meant to decide anything.",
    },
}


def _clip(text: Any, n: int = MAX_TEXT) -> str:
    s = " ".join(str(text).split())
    return s if len(s) <= n else s[: n - 1] + "..."


class _Tr:
    def __init__(self, lang: str) -> None:
        self.lang = lang
        self.s = S[lang]

    def __call__(self, key: str, **kw: Any) -> str:
        return self.s[key].format(**kw)

    def s2(self, key: str, **kw: Any) -> str:
        return X.S2[self.lang][key].format(**kw)

    def clip(self, text: Any, n: int = MAX_TEXT) -> str:
        return _clip(text, n)

    def num(self, x: float, digits: int | None = None) -> str:
        if digits is None:
            a = abs(x)
            digits = 0 if a >= 100 else 1 if a >= 10 else 2
        out = f"{x:,.{digits}f}"
        if self.lang == "es":
            return out.translate(str.maketrans(",.", ".,"))
        return out

    def pts(self, x: float) -> str:
        return str(round(x * 100))

    def metric(self, name: str) -> str:
        return self.s.get(f"m_{name}", name)


def _good(t: _Tr, f: dict[str, Any]) -> list[str] | None:
    m, base, task, target = f["metrics"], f.get("baseline_metrics") or {}, f["task"], f["target"]
    paras: list[str] = []
    if task == "classification" and "Accuracy" in m:
        txt = t("good_cls", acc=t.pts(m["Accuracy"]))
        if "Accuracy" in base and not f["is_baseline"]:
            txt += t("good_cls_base", base=t.pts(base["Accuracy"]))
            gap = m["Accuracy"] - base["Accuracy"]
            if gap < -0.005:
                txt += t("good_cls_worse")
            elif gap < SIMPLE_RULE_MARGIN:
                txt += t("good_cls_same")
            else:
                txt += t("good_cls_better", pts=t.pts(gap))
        paras.append(txt)
    elif task == "regression" and "MAE" in m:
        txt = t("good_reg", mae=t.num(m["MAE"]), target=_clip(target))
        if "MAE" in base and not f["is_baseline"] and base["MAE"] > 0:
            txt += t("good_reg_base", base=t.num(base["MAE"]))
            gain = 1 - m["MAE"] / base["MAE"]
            txt += (
                t("good_reg_better", pct=round(gain * 100)) if gain > 0.03 else t("good_reg_same")
            )
        paras.append(txt)
        if "R2" in m:
            paras.append(t("good_r2", pct=round(max(0.0, m["R2"]) * 100), target=_clip(target)))
    elif "Silhouette" in m:
        paras.append(t("good_sil", value=t.num(m["Silhouette"])))
    return paras or None


def _measures(t: _Tr, f: dict[str, Any]) -> list[str]:
    m = f["metrics"]
    return X.explained_measures(t, m, set())


def _confusion(t: _Tr, f: dict[str, Any]) -> list[str]:
    conf = ((f.get("diag") or {}).get("confusion")) or {}
    lines = []
    for c in conf.get("classes", []):
        if c["recall"] is None:
            continue
        miss = ""
        if c["recall"] < 1:
            miss = t("conf_miss", miss=t.pts(1 - c["recall"]))
        line = t("conf_line", label=_clip(c["label"]), rec=t.pts(c["recall"]), extra=miss)
        if c["precision"] is not None:
            lines.append(line + t("conf_prec", label=_clip(c["label"]), prec=t.pts(c["precision"])))
        else:
            lines.append(line + t("conf_end"))
    return lines


def _importance(f: dict[str, Any]) -> list[tuple[str, float]]:
    rows = ((f.get("explain") or {}).get("importance")) or []
    pos = [(str(r["column"]), float(r["mean"])) for r in rows if r.get("mean", 0) and r["mean"] > 0]
    total = sum(v for _, v in pos)
    return [(c, v / total) for c, v in pos[:6]] if total > 0 else []


def _segment(t: _Tr, f: dict[str, Any]) -> str | None:
    diag = f.get("diag") or {}
    seg = diag.get("segment")
    if not seg:
        return None
    cls = diag.get("score_name") == "accuracy"
    groups = seg["groups"]
    worst, best = groups[0], seg["best"]
    col = _clip(seg["column"])
    gap = abs(worst["score"] - best["score"])
    scale = 1.0 if cls else max(abs(diag.get("overall") or 0), 1e-12)
    if gap / scale < (SEGMENT_GAP_CLASS if cls else SEGMENT_GAP_REG):
        return t("worse_same", col=col)

    def fmt(g: dict[str, Any]) -> str:
        if cls:
            return t("group_cls", v=_clip(g["value"], 30), acc=t.pts(g["score"]), n=g["n"])
        return t("group_reg", v=_clip(g["value"], 30), mae=t.num(g["score"]), n=g["n"])

    return t(
        "worse_cls" if cls else "worse_reg",
        col=col,
        worst=", ".join(fmt(g) for g in groups[:2]),
        best=fmt(best),
    )


def _risks(t: _Tr, f: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    out: list[str] = []
    flags: dict[str, Any] = {}
    rows = f.get("n_rows")
    if f["task"] == "time_series":
        cyc = X.forecast_few_cycles(t, f)
        if cyc:
            out.append(cyc)
            flags["few_rows"] = True
    elif rows is not None and rows < FEW_ROWS:
        out.append(t("risk_rows", rows=rows, few=FEW_ROWS))
        flags["few_rows"] = True
    for w in f.get("warnings", []):
        p = w.get("params") or {}
        if w["kind"] == "class_imbalance" and "minority" in p:
            out.append(
                t("risk_imb", minor=_clip(p["minority"]), pct=t.num(float(p["minority_pct"]), 1))
            )
            flags["imbalance"] = True
        elif w["kind"] == "rare_class":
            out.append(t("risk_rare"))
        elif w["kind"] == "possible_leakage" and w.get("column"):
            out.append(t("risk_leak", col=_clip(w["column"])))
            flags.setdefault("leak", _clip(w["column"]))
    ov = (f.get("explain") or {}).get("overfit") or {}
    if ov.get("flagged"):
        out.append(t("risk_overfit", tr=t.num(ov["train"]), ho=t.num(ov["holdout"])))
        flags["overfit"] = True
    out.append(t("risk_drift"))
    out.append(t("risk_people"))
    return out, flags


def _next(t: _Tr, f: dict[str, Any], flags: dict[str, Any]) -> str:
    m, base = f["metrics"], f.get("baseline_metrics") or {}
    if "leak" in flags:
        return t("next_leak", col=flags["leak"])
    if f["task"] == "classification" and "Accuracy" in m and "Accuracy" in base:
        if m["Accuracy"] - base["Accuracy"] < SIMPLE_RULE_MARGIN:
            return t("next_nogain")
    if f["task"] == "time_series" and X.forecast_worse_than_rule(f):
        return t.s2("next_fc_worse")
    if flags.get("overfit"):
        return t("next_overfit")
    if flags.get("few_rows"):
        return t("next_rows")
    if f["task"] == "time_series":
        if X.forecast_worse_than_rule(f):
            return t.s2("next_fc_worse")
        units = ((f.get("forecast") or {}).get("unit")) or ""
        return t.s2("next_fc", units=t.s2(f"u_{units}") if units else ("periodos" if t.lang == "es" else "periods"))
    if f["task"] == "anomaly":
        return t.s2("next_an")
    if f["task"] == "clustering":
        return t.s2("next_cl")
    return t("next_monitor") if f.get("promoted") else t("next_pilot")


def _date(t: _Tr, iso: str | None, short: bool = False) -> str | None:
    if not iso:
        return None
    if short:
        return iso[:10]
    try:
        y, mo, d = (int(x) for x in iso[:10].split("-"))
        month = _MONTHS[t.lang].split()[mo - 1]
    except (ValueError, IndexError):
        return iso
    return f"{d} de {month} de {y}" if t.lang == "es" else f"{month} {d}, {y}"




def X_what(t: _Tr, task: str, target: str | None) -> str:  # noqa: N802
    label = t.s2(f"task_{task}") if f"task_{task}" in X.S2[t.lang] else t.s2("task_other")
    if target:
        return t.s2("what_task_target", task=label, target=_clip(target))
    return t.s2("what_task", task=label)


def _display_name(t: _Tr, f: dict[str, Any]) -> str:
    """A name a boss can read: the user's own label, else the catalogue name."""
    label = f.get("model_name")
    if label and label != f.get("model_id") and not looks_internal(label):
        return _clip(label, 50)
    algo = algorithm_name(f.get("task") or "", str(f.get("model_id")), t.lang)
    if algo:
        return _clip(algo, 50)
    return "Modelo" if t.lang == "es" else "Model"


def _what(t: _Tr, f: dict[str, Any]) -> list[str]:
    task, target = f["task"], f.get("target")
    what: list[str] = []
    classes = f.get("classes") or []
    if task == "classification" and target:
        names = ", ".join(f'"{_clip(c["value"], 24)}"' for c in classes[:6])
        if len(classes) > 6:
            names += ", ..."
        what.append(
            t("what_cls", target=_clip(target), classes=names)
            if names
            else X_what(t, "classification", target)
        )
    elif task == "regression" and target:
        what.append(t("what_reg", target=_clip(target)))
    elif task == "clustering":
        what.append(t.s2("cl_what"))
    elif task == "anomaly":
        what.append(t.s2("an_what"))
    elif task == "time_series":
        what.extend(X.forecast_what(t, f, lambda iso, short=False: _date(t, iso, short)))
    elif task:
        what.append(X_what(t, task, target))
    rows, feats = f.get("n_rows"), f.get("n_features")
    if rows and task != "time_series":
        if task in ("anomaly", "clustering") and feats:
            key = "an_rows" if task == "anomaly" else "cl_rows"
            what.append(t.s2(key, rows=rows, features=feats))
        elif feats:
            what.append(t("what_rows", rows=rows, features=feats))
        else:
            what.append(t("what_rows_only", rows=rows))
    dr = f.get("date_range")
    if dr and task in ("classification", "regression"):
        what.append(t("what_dates", a=dr["min"], b=dr["max"], col=_clip(dr["column"])))
    return what


def _validation(t: _Tr, f: dict[str, Any]) -> list[str]:
    task = f["task"]
    if task in ("anomaly", "clustering"):
        return [t.s2("v_none")]
    valid: list[str] = []
    ts = f.get("train_size")
    if task == "time_series":
        if f.get("folds"):
            valid.append(t.s2("fc_check", k=f["folds"]))
        return valid
    if ts and 0 < ts < 1:
        valid.append(t("valid_split", tr=round(ts * 100), te=round((1 - ts) * 100)))
    elif f.get("metrics") or f.get("explain"):
        valid.append(t("valid_split_unknown"))
    if f.get("folds"):
        valid.append(t("valid_folds", k=f["folds"]))
    elif f.get("metrics"):
        valid.append(t("valid_cv"))
    ov = (f.get("explain") or {}).get("overfit") or {}
    if ov.get("train") is not None and ov.get("holdout") is not None:
        valid.append(
            t(
                "valid_overfit",
                tr=t.num(ov["train"]),
                ho=t.num(ov["holdout"]),
                metric=t.metric(str(ov.get("metric", ""))),
            )
        )
    return valid


PREPARED_BY = {"en": "Prepared by {agency}", "es": "Preparado por {agency}"}


def _compose(
    facts: dict[str, Any],
    lang: str,
    app_name: str,
    compact: bool,
    white_label: dict[str, Any] | None = None,
) -> Document:
    t = _Tr(lang)
    brand = app_name[:1].upper() + app_name[1:]
    footer_app = brand
    extra: dict[str, Any] = {}
    if white_label:
        # Agency mode: the client's name, colour and logo replace the product's.
        brand = str(white_label["client_name"])[:60]
        footer_app = (
            PREPARED_BY[lang].format(agency=str(white_label["agency_name"])[:60])
            if white_label.get("agency_name")
            else brand
        )
        extra = {
            "accent": white_label.get("color"),
            "logo": white_label.get("logo"),
            "white_label": True,
        }
    name = _display_name(t, facts)
    doc = Document(
        title=t("title", name=name),
        brand=brand,
        footer_note=t("footer", app=footer_app),
        page_label=t("page"),
        compact=compact,
        **extra,
    )
    doc.title_block(t("title", name=name), t("subtitle"))
    missing: list[str] = []
    task = facts["task"]
    supervised = task in ("classification", "regression")
    risks, flags = _risks(t, facts)

    def date(iso: str | None, short: bool = False) -> str | None:
        return _date(t, iso, short)

    if facts.get("is_baseline"):
        doc.heading(t("h_summary"))
        doc.paragraph(t("baseline_model"))

    what = _what(t, facts)
    if what:
        doc.heading(
            t.s2("h_fc_what")
            if task == "time_series"
            else t.s2("h_what_task")
            if task in ("anomaly", "clustering")
            else t("h_what")
        )
        for p in what:
            doc.paragraph(p)

    if supervised:
        good = _good(t, facts)
        doc.heading(t("h_good"))
        if good:
            for p in good:
                doc.paragraph(p)
            conf = _confusion(t, facts)
            if conf:
                doc.paragraph(t("conf_head"), bold=True)
                doc.bullets(conf)
            measures = _measures(t, facts)
            if measures:
                doc.paragraph(t("good_other"))
                doc.bullets(measures)
        else:
            doc.paragraph(t("good_none"))
            missing.append(t("sec_good"))

        imp = _importance(facts)
        if imp:
            doc.heading(t("h_weights"))
            doc.paragraph(t("weights_intro"))
            top = imp[0][1]
            doc.bars([(_clip(c, 28), v / top, f"{round(v * 100)} %") for c, v in imp])
            dirs = (facts.get("diag") or {}).get("directions") or {}
            pos = (facts.get("diag") or {}).get("positive")
            to = t("dir_to", pos=_clip(pos)) if pos else ""
            lines = [
                t("dir_up" if dirs[c] == "up" else "dir_down", col=_clip(c), to=to)
                for c, _ in imp
                if c in dirs
            ]
            if lines:
                doc.bullets(lines)
                doc.note(t("dir_note"))
        else:
            missing.append(t("sec_weights"))
        seg = _segment(t, facts)
        if seg:
            doc.heading(t("h_worse"))
            doc.paragraph(seg)
        else:
            missing.append(t("sec_worse"))
        XF.fairness_section(t, doc, facts)
    elif task == "time_series":
        good = X.forecast_good(t, facts)
        if good:
            doc.heading(t.s2("h_fc_good"))
            for p in good:
                doc.paragraph(p)
        else:
            missing.append(t("sec_good"))
        X.forecast_chart(t, doc, facts, date)
    elif task == "anomaly":
        X.anomaly_sections(t, doc, facts)
    elif task == "clustering":
        X.cluster_sections(t, doc, facts)

    if task == "classification":
        X.decision_section(t, doc, facts)

    valid = _validation(t, facts)
    if valid:
        doc.heading(t("h_valid"))
        for p in valid:
            doc.paragraph(p)
    elif supervised:
        missing.append(t("sec_valid"))

    steps = [n for n in (step_name(s, lang) for s in facts.get("steps", [])) if n]
    steps = list(dict.fromkeys(steps))
    if steps:
        doc.heading(t("h_prep"))
        doc.paragraph(t("prep_intro", steps="; ".join(steps)))

    doc.heading(t("h_risks"))
    doc.bullets(risks)

    doc.heading(t("h_next"))
    doc.paragraph(_next(t, facts, flags))

    rows = [(t("id_model"), name)]
    algo = algorithm_name(task, str(facts.get("model_id")), lang)
    if algo and _clip(algo, 50) != name:
        rows.append((t.s2("id_algo"), _clip(algo, 50)))
    kind = f"kind_{facts.get('kind') or 'compare'}"
    if kind in X.S2[lang]:
        rows.append((t.s2("id_how"), t.s2(kind)))
    when = date(facts.get("date"))
    if when:
        rows.append((t("id_date"), when))
    doc.ensure_room(60 + 20 * len(rows))
    doc.heading(t("h_id"))
    doc.key_values(rows)
    tech = t.s2("tech", trial=facts["trial_id"], run=facts["run_id"])
    doc.paragraph(tech, size=7.5, color=INK4)
    if missing:
        doc.note(t.s2("missing_line", names=", ".join(missing)), size=8)
    if doc.truncated:
        doc.note(t("truncated"))
    return doc


def build(
    facts: dict[str, Any],
    lang: str,
    app_name: str,
    white_label: dict[str, Any] | None = None,
) -> Document:
    """Lay out the report for ``facts`` in ``lang`` (``es`` or ``en``).

    A second page that is nearly empty is avoided by laying the report out
    again a little tighter.
    """
    doc = _compose(facts, lang, app_name, compact=False, white_label=white_label)
    if len(doc.pages) > 1 and doc.fill_of_last_page() < 0.3:
        tight = _compose(facts, lang, app_name, compact=True, white_label=white_label)
        if len(tight.pages) < len(doc.pages):
            return tight
    return doc
