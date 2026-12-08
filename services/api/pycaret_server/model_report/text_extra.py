"""Templates and sections for forecasting, anomaly and clustering reports.

Same rules as :mod:`text`: fixed sentences filled with stored values; a
sentence whose value is not stored is not written. Only Windows-1252 characters.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.model_report.pdfdoc import Document

SAME_MARGIN = 0.03  # within 3 % of the simple rule counts as "the same"
FEW_CYCLES = 3
MAX_SHOWN = 12

S2: dict[str, dict[str, str]] = {
    "es": {
        "task_time_series": "pronosticar una serie en el tiempo",
        "task_anomaly": "detectar filas inusuales",
        "task_clustering": "agrupar casos parecidos",
        "task_classification": "clasificar",
        "task_regression": "estimar un número",
        "task_other": "analizar los datos",
        "what_task": "Tarea: {task}.",
        "what_task_target": "Tarea: {task}. Columna objetivo: «{target}».",
        # forecast
        "h_fc_what": "Qué pronostica",
        "h_what_task": "Qué hace",
        "fc_what": "Pronostica «{target}» {by}.",
        "fc_what_rows": "Pronostica «{target}» siguiendo el orden de las filas.",
        "fc_data": "Usó {n} {units} de historia, del {a} al {b}.",
        "fc_data_n": "Usó {n} observaciones de historia.",
        "fc_horizon": "Mira hacia adelante {h} {units}.",
        "fc_test": "Los últimos {h} {units} (del {a} al {b}) se reservaron: el modelo no los vio al aprender.",
        "fc_test_n": "Los últimos {h} periodos se reservaron: el modelo no los vio al aprender.",
        "h_fc_good": "Qué tan bueno es",
        "fc_err_pct": "En las pruebas con datos pasados, en promedio se equivoca en {mae} (en las mismas unidades que «{target}»), es decir, un {pct} % de error.",
        "fc_err": "En las pruebas con datos pasados, en promedio se equivoca en {mae} (en las mismas unidades que «{target}»).",
        "fc_err_only_pct": "En las pruebas con datos pasados, en promedio se equivoca un {pct} %.",
        "fc_vs_better": "Frente a {rule} se equivoca un {pct} % menos.",
        "fc_vs_same": "Frente a {rule} el error es prácticamente igual: no aporta una mejora clara.",
        "fc_vs_worse": "Frente a {rule} se equivoca un {pct} % más: es peor que esa regla simple.",
        "rule_naive": "repetir el último valor conocido",
        "rule_snaive": "repetir {same}",
        "same_month": "lo del mismo mes del año anterior",
        "same_quarter": "lo del mismo trimestre del año anterior",
        "same_week": "lo de la misma semana del año anterior",
        "same_day": "lo del mismo día de la semana anterior",
        "same_hour": "lo de la misma hora del día anterior",
        "same_other": "lo ocurrido en el mismo punto del ciclo anterior",
        "fc_mase": "Otra medida, MASE ({v}), compara su error con el de repetir lo ya visto; por debajo de 1 es mejor que esa regla simple.",
        "fc_cover": "Además del valor esperado da un rango probable (intervalo de predicción): en esas pruebas, el valor real cayó dentro de ese rango en {pct} de cada 100 puntos.",
        "h_fc_chart": "Historia, realidad y pronóstico",
        "fc_chart_note": "Gris: historia. Negro: lo que ocurrió en el periodo reservado. Azul: lo que pronosticó el modelo para ese mismo periodo.",
        "fc_leg_hist": "Historia",
        "fc_leg_real": "Real (reservado)",
        "fc_leg_fc": "Pronóstico",
        "fc_check": "Se comprobó con {k} pruebas sucesivas en el tiempo: el modelo aprende con el pasado y se evalúa en el tramo siguiente, y se promedia el resultado.",
        "risk_cycles": "Poca historia: solo hay {cycles} ciclos completos de {season} {units}; con menos de {few} ciclos el patrón de temporada es poco fiable.",
        "next_fc_worse": "No usar todavía para decidir: no supera con claridad a una regla simple de repetir lo anterior. Probar con más historia.",
        "next_fc": "Comparar el pronóstico con lo que ocurra en los próximos {units} y volver a entrenar cuando lleguen datos nuevos; mantener revisión humana en decisiones importantes.",
        "by_month": "mes a mes",
        "by_day": "día a día",
        "by_week": "semana a semana",
        "by_quarter": "trimestre a trimestre",
        "by_year": "año a año",
        "by_hour": "hora a hora",
        "u_month": "meses",
        "u_day": "días",
        "u_week": "semanas",
        "u_quarter": "trimestres",
        "u_year": "años",
        "u_hour": "horas",
        # anomaly
        "an_what": "Busca filas inusuales: casos que se alejan de lo normal en los datos. No hay una respuesta correcta que adivinar.",
        "an_rows": "Revisó {rows} filas con {features} columnas de información.",
        "h_an_result": "Qué encontró",
        "an_count": "Marca {k} de {n} filas como inusuales ({pct} %).",
        "an_count_sample": "En una muestra de {n} filas (de {total}) marca {k} como inusuales ({pct} %).",
        "an_none": "No marca ninguna fila como inusual.",
        "an_expected": "El modelo se configuró esperando cerca de un {pct} % de filas inusuales.",
        "an_score": "Cada fila recibe una puntuación de qué tan inusual es (más alta, más inusual; va de {lo} a {hi}). Se marcan las que superan {thr}.",
        "an_traits": "Las filas marcadas destacan sobre todo por estas columnas:",
        "an_trait": "«{col}»: {fl} en las marcadas frente a {ty} en el resto (valor central)",
        "an_examples": "Las filas más inusuales (solo columnas numéricas de entrada, sin identificadores):",
        "an_example": "Fila {i}: {parts}",
        "an_part": "«{col}» vale {v} (lo habitual: {ty})",
        "h_an_quality": "Qué tan bueno es",
        "an_noacc": "No se puede dar un porcentaje de acierto: no hay respuestas conocidas con las que comparar. Lo que marca el modelo son casos a revisar, no fraudes ni errores confirmados.",
        "h_an_todo": "Qué hacer con las filas marcadas",
        "an_todo1": "Que las revise una persona que conozca el negocio, empezando por las más inusuales.",
        "an_todo2": "Confirmar cuáles tienen una explicación normal (por ejemplo, una venta grande legítima) y cuáles no.",
        "an_todo3": "No tomar acciones automáticas sobre personas o clientes solo por esta marca.",
        "next_an": "Revisar con alguien del negocio una muestra de las filas marcadas y anotar cuántas eran realmente un problema; con eso se puede ajustar qué tan estricto debe ser el modelo.",
        # clustering
        "cl_what": "Agrupa los casos que se parecen entre sí; no hay una respuesta correcta que adivinar.",
        "cl_rows": "Aprendió de {rows} filas con {features} columnas de información.",
        "h_cl_result": "Qué grupos encontró",
        "cl_count": "Encontró {k} grupos entre {n} filas. Tamaño de cada grupo:",
        "cl_noise": "Otras {n} filas no encajan en ningún grupo.",
        "cl_group": "Grupo {i}",
        "cl_distinct": "Qué distingue a cada grupo (frente al promedio de todos los casos):",
        "cl_group_line": "Grupo {i} ({size} filas, {pct} %): {traits}.",
        "cl_group_plain": "Grupo {i} ({size} filas, {pct} %): no se aleja claramente del promedio en ninguna columna.",
        "cl_up": "«{col}» más alto (media {g} frente a {o})",
        "cl_down": "«{col}» más bajo (media {g} frente a {o})",
        "cl_cat": "el {g} % tiene «{col}» = «{v}» (en total, {o} %)",
        "cl_more": "Se muestran los {m} grupos más grandes.",
        "cl_sil": "Calidad de la agrupación (silueta): {value}. Va de -1 a 1: cuanto más cerca de 1, más separados y compactos están los grupos; cerca de 0 se mezclan.",
        "an_cl_noacc": "No hay un porcentaje de acierto: al no haber respuestas conocidas, la utilidad de los grupos se juzga con alguien que conozca el negocio.",
        "next_cl": "Ponerle nombre a cada grupo con alguien que conozca el negocio y comprobar si cada uno pide una acción distinta; si no, probar con otro número de grupos.",
        "v_none": "Este tipo de modelo no tiene respuestas conocidas con las que comparar, por lo que no se reservó un tramo de prueba.",
        "m_note_pct": "{name}: {v} %. {why}",
        "m_note_num": "{name}: {v}. {why}",
        "mx_AUC": "Separación entre categorías|1 es perfecto y 0,5 es como el azar.",
        "mx_Recall": "Casos reales que encuentra|Promedio de los casos que no se le escapan.",
        "mx_Prec.": "Aciertos cuando avisa de una categoría|De cada 100 avisos, cuántos son correctos.",
        "mx_F1": "Equilibrio entre encontrar casos y acertar al avisar|100 % es perfecto.",
        "mx_Kappa": "Acuerdo más allá del azar|1 es perfecto y 0 es como el azar.",
        "mx_MCC": "Calidad global de los aciertos|1 es perfecto y 0 es como el azar.",
        "mx_MSE": "Error cuadrático medio|Castiga más los errores grandes.",
        "mx_RMSE": "Error típico que castiga los grandes|En las mismas unidades que lo estimado.",
        "mx_MAPE": "Error medio en porcentaje|Cuánto se aleja, en proporción, del valor real.",
        "mx_R2": "Variación explicada|100 % sería explicarlo todo.",
        "tech": "Datos técnicos - ID del modelo: {trial}. ID de la ejecución: {run}.",
        "missing_line": "No incluido por falta de datos guardados: {names}.",
        "id_algo": "Algoritmo",
        "id_how": "Cómo se creó",
        "kind_compare": "Elegido al comparar varios algoritmos",
        "kind_tuned": "Ajustado para mejorar su rendimiento",
        "kind_ensembled": "Conjunto de varios modelos del mismo tipo",
        "kind_calibrated": "Probabilidades calibradas para que coincidan con lo que ocurre",
        "kind_blended": "Mezcla de varios modelos",
        "kind_stacked": "Modelos apilados (uno aprende de los demás)",
        "kind_manual": "Configurado a mano",
        # decision
        "h_decision": "Qué decisión conviene tomar",
        "dec_main": "Con tus números ({cases} casos por periodo, en {cur}), actuar sobre los casos que el modelo puntúa en {thr} o más da un resultado esperado de {net} {cur} por periodo. No hacer nada daría {nothing} {cur}{every}.",
        "dec_every": " y actuar sobre todos, {everyone} {cur}{over}",
        "dec_over": " (más de lo que puedes atender)",
        "dec_nobody": "Con tus números y tu límite, el modelo no recomienda actuar sobre nadie: no hacer nada da {nothing} {cur} por periodo.",
        "dec_real": "De cada 100 casos sobre los que actúas, unos {x} son realmente «{pos}».",
        "dec_reach": "De cada 100 casos «{pos}» reales, llegas a unos {y}.",
        "dec_people": "En un periodo: {tp} acertados, {fp} falsas alarmas, {fn} que se escapan y {tn} dejados en paz correctamente.",
        "dec_cap": "Tu límite es de {cap} casos por periodo{binding}.",
        "dec_cap_bind": ", y es el que fija el umbral",
        "dec_note": "Estimación con {rows} casos de prueba (no usados para aprender) y los números que escribiste; no es una promesa.",
        "dec_deploy": "Este umbral ({thr}) es el que usa el despliegue cuando activas la decisión sí/no.",
    },
    "en": {
        "task_time_series": "forecast a series over time",
        "task_anomaly": "detect unusual rows",
        "task_clustering": "group similar cases",
        "task_classification": "classify",
        "task_regression": "estimate a number",
        "task_other": "analyse the data",
        "what_task": "Task: {task}.",
        "what_task_target": 'Task: {task}. Target column: "{target}".',
        "h_fc_what": "What it forecasts",
        "h_what_task": "What it does",
        "fc_what": 'It forecasts "{target}" {by}.',
        "fc_what_rows": 'It forecasts "{target}" following the order of the rows.',
        "fc_data": "It used {n} {units} of history, from {a} to {b}.",
        "fc_data_n": "It used {n} observations of history.",
        "fc_horizon": "It looks {h} {units} ahead.",
        "fc_test": "The last {h} {units} (from {a} to {b}) were set aside: the model never saw them while learning.",
        "fc_test_n": "The last {h} periods were set aside: the model never saw them while learning.",
        "h_fc_good": "How good it is",
        "fc_err_pct": 'In tests on past data, on average it is off by {mae} (in the same units as "{target}"), which is a {pct}% error.',
        "fc_err": 'In tests on past data, on average it is off by {mae} (in the same units as "{target}").',
        "fc_err_only_pct": "In tests on past data, on average it is off by {pct}%.",
        "fc_vs_better": "Compared with {rule}, it is off by {pct}% less.",
        "fc_vs_same": "Compared with {rule}, the error is practically the same: it adds no clear improvement.",
        "fc_vs_worse": "Compared with {rule}, it is off by {pct}% more: it is worse than that simple rule.",
        "rule_naive": "repeating the last known value",
        "rule_snaive": "repeating {same}",
        "same_month": "the same month of the previous year",
        "same_quarter": "the same quarter of the previous year",
        "same_week": "the same week of the previous year",
        "same_day": "the same day of the previous week",
        "same_hour": "the same hour of the previous day",
        "same_other": "what happened at the same point of the previous cycle",
        "fc_mase": "Another measure, MASE ({v}), compares its error with that of repeating what was already seen; below 1 is better than that simple rule.",
        "fc_cover": "Besides the expected value it gives a likely range (prediction interval): in those tests, the real value fell inside that range for {pct} out of every 100 points.",
        "h_fc_chart": "History, reality and forecast",
        "fc_chart_note": "Grey: history. Black: what happened in the period set aside. Blue: what the model forecast for that same period.",
        "fc_leg_hist": "History",
        "fc_leg_real": "Real (set aside)",
        "fc_leg_fc": "Forecast",
        "fc_check": "It was checked with {k} successive tests over time: the model learns from the past and is evaluated on the stretch that follows, and the results are averaged.",
        "risk_cycles": "Little history: there are only {cycles} full cycles of {season} {units}; below {few} cycles the seasonal pattern is not very reliable.",
        "next_fc_worse": "Do not use it to decide yet: it does not clearly beat a simple rule of repeating what came before. Try with more history.",
        "next_fc": "Compare the forecast with what happens over the next {units} and retrain when new data arrives; keep human review on important decisions.",
        "by_month": "month by month",
        "by_day": "day by day",
        "by_week": "week by week",
        "by_quarter": "quarter by quarter",
        "by_year": "year by year",
        "by_hour": "hour by hour",
        "u_month": "months",
        "u_day": "days",
        "u_week": "weeks",
        "u_quarter": "quarters",
        "u_year": "years",
        "u_hour": "hours",
        "an_what": "It looks for unusual rows: cases that stray from what is normal in the data. There is no right answer to guess.",
        "an_rows": "It reviewed {rows} rows with {features} columns of information.",
        "h_an_result": "What it found",
        "an_count": "It marks {k} of {n} rows as unusual ({pct}%).",
        "an_count_sample": "In a sample of {n} rows (out of {total}) it marks {k} as unusual ({pct}%).",
        "an_none": "It does not mark any row as unusual.",
        "an_expected": "The model was set up expecting about {pct}% of unusual rows.",
        "an_score": "Each row gets a score for how unusual it is (higher means more unusual; it runs from {lo} to {hi}). Rows above {thr} are marked.",
        "an_traits": "The marked rows stand out mostly in these columns:",
        "an_trait": '"{col}": {fl} in the marked rows versus {ty} in the rest (middle value)',
        "an_examples": "The most unusual rows (numeric input columns only, no identifiers):",
        "an_example": "Row {i}: {parts}",
        "an_part": '"{col}" is {v} (usual: {ty})',
        "h_an_quality": "How good it is",
        "an_noacc": "No accuracy percentage can be given: there are no known answers to compare with. What the model marks are cases to review, not confirmed fraud or errors.",
        "h_an_todo": "What to do with the marked rows",
        "an_todo1": "Have someone who knows the business review them, starting with the most unusual.",
        "an_todo2": "Confirm which ones have a normal explanation (for example, a legitimate large sale) and which do not.",
        "an_todo3": "Do not take automatic actions on people or customers only because of this mark.",
        "next_an": "Review a sample of the marked rows with someone from the business and note how many were really a problem; that tells you how strict the model should be.",
        "cl_what": "It groups cases that look alike; there is no right answer to guess.",
        "cl_rows": "It learned from {rows} rows with {features} columns of information.",
        "h_cl_result": "Which groups it found",
        "cl_count": "It found {k} groups among {n} rows. Size of each group:",
        "cl_noise": "Another {n} rows do not fit any group.",
        "cl_group": "Group {i}",
        "cl_distinct": "What sets each group apart (compared with the average of all cases):",
        "cl_group_line": "Group {i} ({size} rows, {pct}%): {traits}.",
        "cl_group_plain": "Group {i} ({size} rows, {pct}%): it does not clearly differ from the average in any column.",
        "cl_up": '"{col}" higher (average {g} versus {o})',
        "cl_down": '"{col}" lower (average {g} versus {o})',
        "cl_cat": '{g}% have "{col}" = "{v}" (overall, {o}%)',
        "cl_more": "The {m} largest groups are shown.",
        "cl_sil": "Quality of the grouping (silhouette): {value}. It runs from -1 to 1: the closer to 1, the more separated and compact the groups; near 0 they blend.",
        "an_cl_noacc": "There is no accuracy percentage: with no known answers, whether the groups are useful is judged with someone who knows the business.",
        "next_cl": "Name each group with someone who knows the business and check whether each one calls for a different action; if not, try another number of groups.",
        "v_none": "This kind of model has no known answers to compare with, so no test stretch was set aside.",
        "m_note_pct": "{name}: {v}%. {why}",
        "m_note_num": "{name}: {v}. {why}",
        "mx_AUC": "Separation between categories|1 is perfect and 0.5 is like chance.",
        "mx_Recall": "Real cases it finds|Average of the cases it does not miss.",
        "mx_Prec.": "Hits when it flags a category|Out of every 100 flags, how many are correct.",
        "mx_F1": "Balance between finding cases and being right when flagging|100% is perfect.",
        "mx_Kappa": "Agreement beyond chance|1 is perfect and 0 is like chance.",
        "mx_MCC": "Overall quality of the hits|1 is perfect and 0 is like chance.",
        "mx_MSE": "Mean squared error|It punishes large errors more.",
        "mx_RMSE": "Typical error that punishes large ones|In the same units as what is estimated.",
        "mx_MAPE": "Average error as a percentage|How far off it is, in proportion, from the real value.",
        "mx_R2": "Variation explained|100% would be explaining everything.",
        "tech": "Technical data - Model ID: {trial}. Run ID: {run}.",
        "missing_line": "Not included for lack of stored data: {names}.",
        "id_algo": "Algorithm",
        "id_how": "How it was made",
        "kind_compare": "Chosen when comparing several algorithms",
        "kind_tuned": "Tuned to improve its performance",
        "kind_ensembled": "Ensemble of several models of the same kind",
        "kind_calibrated": "Probabilities calibrated to match how often things happen",
        "kind_blended": "Blend of several models",
        "kind_stacked": "Stacked models (one learns from the others)",
        "kind_manual": "Set up by hand",
        # decision
        "h_decision": "Which decision pays off",
        "dec_main": "With your numbers ({cases} cases per period, in {cur}), acting on the cases the model scores at {thr} or more gives an expected result of {net} {cur} per period. Doing nothing would give {nothing} {cur}{every}.",
        "dec_every": " and acting on everyone, {everyone} {cur}{over}",
        "dec_over": " (more than you can handle)",
        "dec_nobody": "With your numbers and your limit, the model does not recommend acting on anyone: doing nothing gives {nothing} {cur} per period.",
        "dec_real": "Of every 100 cases you act on, about {x} really are \"{pos}\".",
        "dec_reach": "Of every 100 real \"{pos}\" cases, you reach about {y}.",
        "dec_people": "In one period: {tp} right catches, {fp} false alarms, {fn} missed and {tn} correctly left alone.",
        "dec_cap": "Your limit is {cap} cases per period{binding}.",
        "dec_cap_bind": ", and it is what sets the threshold",
        "dec_note": "Estimate from {rows} test cases (not used to learn) and the numbers you entered; it is not a promise.",
        "dec_deploy": "This threshold ({thr}) is the one a deployment uses when you turn on the yes/no decision.",
    },
}

PERCENT_METRICS = {"Recall", "Prec.", "F1", "MAPE", "R2"}
EXPLAINED_METRICS = ("AUC", "Recall", "Prec.", "F1", "Kappa", "MCC", "MSE", "RMSE", "MAPE")


def explained_measures(t: Any, metrics: dict[str, float], skip: set[str]) -> list[str]:
    """One plain line per stored measure that has a fixed explanation."""
    out = []
    for key in EXPLAINED_METRICS:
        if key not in metrics or key in skip:
            continue
        name, why = t.s2(f"mx_{key}").split("|")
        v = metrics[key]
        if key in PERCENT_METRICS:
            out.append(t.s2("m_note_pct", name=name, v=round(v * 100), why=why))
        else:
            out.append(t.s2("m_note_num", name=name, v=t.num(v), why=why))
    return out


def _units(t: Any, unit: str | None) -> str:
    return t.s2(f"u_{unit}") if unit else ""


def _rule_text(t: Any, kind: str, unit: str | None) -> str:
    if kind == "naive":
        return t.s2("rule_naive")
    return t.s2("rule_snaive", same=t.s2(f"same_{unit}" if unit else "same_other"))


def forecast_few_cycles(t: Any, f: dict[str, Any]) -> str | None:
    fc = f.get("forecast") or {}
    season, n, unit = fc.get("season"), fc.get("n_obs"), fc.get("unit")
    if not season or not n or n >= FEW_CYCLES * season:
        return None
    return t.s2(
        "risk_cycles", cycles=n // season, season=season, units=_units(t, unit) or "", few=FEW_CYCLES
    )


def forecast_worse_than_rule(f: dict[str, Any]) -> bool:
    fc = f.get("forecast") or {}
    mae = (f.get("metrics") or {}).get("MAE")
    if mae is None or f.get("model_id") in ("naive", "snaive"):
        return False
    return any(mae > ref * (1 + SAME_MARGIN) for ref in (fc.get("refs") or {}).values() if ref)


def forecast_what(t: Any, f: dict[str, Any], date: Any) -> list[str]:
    fc = f.get("forecast") or {}
    target = f.get("target")
    out: list[str] = []
    if target:
        unit = fc.get("unit")
        out.append(
            t.s2("fc_what", target=t.clip(target), by=t.s2(f"by_{unit}"))
            if unit
            else t.s2("fc_what_rows", target=t.clip(target))
        )
    if fc.get("first") and fc.get("last") and fc.get("unit"):
        out.append(
            t.s2(
                "fc_data",
                n=fc["n_obs"],
                units=_units(t, fc["unit"]),
                a=date(fc["first"]),
                b=date(fc["last"]),
            )
        )
    elif fc.get("n_obs"):
        out.append(t.s2("fc_data_n", n=fc["n_obs"]))
    if fc.get("horizon"):
        u = _units(t, fc.get("unit"))
        if u:
            out.append(t.s2("fc_horizon", h=fc["horizon"], units=u))
        if u and fc.get("test_first") and fc.get("last"):
            out.append(
                t.s2(
                    "fc_test",
                    h=fc["horizon"],
                    units=u,
                    a=date(fc["test_first"]),
                    b=date(fc["last"]),
                )
            )
        else:
            out.append(t.s2("fc_test_n", h=fc["horizon"]))
    return out


def forecast_good(t: Any, f: dict[str, Any]) -> list[str]:
    m = f.get("metrics") or {}
    fc = f.get("forecast") or {}
    target = t.clip(f.get("target") or "")
    out: list[str] = []
    mae, mape = m.get("MAE"), m.get("MAPE")
    if mae is not None:
        if mape is not None:
            out.append(t.s2("fc_err_pct", mae=t.num(mae), target=target, pct=round(mape * 100)))
        else:
            out.append(t.s2("fc_err", mae=t.num(mae), target=target))
    elif mape is not None:
        out.append(t.s2("fc_err_only_pct", pct=round(mape * 100)))
    if mae is not None and f.get("model_id") not in ("naive", "snaive"):
        for kind in ("naive", "snaive"):
            ref = (fc.get("refs") or {}).get(kind)
            if not ref or ref <= 0:
                continue
            rule = _rule_text(t, kind, fc.get("unit"))
            gain = 1 - mae / ref
            if abs(gain) < SAME_MARGIN:
                out.append(t.s2("fc_vs_same", rule=rule))
            elif gain > 0:
                out.append(t.s2("fc_vs_better", rule=rule, pct=round(gain * 100)))
            else:
                out.append(t.s2("fc_vs_worse", rule=rule, pct=round(-gain * 100)))
    if "MASE" in m:
        out.append(t.s2("fc_mase", v=t.num(m["MASE"])))
    if "COVERAGE" in m and 0 <= m["COVERAGE"] <= 1:
        out.append(t.s2("fc_cover", pct=round(m["COVERAGE"] * 100)))
    return out


def forecast_chart(t: Any, doc: Document, f: dict[str, Any], date: Any) -> None:
    chart = (f.get("forecast") or {}).get("chart")
    if not chart:
        return
    fc = f["forecast"]
    doc.ensure_room(190)
    doc.heading(t.s2("h_fc_chart"))
    labels = None
    if fc.get("first") and fc.get("last"):
        labels = (date(fc["first"], short=True), date(fc["last"], short=True))
    doc.line_chart(
        chart["history"],
        chart["actual"],
        chart["forecast"],
        labels=labels,
        legend=(t.s2("fc_leg_hist"), t.s2("fc_leg_real"), t.s2("fc_leg_fc")),
    )
    doc.note(t.s2("fc_chart_note"), size=8.5)


def anomaly_sections(t: Any, doc: Document, f: dict[str, Any]) -> None:
    a = f.get("anomaly")
    if a:
        doc.heading(t.s2("h_an_result"))
        n, k = a["n_checked"], a["n_flagged"]
        if k == 0:
            doc.paragraph(t.s2("an_none"))
        else:
            pct = t.num(100 * k / n, 1)
            if a["n_total"] > n:
                doc.paragraph(
                    t.s2("an_count_sample", n=n, total=a["n_total"], k=k, pct=pct)
                )
            else:
                doc.paragraph(t.s2("an_count", n=n, k=k, pct=pct))
        if a.get("expected_fraction"):
            doc.paragraph(t.s2("an_expected", pct=t.num(100 * a["expected_fraction"], 1)))
        if a.get("threshold") is not None and a.get("score_min") is not None:
            doc.paragraph(
                t.s2(
                    "an_score",
                    lo=t.num(a["score_min"]),
                    hi=t.num(a["score_max"]),
                    thr=t.num(a["threshold"]),
                )
            )
        if a.get("traits"):
            doc.paragraph(t.s2("an_traits"), bold=True)
            doc.bullets(
                [
                    t.s2(
                        "an_trait",
                        col=t.clip(x["column"], 30),
                        fl=t.num(x["flagged"]),
                        ty=t.num(x["typical"]),
                    )
                    for x in a["traits"]
                ]
            )
        if a.get("examples"):
            doc.paragraph(t.s2("an_examples"), bold=True)
            doc.bullets(
                [
                    t.s2(
                        "an_example",
                        i=i,
                        parts="; ".join(
                            t.s2(
                                "an_part",
                                col=t.clip(p["column"], 30),
                                v=t.num(p["value"]),
                                ty=t.num(p["typical"]),
                            )
                            for p in ex
                        ),
                    )
                    for i, ex in enumerate(a["examples"], start=1)
                ]
            )
    doc.heading(t.s2("h_an_quality"))
    doc.paragraph(t.s2("an_noacc"))
    if a and a["n_flagged"]:
        doc.heading(t.s2("h_an_todo"))
        doc.bullets([t.s2("an_todo1"), t.s2("an_todo2"), t.s2("an_todo3")])


def cluster_sections(t: Any, doc: Document, f: dict[str, Any]) -> None:
    c = f.get("clusters")
    sil = (f.get("metrics") or {}).get("Silhouette")
    if c:
        doc.heading(t.s2("h_cl_result"))
        doc.paragraph(t.s2("cl_count", k=c["n_groups"], n=c["n_rows"]))
        groups = c["groups"]
        top = max(g["size"] for g in groups) or 1
        doc.bars(
            [
                (t.s2("cl_group", i=i), g["size"] / top, f"{round(g['pct'] * 100)} %")
                for i, g in enumerate(groups, start=1)
            ]
        )
        if c.get("noise"):
            doc.paragraph(t.s2("cl_noise", n=c["noise"]))
        doc.paragraph(t.s2("cl_distinct"), bold=True)
        lines = []
        for i, g in enumerate(groups, start=1):
            parts = []
            for tr in g["traits"]:
                if tr["kind"] == "num":
                    parts.append(
                        t.s2(
                            "cl_up" if tr["higher"] else "cl_down",
                            col=t.clip(tr["column"], 30),
                            g=t.num(tr["group"]),
                            o=t.num(tr["overall"]),
                        )
                    )
                else:
                    parts.append(
                        t.s2(
                            "cl_cat",
                            g=round(tr["group"] * 100),
                            o=round(tr["overall"] * 100),
                            col=t.clip(tr["column"], 30),
                            v=t.clip(tr["value"], 24),
                        )
                    )
            size, pct = g["size"], round(g["pct"] * 100)
            lines.append(
                t.s2("cl_group_line", i=i, size=size, pct=pct, traits="; ".join(parts))
                if parts
                else t.s2("cl_group_plain", i=i, size=size, pct=pct)
            )
        doc.bullets(lines)
        if c["n_groups"] > len(groups):
            doc.note(t.s2("cl_more", m=len(groups)))
    doc.heading(t.s2("h_fc_good"))
    if sil is not None:
        doc.paragraph(t.s2("cl_sil", value=t.num(sil)))
    doc.paragraph(t.s2("an_cl_noacc"))


def decision_section(t: Any, doc: Document, f: dict[str, Any]) -> bool:
    """The "which decision pays off" section, from the decision saved for the model.

    Every number is stored (computed on the holdout when the decision was
    saved); nothing is recomputed here. Returns whether a section was written.
    """
    d = f.get("decision")
    s = (d or {}).get("summary") if isinstance(d, dict) else None
    if not s or "net" not in s:
        return False
    cur = str(d.get("currency") or "")
    pos = t.clip(d.get("positive_class") or "", 40)
    vals = d.get("values") or {}
    money = lambda x: t.num(float(x), 0 if abs(float(x)) >= 100 else 2)  # noqa: E731
    doc.ensure_room(150)
    doc.heading(t.s2("h_decision"))
    nothing = money(s["nothing"])
    thr = t.num(float(s["threshold"]), 2)
    if float(s["threshold"]) > 1:
        doc.paragraph(t.s2("dec_nobody", nothing=nothing, cur=cur))
    else:
        every = t.s2(
            "dec_every",
            everyone=money(s["everyone"]),
            cur=cur,
            over="" if s.get("everyone_fits_capacity", True) else t.s2("dec_over"),
        )
        doc.paragraph(
            t.s2(
                "dec_main",
                cases=t.num(float(vals.get("cases") or 0), 0),
                cur=cur,
                thr=thr,
                net=money(s["net"]),
                nothing=nothing,
                every=every,
            )
        )
        bullets = []
        if s.get("of_100_contacted_real") is not None:
            bullets.append(t.s2("dec_real", x=round(s["of_100_contacted_real"]), pos=pos))
        bullets.append(t.s2("dec_reach", y=round(s["of_100_real_reached"]), pos=pos))
        p = s["people"]
        bullets.append(
            t.s2(
                "dec_people",
                tp=t.num(p["tp"], 0),
                fp=t.num(p["fp"], 0),
                fn=t.num(p["fn"], 0),
                tn=t.num(p["tn"], 0),
            )
        )
        doc.bullets(bullets)
    if vals.get("capacity"):
        binding = t.s2("dec_cap_bind") if s.get("capacity_binding") else ""
        doc.paragraph(t.s2("dec_cap", cap=t.num(float(vals["capacity"]), 0), binding=binding))
    doc.paragraph(t.s2("dec_deploy", thr=thr))
    doc.note(t.s2("dec_note", rows=t.num(float(s.get("rows_scored") or 0), 0)))
    return True
