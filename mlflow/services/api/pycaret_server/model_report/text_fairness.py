"""The "fairness between groups" section of the model report (es / en).

Every number comes from the analysis stored on the trial; nothing is
recomputed here. Only Windows-1252 characters are used (the PDF font).
"""

from __future__ import annotations

from typing import Any

from pycaret_server.model_report.pdfdoc import Document

MAX_ATTRIBUTES_SHOWN = 3
MAX_GROUPS_SHOWN = 6
MAX_LIST = 4

#: Metrics whose value is a difference of rates: shown as percentage points.
_POINTS = {
    "demographic_parity_difference",
    "equal_opportunity_difference",
    "equalized_odds_difference",
    "error_rate_gap",
}
_ORDER = [
    "demographic_parity_difference",
    "demographic_parity_ratio",
    "equal_opportunity_difference",
    "equalized_odds_difference",
    "error_rate_gap",
    "mean_error_gap",
    "error_ratio",
]

F: dict[str, dict[str, str]] = {
    "es": {
        "h": "Equidad entre grupos",
        "intro": "Se comparó cómo se comporta el modelo con distintos grupos de personas, usando solo las {rows} filas de prueba que no vio al entrenar. Atributos analizados: {cols}. Análisis del {date}.",
        "intro_nodate": "Se comparó cómo se comporta el modelo con distintos grupos de personas, usando solo las {rows} filas de prueba que no vio al entrenar. Atributos analizados: {cols}.",
        "pos": "Se considera resultado favorable (seleccionado) «{pos}».",
        "attr_ok": "«{col}»: no se ven diferencias importantes entre grupos.",
        "attr_review": "«{col}»: hay diferencias que conviene revisar.",
        "attr_risk": "«{col}»: hay diferencias grandes entre grupos (riesgo).",
        "attr_unknown": "«{col}»: no hay suficientes filas por grupo para sacar conclusiones.",
        "g_cls": "«{v}»: {n} filas; seleccionados {sel} %; acierto {acc} %",
        "g_cls_nosel": "«{v}»: {n} filas",
        "g_reg": "«{v}»: {n} filas; error medio {me}; error absoluto medio {mae}",
        "g_small": " (muy pocas filas: no se compara)",
        "m_demographic_parity_difference": "Diferencia de selección entre grupos",
        "m_demographic_parity_ratio": "Razón de selección (regla del 80 %)",
        "m_equal_opportunity_difference": "Diferencia en aciertos de los casos positivos reales",
        "m_equalized_odds_difference": "Diferencia en aciertos y falsas alarmas",
        "m_error_rate_gap": "Diferencia en la tasa de error",
        "m_mean_error_gap": "Diferencia de sesgo (en veces el error típico)",
        "m_error_ratio": "Veces que se equivoca más el peor grupo",
        "v_ok": "bien",
        "v_review": "revisar",
        "v_risk": "riesgo",
        "v_unknown": "sin datos",
        "metric_line": "{name}: {val} ({verdict}). {thr}",
        "thr_max": "Bien hasta {ok}, revisar hasta {rev}.",
        "thr_min": "Bien desde {ok}, revisar desde {rev}.",
        "pts": "{x} puntos",
        "four_fifths_fail": "No cumple la regla de los cuatro quintos: el grupo menos seleccionado queda por debajo del 80 % del más seleccionado.",
        "w_small": "Grupos con menos de {min} filas ({groups}): se muestran, pero no se sacan conclusiones de ellos.",
        "w_limited": "Grupos con menos de {rows} filas ({groups}): las cifras son poco fiables.",
        "w_nocomp": "Hay menos de dos grupos con filas suficientes: no se puede comparar.",
        "w_input": "El modelo usa directamente este atributo como dato de entrada.",
        "w_proxies": "Columnas muy ligadas a este atributo que pueden actuar como sustituto: {cols}.",
        "mit_head": "Qué se puede hacer",
        "mit_remove_proxies": "Quitar o revisar las columnas sustitutas ({cols}) y volver a medir. Quitar solo el atributo protegido no basta si hay sustitutos.",
        "mit_remove_protected_input": "Probar el modelo sin este atributo como dato de entrada y volver a medir.",
        "mit_per_group_thresholds": "Usar un umbral de decisión distinto por grupo podría reducir la diferencia, pero puede ser ilegal en decisiones sobre personas: pida asesoría jurídica antes. Aquí solo se estimó el efecto; no se aplicó.",
        "mit_collect_more_data": "Reunir más datos de los grupos con pocas filas.",
        "mit_check_labels": "Revisar si los resultados históricos con que se entrenó ya reflejan un trato desigual.",
        "mit_human_review": "Mantener una revisión humana de las decisiones que afecten a personas.",
        "what_if": "Con un umbral por grupo (solo simulado), la diferencia de selección pasaría de {a} a {b} y el acierto total de {c} % a {d} %.",
        "eu": "Aviso: en la Unión Europea, usar un modelo así para decisiones sobre personas en crédito, empleo, seguros, educación o servicios esenciales se considera de alto riesgo según el Reglamento de IA (AI Act). Exige gestión de riesgos, datos representativos, supervisión humana y documentación. Esta medición ayuda, pero no sustituye una evaluación jurídica.",
        "missing_attr": "No hay datos guardados de este atributo.",
    },
    "en": {
        "h": "Fairness between groups",
        "intro": "We compared how the model behaves for different groups of people, using only the {rows} test rows it did not see in training. Attributes analysed: {cols}. Analysis of {date}.",
        "intro_nodate": "We compared how the model behaves for different groups of people, using only the {rows} test rows it did not see in training. Attributes analysed: {cols}.",
        "pos": "The favourable (selected) outcome is taken to be \"{pos}\".",
        "attr_ok": "\"{col}\": no important differences between groups.",
        "attr_review": "\"{col}\": there are differences worth reviewing.",
        "attr_risk": "\"{col}\": there are large differences between groups (risk).",
        "attr_unknown": "\"{col}\": not enough rows per group to draw conclusions.",
        "g_cls": "\"{v}\": {n} rows; selected {sel} %; accuracy {acc} %",
        "g_cls_nosel": "\"{v}\": {n} rows",
        "g_reg": "\"{v}\": {n} rows; mean error {me}; mean absolute error {mae}",
        "g_small": " (too few rows: not compared)",
        "m_demographic_parity_difference": "Selection difference between groups",
        "m_demographic_parity_ratio": "Selection ratio (80 % rule)",
        "m_equal_opportunity_difference": "Difference in hits among real positive cases",
        "m_equalized_odds_difference": "Difference in hits and false alarms",
        "m_error_rate_gap": "Difference in error rate",
        "m_mean_error_gap": "Bias difference (in times the typical error)",
        "m_error_ratio": "Times the worst group errs more",
        "v_ok": "ok",
        "v_review": "review",
        "v_risk": "risk",
        "v_unknown": "no data",
        "metric_line": "{name}: {val} ({verdict}). {thr}",
        "thr_max": "Fine up to {ok}, review up to {rev}.",
        "thr_min": "Fine from {ok}, review from {rev}.",
        "pts": "{x} points",
        "four_fifths_fail": "Fails the four-fifths rule: the least selected group is below 80 % of the most selected one.",
        "w_small": "Groups with fewer than {min} rows ({groups}): shown, but no conclusions are drawn from them.",
        "w_limited": "Groups with fewer than {rows} rows ({groups}): the figures are not very reliable.",
        "w_nocomp": "Fewer than two groups have enough rows: no comparison is possible.",
        "w_input": "The model uses this attribute directly as an input.",
        "w_proxies": "Columns closely tied to this attribute that can act as a stand-in: {cols}.",
        "mit_head": "What can be done",
        "mit_remove_proxies": "Remove or review the stand-in columns ({cols}) and measure again. Removing only the protected attribute is not enough when stand-ins exist.",
        "mit_remove_protected_input": "Try the model without this attribute as an input and measure again.",
        "mit_per_group_thresholds": "A different decision threshold per group could reduce the gap, but it may be illegal for decisions about people: get legal advice first. Here only the effect was estimated; nothing was applied.",
        "mit_collect_more_data": "Collect more data for the groups with few rows.",
        "mit_check_labels": "Check whether the historical outcomes it learned from already reflect unequal treatment.",
        "mit_human_review": "Keep a human review of decisions that affect people.",
        "what_if": "With a threshold per group (simulated only), the selection difference would go from {a} to {b} and overall accuracy from {c} % to {d} %.",
        "eu": "Notice: in the European Union, using a model like this for decisions about people in credit, hiring, insurance, education or essential services is classed as high risk under the AI Act. It requires risk management, representative data, human oversight and documentation. This measurement helps, but it does not replace a legal assessment.",
        "missing_attr": "No stored data for this attribute.",
    },
}


class _F:
    def __init__(self, t: Any) -> None:
        self.t = t
        self.s = F[t.lang]

    def __call__(self, key: str, **kw: Any) -> str:
        return self.s[key].format(**kw)

    def value(self, metric: str, v: float) -> str:
        if metric in _POINTS:
            return self("pts", x=self.t.pts(v))
        return self.t.num(v, 2)


def _group_lines(f: _F, task: str, groups: list[dict[str, Any]]) -> list[str]:
    t = f.t
    out = []
    for g in groups[:MAX_GROUPS_SHOWN]:
        v = t.clip(g.get("value"), 30)
        if task == "classification":
            if g.get("selection_rate") is None or g.get("accuracy") is None:
                line = f("g_cls_nosel", v=v, n=g["n"])
            else:
                line = f(
                    "g_cls",
                    v=v,
                    n=g["n"],
                    sel=t.pts(g["selection_rate"]),
                    acc=t.pts(g["accuracy"]),
                )
        else:
            line = f(
                "g_reg", v=v, n=g["n"], me=t.num(g["mean_error"]), mae=t.num(g["mae"])
            )
        out.append(line + (f("g_small") if g.get("small") else ""))
    return out


def _metric_lines(f: _F, disp: dict[str, Any]) -> list[str]:
    out = []
    for key in _ORDER:
        d = disp.get(key)
        if not d or d.get("value") is None:
            continue
        th = d["threshold"]
        thr = f(
            "thr_max" if th["kind"] == "max" else "thr_min",
            ok=f.value(key, th["ok"]),
            rev=f.value(key, th["review"]),
        )
        out.append(
            f(
                "metric_line",
                name=f(f"m_{key}"),
                val=f.value(key, d["value"]),
                verdict=f(f"v_{d['verdict']}"),
                thr=thr,
            )
        )
    return out


def _warning_lines(f: _F, warnings: list[dict[str, Any]]) -> list[str]:
    t = f.t
    out = []
    for w in warnings:
        p = w.get("params") or {}
        groups = ", ".join(t.clip(g, 20) for g in (p.get("groups") or [])[:MAX_LIST])
        cols = ", ".join(t.clip(c, 24) for c in (p.get("columns") or [])[:MAX_LIST])
        kind = w.get("kind")
        if kind == "small_groups":
            out.append(f("w_small", min=p.get("min_rows"), groups=groups))
        elif kind == "limited_groups":
            out.append(f("w_limited", rows=p.get("rows"), groups=groups))
        elif kind == "no_comparison":
            out.append(f("w_nocomp"))
        elif kind == "protected_is_input":
            out.append(f("w_input"))
        elif kind == "proxies":
            out.append(f("w_proxies", cols=cols))
    return out


def _mitigation_lines(f: _F, items: list[dict[str, Any]]) -> list[str]:
    t = f.t
    out = []
    for m in items:
        kind = str(m.get("kind"))
        key = f"mit_{kind}"
        if key not in f.s:
            continue
        cols = ", ".join(t.clip(c, 24) for c in ((m.get("params") or {}).get("columns") or [])[:MAX_LIST])
        out.append(f(key, cols=cols))
    return out


def fairness_section(t: Any, doc: Document, facts: dict[str, Any]) -> bool:
    """Write the section when an analysis is stored; return whether it was written."""
    fa = facts.get("fairness")
    attrs = (fa or {}).get("attributes") or []
    if not attrs:
        return False
    f = _F(t)
    task = facts.get("task")
    cols = ", ".join(t.clip(a.get("column"), 24) for a in attrs)
    rows = fa.get("rows_scored")
    date = str(fa.get("computed_at") or "")[:10]
    doc.heading(f("h"))
    if date:
        doc.paragraph(f("intro", rows=rows, cols=cols, date=date))
    else:
        doc.paragraph(f("intro_nodate", rows=rows, cols=cols))
    if task == "classification" and fa.get("positive_class") is not None:
        doc.paragraph(f("pos", pos=t.clip(fa["positive_class"], 30)))
    for a in attrs[:MAX_ATTRIBUTES_SHOWN]:
        col = t.clip(a.get("column"), 30)
        doc.paragraph(f(f"attr_{a.get('overall', 'unknown')}", col=col), bold=True)
        doc.bullets(_group_lines(f, task, a.get("groups") or []))
        lines = _metric_lines(f, a.get("disparities") or {})
        ratio = (a.get("disparities") or {}).get("demographic_parity_ratio") or {}
        if ratio.get("four_fifths_pass") is False:
            lines.append(f("four_fifths_fail"))
        if lines:
            doc.bullets(lines, size=9)
        wl = _warning_lines(f, a.get("warnings") or [])
        if wl:
            doc.bullets(wl, size=9)
        wi = a.get("what_if")
        if wi and None not in (
            wi.get("demographic_parity_difference_before"),
            wi.get("demographic_parity_difference_after"),
            wi.get("accuracy_before"),
            wi.get("accuracy_after"),
        ):
            doc.note(
                f(
                    "what_if",
                    a=f.value("demographic_parity_difference", wi["demographic_parity_difference_before"]),
                    b=f.value("demographic_parity_difference", wi["demographic_parity_difference_after"]),
                    c=t.pts(wi["accuracy_before"]),
                    d=t.pts(wi["accuracy_after"]),
                ),
                size=8.5,
            )
        ml = _mitigation_lines(f, a.get("mitigations") or [])
        if ml:
            doc.paragraph(f("mit_head"), bold=True)
            doc.bullets(ml, size=9)
    doc.note(f("eu"), size=8.5)
    return True
