"""Synthetic sample datasets for the use-case gallery.

Every dataset is generated here, from a fixed seed, so the committed CSVs under
``<repo>/datasets/`` can be rebuilt byte for byte::

    python -m pycaret_server.use_case_data --out datasets

Nothing comes from a third party and no row describes a real person: ids are
sequential codes, names and places are generic. The data carries the quirks
real exports have (missing values, rare categories, typos in a numeric
column, a few extreme values) so the recommended preprocessing steps have
something to do. ``generate(name)`` is pure and deterministic; the files are
checked against it in the test-suite.

Each generator returns ``(frame, truth)``. ``truth`` is a boolean array of the
rows we planted as anomalies (anomaly case only) and is *never* written to the
CSV; it exists so the measured score range can be reproduced.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

#: One seed per dataset, so adding a case never shifts another one.
SEEDS: dict[str, int] = {
    "caso_abandono": 1101,
    "caso_ventas": 1102,
    "caso_riesgo_pago": 1103,
    "caso_vivienda": 1104,
    "caso_leads": 1105,
    "caso_segmentos": 1106,
    "caso_transacciones": 1107,
    "caso_demanda": 1108,
    "caso_tienda_diaria": 1109,
    "caso_morosidad": 1110,
    "caso_absentismo": 1111,
    "caso_reposicion": 1112,
    "caso_encuestas": 1113,
    "caso_campana": 1114,
}

#: Fixed-date holidays used by the daily-sales case. Moving holidays (Easter,
#: "first Monday of February") are left out: the flags are a teaching signal,
#: not a calendar of record.
_HOLIDAYS_ES: frozenset[tuple[int, int]] = frozenset(
    {(1, 1), (1, 6), (5, 1), (8, 15), (10, 12), (11, 1), (12, 6), (12, 8), (12, 25)}
)
_HOLIDAYS_MX: frozenset[tuple[int, int]] = frozenset(
    {(1, 1), (2, 5), (3, 17), (5, 1), (9, 16), (11, 20), (12, 25)}
)


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-x))


def _pick(rng: np.random.Generator, values: list[str], p: list[float], n: int) -> np.ndarray:
    return rng.choice(np.array(values, dtype=object), size=n, p=p)


def _blank(rng: np.random.Generator, col: pd.Series, share: float) -> pd.Series:
    """Blank out ``share`` of ``col`` at random (missing at random)."""
    out = col.astype(object) if col.dtype == object else col.astype(float)
    out[rng.random(len(col)) < share] = np.nan
    return out


# ──────────────────────────────────────────────────────────── cases


def _abandono(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 1600
    antig = np.clip(rng.gamma(2.2, 14.0, n), 1, 72).round().astype(int)
    contrato = _pick(rng, ["mensual", "anual", "bienal"], [0.55, 0.28, 0.17], n)
    plan = _pick(rng, ["basico", "estandar", "premium"], [0.40, 0.40, 0.20], n)
    pago = _pick(
        rng, ["tarjeta", "domiciliacion", "transferencia", "efectivo"], [0.38, 0.40, 0.14, 0.08], n
    )
    base = {"basico": 19.0, "estandar": 34.0, "premium": 59.0}
    cuota = np.array([base[p] for p in plan]) + rng.normal(0, 3.0, n)
    soporte = rng.poisson(np.where(plan == "basico", 1.6, 0.9), n)
    retrasos = rng.poisson(np.where(pago == "efectivo", 1.4, 0.35), n)
    uso = np.clip(rng.lognormal(2.6, 0.7, n), 0.5, 400).round(1)
    edad = np.clip(rng.normal(43, 14, n), 18, 85).round().astype(int)
    canal = _pick(rng, ["web", "tienda", "telefono", "agente"], [0.45, 0.25, 0.18, 0.12], n)
    alta = pd.Timestamp("2024-12-31") - pd.to_timedelta(antig * 30 + rng.integers(0, 30, n), "D")
    z = (
        -0.4
        + np.where(contrato == "mensual", 1.05, np.where(contrato == "anual", -0.1, -0.9))
        - 0.035 * antig
        + 0.28 * soporte
        + 0.35 * retrasos
        + 0.012 * (cuota - 35)
        - 0.004 * (uso - 15)
        + np.where(pago == "efectivo", 0.4, 0.0)
        + rng.normal(0, 0.55, n)
    )
    abandono = (rng.random(n) < _sigmoid(z)).astype(int)
    df = pd.DataFrame(
        {
            "id_cliente": [f"C{i + 1:05d}" for i in range(n)],
            "fecha_alta": alta.strftime("%Y-%m-%d"),
            "antiguedad_meses": antig,
            "edad": edad,
            "tipo_contrato": contrato,
            "plan": plan,
            "metodo_pago": pago,
            "canal_alta": canal,
            "cuota_mensual": cuota.round(2),
            "uso_mensual_gb": uso,
            "llamadas_soporte_3m": soporte,
            "retrasos_pago_12m": retrasos,
            "abandono": abandono,
        }
    )
    df["uso_mensual_gb"] = _blank(rng, df["uso_mensual_gb"], 0.07)
    df["canal_alta"] = _blank(rng, df["canal_alta"], 0.04)
    return df, None


def _ventas(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 72
    mes = pd.date_range("2019-01-01", periods=n, freq="MS")
    t = np.arange(n)
    season = np.array([0.86, 0.82, 0.92, 0.97, 1.02, 1.00, 0.94, 0.80, 1.00, 1.05, 1.18, 1.38])
    promo = (rng.random(n) < 0.2).astype(int)
    publi = np.clip(rng.normal(8.0, 1.8, n) + 3.0 * promo, 2, None).round(2)
    # A pandemic-like dip in 2020 that a forecaster has to live with.
    shock = np.where((t >= 14) & (t <= 17), 0.72, 1.0)
    base = (52_000 + 520 * t) * season[mes.month - 1] * shock
    ventas = base * (1 + 0.06 * promo) * np.exp(rng.normal(0, 0.035, n))
    temp = (14 - 9 * np.cos(2 * np.pi * (mes.month - 1) / 12) + rng.normal(0, 1.4, n)).round(1)
    df = pd.DataFrame(
        {
            "mes": mes.strftime("%Y-%m-%d"),
            "ventas": ventas.round(2),
            "promocion": promo,
            "gasto_publicidad_miles": publi,
            "temperatura_media": temp,
        }
    )
    df["gasto_publicidad_miles"] = _blank(rng, df["gasto_publicidad_miles"], 0.06)
    return df, None


def _riesgo_pago(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 2000
    edad = np.clip(rng.normal(41, 12, n), 19, 79).round().astype(int)
    ingresos = np.clip(rng.lognormal(10.3, 0.45, n), 9_000, 250_000).round(0)
    antig = np.clip(rng.gamma(2.0, 4.5, n), 0, 40).round(1)
    vivienda = _pick(
        rng, ["alquiler", "propiedad", "hipoteca", "familiar"], [0.34, 0.16, 0.36, 0.14], n
    )
    finalidad = _pick(
        rng, ["consumo", "coche", "reforma", "estudios", "otros"], [0.35, 0.25, 0.2, 0.08, 0.12], n
    )
    importe = np.clip(rng.lognormal(8.7, 0.7, n), 500, 60_000).round(-1)
    plazo = rng.choice([12, 24, 36, 48, 60, 72], n, p=[0.1, 0.2, 0.28, 0.2, 0.15, 0.07])
    cuota_anual = importe / (plazo / 12.0) * 1.06
    ratio = np.clip((cuota_anual + rng.gamma(2.0, 2000, n)) / ingresos, 0.02, 1.5).round(3)
    activos = rng.poisson(np.clip(1 + (ingresos - 25_000) / 60_000, 0.3, 3.5), n)
    impagos = rng.poisson(np.where(vivienda == "alquiler", 0.35, 0.15), n)
    historial = np.clip(edad - 18 - rng.gamma(2.0, 3.0, n), 0, 50).round(1)
    z = (
        -3.4
        + 4.6 * ratio
        + 0.8 * impagos
        - 0.045 * antig
        + 0.1 * activos
        - 0.012 * (edad - 40)
        + np.where(finalidad == "consumo", 0.35, np.where(finalidad == "estudios", -0.25, 0.0))
        + np.where(vivienda == "propiedad", -0.45, np.where(vivienda == "alquiler", 0.25, 0.0))
        + rng.normal(0, 0.5, n)
    )
    impago = (rng.random(n) < _sigmoid(z)).astype(int)
    df = pd.DataFrame(
        {
            "id_solicitud": [f"S{i + 1:05d}" for i in range(n)],
            "edad": edad,
            "ingresos_anuales": ingresos,
            "antiguedad_laboral_anios": antig,
            "situacion_vivienda": vivienda,
            "finalidad": finalidad,
            "importe_prestamo": importe,
            "plazo_meses": plazo,
            "ratio_deuda_ingresos": ratio,
            "creditos_activos": activos,
            "impagos_previos": impagos,
            "historial_crediticio_anios": historial,
            "impago": impago,
        }
    )
    df["ingresos_anuales"] = _blank(rng, df["ingresos_anuales"], 0.06)
    df["historial_crediticio_anios"] = _blank(rng, df["historial_crediticio_anios"], 0.09)
    return df, None


def _vivienda(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 1600
    tipo = _pick(rng, ["piso", "atico", "casa", "duplex"], [0.62, 0.08, 0.22, 0.08], n)
    zona = _pick(
        rng, ["centro", "norte", "sur", "este", "periferia"], [0.14, 0.22, 0.18, 0.2, 0.26], n
    )
    sup = (
        np.clip(
            rng.normal(np.where(tipo == "casa", 150, 88), np.where(tipo == "casa", 45, 28), n),
            28,
            420,
        )
        .round()
        .astype(int)
    )
    hab = np.clip((sup / 30 + rng.normal(0, 0.7, n)).round(), 1, 8).astype(int)
    banios = np.clip((hab / 2.2 + rng.normal(0, 0.5, n)).round(), 1, 5).astype(int)
    antig = np.clip(rng.gamma(2.2, 14, n), 0, 120).round().astype(int)
    estado = _pick(rng, ["nuevo", "buen_estado", "a_reformar"], [0.15, 0.6, 0.25], n)
    ascensor = _pick(rng, ["si", "no"], [0.55, 0.45], n)
    garaje = (rng.random(n) < np.where(zona == "centro", 0.25, 0.55)).astype(int)
    dist = np.clip(
        rng.gamma(2.0, np.select([zona == "centro", zona == "periferia"], [0.8, 5.5], 3.0), n),
        0.1,
        30,
    ).round(1)
    planta = rng.integers(0, 10, n).astype(float)
    planta[tipo == "casa"] = np.nan
    zona_f = {"centro": 1.55, "norte": 1.25, "este": 1.0, "sur": 0.9, "periferia": 0.78}
    estado_f = {"nuevo": 1.15, "buen_estado": 1.0, "a_reformar": 0.78}
    tipo_f = {"piso": 1.0, "atico": 1.2, "casa": 1.1, "duplex": 1.1}
    precio = (
        2300
        * sup
        * np.array([zona_f[z] for z in zona])
        * np.array([estado_f[e] for e in estado])
        * np.array([tipo_f[x] for x in tipo])
        * (1 + 0.05 * garaje + 0.04 * (ascensor == "si") - 0.002 * antig - 0.012 * dist)
        * np.exp(rng.normal(0, 0.09, n))
    )
    df = pd.DataFrame(
        {
            "id_anuncio": [f"A{i + 1:05d}" for i in range(n)],
            "tipo_inmueble": tipo,
            "zona": zona,
            "superficie_m2": sup.astype(float),
            "habitaciones": hab,
            "banios": banios,
            "antiguedad_anios": antig,
            "estado": estado,
            "planta": planta,
            "ascensor": ascensor,
            "garaje": garaje,
            "distancia_centro_km": dist,
            "precio_eur": (precio / 100).round() * 100,
        }
    )
    # Typos real listings carry: a surface typed in the wrong unit.
    typo = rng.choice(n, 9, replace=False)
    df.loc[typo, "superficie_m2"] = df.loc[typo, "superficie_m2"] * 10
    df["estado"] = _blank(rng, df["estado"], 0.05)
    df["antiguedad_anios"] = _blank(rng, df["antiguedad_anios"], 0.04)
    return df, None


def _leads(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 1500
    origen = _pick(
        rng,
        ["web_organico", "publicidad", "referido", "evento", "llamada_fria"],
        [0.3, 0.28, 0.12, 0.12, 0.18],
        n,
    )
    sector = _pick(
        rng,
        ["retail", "industria", "salud", "servicios", "educacion"],
        [0.25, 0.2, 0.15, 0.3, 0.1],
        n,
    )
    tam = _pick(rng, ["1-10", "11-50", "51-200", "mas_de_200"], [0.35, 0.33, 0.2, 0.12], n)
    cargo = _pick(rng, ["direccion", "responsable", "tecnico", "otro"], [0.2, 0.35, 0.3, 0.15], n)
    visitas = rng.poisson(np.where(origen == "web_organico", 7, 3.5), n)
    descargas = rng.poisson(np.clip(visitas / 4.0, 0.1, None), n)
    emails = np.clip(rng.poisson(3, n) + (descargas > 0) * rng.poisson(2, n), 0, 20)
    demo = (rng.random(n) < _sigmoid(-2.4 + 0.25 * descargas + 0.08 * visitas)).astype(int)
    dias = np.clip(rng.gamma(1.6, 18, n), 0, 240).round().astype(int)
    primer = pd.Timestamp("2025-06-30") - pd.to_timedelta(dias, "D")
    z = (
        -3.1
        + 2.2 * demo
        + 0.16 * visitas
        + 0.22 * descargas
        + 0.05 * emails
        - 0.011 * dias
        + np.where(origen == "referido", 1.0, np.where(origen == "llamada_fria", -0.7, 0.0))
        + np.where(cargo == "direccion", 0.55, np.where(cargo == "otro", -0.4, 0.0))
        + np.where(tam == "mas_de_200", 0.45, 0.0)
        + rng.normal(0, 0.5, n)
    )
    conv = (rng.random(n) < _sigmoid(z)).astype(int)
    df = pd.DataFrame(
        {
            "id_lead": [f"L{i + 1:05d}" for i in range(n)],
            "fecha_primer_contacto": primer.strftime("%Y-%m-%d"),
            "origen": origen,
            "sector": sector,
            "tamano_empresa": tam,
            "cargo": cargo,
            "visitas_web_30d": visitas,
            "descargas_contenido": descargas,
            "emails_abiertos": emails,
            "demo_solicitada": demo,
            "dias_desde_primer_contacto": dias,
            "convertido": conv,
        }
    )
    df["cargo"] = _blank(rng, df["cargo"], 0.12)
    df["sector"] = _blank(rng, df["sector"], 0.05)
    return df, None


def _segmentos(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 1200
    grupo = rng.choice(4, n, p=[0.34, 0.27, 0.23, 0.16])
    # (edad, ingresos, gasto, frecuencia, ticket, online)
    centro = np.array(
        [
            [29, 24_000, 1_100, 9, 55, 0.80],
            [46, 52_000, 3_900, 22, 130, 0.45],
            [61, 38_000, 1_900, 12, 105, 0.15],
            [38, 96_000, 9_200, 34, 240, 0.60],
        ]
    )
    sd = np.array([5, 4_500, 450, 3, 14, 0.09])
    x = centro[grupo] + rng.normal(0, 1, (n, 6)) * sd
    df = pd.DataFrame(
        {
            "id_cliente": [f"K{i + 1:05d}" for i in range(n)],
            "edad": np.clip(x[:, 0], 18, 90).round().astype(int),
            "ingresos_anuales": np.clip(x[:, 1], 8_000, None).round(-2),
            "gasto_anual": np.clip(x[:, 2], 50, None).round(0),
            "compras_al_anio": np.clip(x[:, 3], 1, None).round().astype(int),
            "ticket_medio": np.clip(x[:, 4], 5, None).round(2),
            "pct_compras_online": np.clip(x[:, 5], 0, 1).round(2),
            "canal_preferido": np.where(
                rng.random(n) < 0.8,
                np.where(x[:, 5] > 0.5, "online", "tienda"),
                _pick(rng, ["online", "tienda", "app"], [0.3, 0.5, 0.2], n),
            ),
        }
    )
    df["ingresos_anuales"] = _blank(rng, df["ingresos_anuales"], 0.08)
    return df, None


def _transacciones(rng: np.random.Generator) -> tuple[pd.DataFrame, np.ndarray]:
    n = 2000
    cat = _pick(
        rng,
        ["alimentacion", "ocio", "transporte", "ropa", "salud", "hogar"],
        [0.3, 0.15, 0.17, 0.15, 0.08, 0.15],
        n,
    )
    canal = _pick(rng, ["tpv", "online", "cajero"], [0.55, 0.35, 0.10], n)
    pais = _pick(rng, ["ES", "FR", "PT", "IT", "DE"], [0.9, 0.04, 0.03, 0.02, 0.01], n)
    hora = np.clip(rng.normal(14, 4.5, n), 0, 23).astype(int)
    importe = np.clip(rng.lognormal(3.3, 0.8, n), 1, None)
    dist = np.clip(rng.gamma(1.4, 4.0, n), 0, None)
    n24 = 1 + rng.poisson(1.2, n)
    medio = np.clip(rng.lognormal(3.4, 0.4, n), 8, None)
    antig = np.clip(rng.gamma(2.5, 14, n), 1, 150).round()
    truth = np.zeros(n, dtype=bool)
    bad = rng.choice(n, 60, replace=False)
    truth[bad] = True
    k = len(bad)
    kind = rng.integers(0, 3, k)
    importe[bad] = np.where(kind == 0, medio[bad] * rng.uniform(12, 40, k), importe[bad] * 1.8)
    canal[bad] = np.where(kind == 1, "online", canal[bad])
    pais[bad] = np.where(
        kind == 1, _pick(rng, ["BR", "RO", "NG", "TH"], [0.3, 0.3, 0.2, 0.2], k), pais[bad]
    )
    hora[bad] = np.where(kind == 1, rng.integers(1, 5, k), hora[bad])
    n24[bad] = np.where(kind == 2, rng.integers(9, 20, k), n24[bad])
    dist[bad] = np.where(kind == 2, rng.uniform(150, 900, k), dist[bad])
    fecha = pd.Timestamp("2025-03-01") + pd.to_timedelta(rng.integers(0, 90, n), "D")
    stamp = fecha + pd.to_timedelta(hora, "h") + pd.to_timedelta(rng.integers(0, 60, n), "m")
    df = pd.DataFrame(
        {
            "id_transaccion": [f"T{i + 1:06d}" for i in range(n)],
            "fecha_hora": stamp.strftime("%Y-%m-%d %H:%M:%S"),
            "importe": importe.round(2),
            "categoria_comercio": cat,
            "canal": canal,
            "pais_comercio": pais,
            "distancia_domicilio_km": dist.round(1),
            "operaciones_24h": n24,
            "importe_medio_30d": medio.round(2),
            "antiguedad_tarjeta_meses": antig,
        }
    )
    df["antiguedad_tarjeta_meses"] = _blank(rng, df["antiguedad_tarjeta_meses"], 0.05)
    return df, truth


def _demanda(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    productos = [
        ("P01", "bebidas", 1.6), ("P02", "bebidas", 2.4), ("P03", "bebidas", 1.1),
        ("P04", "limpieza", 4.2), ("P05", "limpieza", 6.9), ("P06", "limpieza", 3.1),
        ("P07", "snacks", 2.0), ("P08", "snacks", 1.3), ("P09", "snacks", 3.5),
        ("P10", "higiene", 5.4), ("P11", "higiene", 8.8), ("P12", "higiene", 2.9),
    ]  # fmt: skip
    semanas = pd.date_range("2023-01-02", periods=104, freq="W-MON")
    rows = []
    for pid, cat, precio in productos:
        base = rng.uniform(40, 160)
        for i, sem in enumerate(semanas):
            woy = sem.isocalendar().week
            seas = 1 + (0.35 if cat == "bebidas" else 0.05) * np.sin(2 * np.pi * (woy - 14) / 52)
            promo = int(rng.random() < 0.18)
            desc = float(rng.choice([10, 15, 20, 30])) if promo else 0.0
            festivo = int(woy in (1, 15, 16, 33, 44, 52))
            temp = 15 - 9 * np.cos(2 * np.pi * (sem.month - 1) / 12) + rng.normal(0, 2)
            lam = (
                base
                * seas
                * (1 + 0.012 * i / 10)
                * (1 + 0.025 * desc)
                * (1 + 0.15 * festivo)
                * (1 + (0.01 * (temp - 15) if cat == "bebidas" else 0))
                * (precio / 3.0) ** -0.4
            )
            rows.append(
                (sem.strftime("%Y-%m-%d"), pid, cat, precio, promo, desc, festivo,
                 round(float(temp), 1), int(rng.poisson(lam)))
            )  # fmt: skip
    df = pd.DataFrame(
        rows,
        columns=[
            "semana", "id_producto", "categoria", "precio_unitario", "promocion",
            "descuento_pct", "semana_festiva", "temperatura_media", "unidades_vendidas",
        ],
    )  # fmt: skip
    # Weeks a product was not sold at all (out of stock): rows simply missing.
    df = df.drop(rng.choice(len(df), 60, replace=False)).reset_index(drop=True)
    df["temperatura_media"] = _blank(rng, df["temperatura_media"], 0.04)
    df["precio_unitario"] = (df["precio_unitario"] * (1 - df["descuento_pct"] / 100.0)).round(2)
    return df, None


def _tienda_diaria(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    fechas = pd.date_range("2024-01-01", "2025-12-31", freq="D")
    n = len(fechas)
    md = list(zip(fechas.month, fechas.day, strict=True))
    fest_es = np.array([(m, d) in _HOLIDAYS_ES for m, d in md], dtype=int)
    fest_mx = np.array([(m, d) in _HOLIDAYS_MX for m, d in md], dtype=int)
    finde = (np.asarray(fechas.dayofweek) >= 5).astype(int)
    promo = (rng.random(n) < 0.12).astype(int)
    doy = np.asarray(fechas.dayofyear)
    temp = (18 - 8 * np.cos(2 * np.pi * (doy - 15) / 365.25) + rng.normal(0, 2.0, n)).round(1)
    t = np.arange(n)
    season = 1 + 0.18 * np.cos(2 * np.pi * (doy - 340) / 365.25)  # peak before Christmas
    holiday = np.maximum(fest_es, fest_mx)
    ventas = (
        1150
        * (1 + 0.0004 * t)
        * season
        * (1 + 0.22 * finde)
        * (1 + 0.30 * holiday)
        * (1 + 0.15 * promo)
        * (1 + 0.004 * (temp - 18))
        * np.exp(rng.normal(0, 0.07, n))
    )
    df = pd.DataFrame(
        {
            "fecha": fechas.strftime("%Y-%m-%d"),
            "ventas": ventas.round(2),
            "festivo_espana": fest_es,
            "festivo_mexico": fest_mx,
            "fin_de_semana": finde,
            "promocion": promo,
            "temperatura_media": temp,
        }
    )
    df["temperatura_media"] = _blank(rng, df["temperatura_media"], 0.03)
    return df, None


def _morosidad(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 2500
    tam = _pick(rng, ["micro", "pequena", "mediana", "grande"], [0.38, 0.32, 0.18, 0.12], n)
    sector = _pick(
        rng,
        ["industria", "comercio", "servicios", "construccion", "transporte"],
        [0.2, 0.25, 0.3, 0.12, 0.13],
        n,
    )
    pais = _pick(rng, ["ES", "MX", "CO", "AR", "PE"], [0.4, 0.2, 0.15, 0.12, 0.13], n)
    medio = _pick(
        rng, ["transferencia", "pagare", "cheque", "confirming"], [0.55, 0.15, 0.1, 0.2], n
    )
    plazo = rng.choice([30, 60, 90], n, p=[0.3, 0.45, 0.25])
    importe = np.clip(rng.lognormal(8.3, 1.0, n), 150, 300_000).round(2)
    antig = np.clip(rng.gamma(2.0, 4.0, n), 0.1, 30).round(1)
    impagos = rng.poisson(np.where(tam == "micro", 0.8, 0.35), n)
    dias_hist = np.clip(rng.gamma(2.0, 6.0, n) + 3.0 * impagos, 0, 120).round(1)
    limite = (importe * rng.uniform(1.5, 12.0, n)).round(-2)
    fecha = pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 365, n), "D")
    z = (
        -2.1
        + 0.9 * (tam == "micro")
        + 0.5 * (tam == "pequena")
        - 0.5 * (tam == "grande")
        + 0.35 * impagos
        + 0.035 * dias_hist
        - 0.04 * antig
        + np.where(plazo == 90, 1.0, np.where(plazo == 60, 0.4, 0.0))
        + 0.4 * (medio == "pagare")
        + 0.2 * (sector == "construccion")
        + 0.25 * (importe / limite > 0.8)
        + rng.normal(0, 0.5, n)
    )
    late = (rng.random(n) < _sigmoid(z)).astype(int)
    df = pd.DataFrame(
        {
            "id_factura": [f"F{i + 1:06d}" for i in range(n)],
            "fecha_emision": fecha.strftime("%Y-%m-%d"),
            "importe_eur": importe,
            "plazo_pago_dias": plazo,
            "antiguedad_cliente_anios": antig,
            "tamano_cliente": tam,
            "sector_cliente": sector.astype(object),
            "pais_cliente": pais,
            "medio_pago": medio,
            "impagos_12m": impagos,
            "dias_medios_retraso_historico": dias_hist,
            "limite_credito_eur": limite,
            "retraso_mas_30d": late,
        }
    )
    df["dias_medios_retraso_historico"] = _blank(rng, df["dias_medios_retraso_historico"], 0.08)
    df["sector_cliente"] = _blank(rng, df["sector_cliente"].astype(object), 0.03)
    return df, None


def _absentismo(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    # Work-related features only: no age, sex, health, family or origin data.
    n = 1800
    depto = _pick(
        rng,
        ["operaciones", "ventas", "administracion", "logistica", "atencion_cliente"],
        [0.3, 0.2, 0.14, 0.16, 0.2],
        n,
    )
    contrato = _pick(rng, ["indefinido", "temporal", "practicas"], [0.7, 0.25, 0.05], n)
    turno = _pick(rng, ["manana", "tarde", "noche", "partido"], [0.4, 0.3, 0.15, 0.15], n)
    antig = np.clip(rng.gamma(2.0, 30.0, n), 1, 300).round()
    horas_extra = np.clip(rng.gamma(1.2, 4.0, n), 0, 60).round(1)
    carga = np.clip(rng.normal(6.0, 1.8, n), 1, 10).round(1)
    vacaciones = rng.integers(0, 31, n)
    formacion = np.clip(rng.gamma(2.0, 4.0, n), 0, 80).round(1)
    mu = (
        1.2
        + 0.25 * (carga - 6)
        + 0.03 * horas_extra
        - 0.002 * antig
        + np.where(contrato == "temporal", 0.6, 0.0)
        + np.where(turno == "noche", 0.4, 0.0)
    )
    mu = np.clip(mu, 0.1, None)
    ausencias_3m = rng.poisson(0.8 * mu)
    dias_mes = rng.poisson(0.9 * mu)
    proximo = rng.poisson(np.clip(0.4 * mu + 0.5 * dias_mes + 0.1 * ausencias_3m, 0.05, None))
    df = pd.DataFrame(
        {
            "id_empleado": [f"E{i + 1:05d}" for i in range(n)],
            "departamento": depto,
            "tipo_contrato": contrato,
            "antiguedad_meses": antig,
            "turno": turno,
            "horas_extra_mes": horas_extra,
            "carga_trabajo_indice": carga,
            "ausencias_ultimos_3m": ausencias_3m,
            "dias_ausencia_mes_actual": dias_mes,
            "vacaciones_pendientes_dias": vacaciones,
            "formacion_horas_anio": formacion,
            "dias_ausencia_proximo_mes": proximo,
        }
    )
    df["horas_extra_mes"] = _blank(rng, df["horas_extra_mes"], 0.05)
    df["carga_trabajo_indice"] = _blank(rng, df["carga_trabajo_indice"], 0.04)
    return df, None


def _reposicion(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n_prod, n_weeks = 16, 104
    semanas = pd.date_range("2024-01-01", periods=n_weeks, freq="W-MON")
    cats = ["bebidas", "limpieza", "snacks", "higiene"]
    rows: list[dict] = []
    for p in range(n_prod):
        code = f"SKU{p + 1:02d}"
        cat = cats[p % len(cats)]
        base = rng.uniform(25, 140)
        coste = round(float(rng.uniform(0.8, 12.0)), 2)
        lead = int(rng.integers(2, 15))
        promo = (rng.random(n_weeks) < 0.15).astype(int)
        woy = np.asarray(semanas.isocalendar().week)
        seas = 1 + (0.3 if cat == "bebidas" else 0.05) * np.sin(2 * np.pi * (woy - 14) / 52)
        festiva = np.isin(woy, [1, 15, 16, 33, 44, 52]).astype(int)
        lam = base * seas * (1 + 0.25 * promo) * (1 + 0.2 * festiva)
        ventas = rng.poisson(lam)
        stock = np.clip(np.round(lam * rng.uniform(0.2, 1.5, n_weeks)), 0, None).astype(int)
        pendientes = rng.poisson(lam * 0.3 * lead / 7.0).astype(int)
        lead_row = np.clip(lead + rng.integers(-1, 2, n_weeks), 1, 21)
        safety = lam * lead_row / 14.0
        # Units to reorder next week: next week's demand plus safety, minus what is
        # already on the shelf or on order. Next week's sales are not known today.
        for w in range(n_weeks - 1):
            target = max(0, round(ventas[w + 1] + safety[w] - stock[w] - pendientes[w]))
            prev = ventas[w - 1] if w >= 1 else np.nan
            media4 = float(np.mean(ventas[max(0, w - 4) : w])) if w >= 1 else np.nan
            rows.append(
                {
                    "semana": semanas[w].strftime("%Y-%m-%d"),
                    "codigo_producto": code,
                    "categoria": cat,
                    "stock_actual_uds": int(stock[w]),
                    "pedidos_pendientes_uds": int(pendientes[w]),
                    "ventas_semana_anterior_uds": prev,
                    "ventas_media_4s_uds": round(media4, 2) if w >= 1 else np.nan,
                    "dias_entrega_proveedor": float(lead_row[w]),
                    "precio_coste_eur": coste,
                    "promocion_proxima_semana": int(promo[w + 1]),
                    "unidades_a_reponer_proxima_semana": int(target),
                }
            )
    df = pd.DataFrame(rows)
    df["dias_entrega_proveedor"] = _blank(rng, df["dias_entrega_proveedor"], 0.03)
    return df, None


def _campana(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    """A past discount campaign with a random control group (about 30%).

    Example data for "who should get the discount?": the offer moves lapsing
    buyers and coupon users, does nothing for loyal recent buyers and puts off
    some store customers, so uplift has persuadables and sleeping dogs to find.
    The offer was handed out at random, so the two groups are comparable.
    """
    n = 3000
    region = _pick(rng, ["norte", "sur", "centro", "este"], [0.25, 0.25, 0.3, 0.2], n)
    canal = _pick(rng, ["web", "tienda", "app"], [0.5, 0.3, 0.2], n)
    meses = rng.integers(1, 73, n)
    pedidos = rng.poisson(np.where(canal == "app", 6.0, 4.0), n)
    ticket = np.clip(rng.gamma(4.0, 9.0, n), 5.0, None)
    gasto = np.round(pedidos * ticket, 2)
    dias = np.clip(rng.gamma(1.5, 45.0, n), 1, 365).round().astype(int)
    cupones = rng.poisson(np.where(canal == "web", 1.5, 0.6), n)
    oferta = (rng.random(n) < 0.7).astype(int)
    base = (
        -1.7
        + 0.12 * np.minimum(pedidos, 12)
        - 0.006 * dias
        + 0.004 * meses
        + np.where(canal == "app", 0.3, 0.0)
        + rng.normal(0, 0.4, n)
    )
    efecto = (
        1.1 * ((dias > 60) & (dias <= 200))
        + 0.35 * np.minimum(cupones, 3)
        - 0.6 * ((pedidos >= 8) & (dias <= 30))
        - 0.4 * (canal == "tienda")
    )
    compro = (rng.random(n) < _sigmoid(base + oferta * efecto)).astype(int)
    df = pd.DataFrame(
        {
            "id_cliente": [f"C{i + 1:05d}" for i in range(n)],
            "region": region,
            "canal": canal,
            "meses_como_cliente": meses,
            "pedidos_12m": pedidos,
            "gasto_12m": gasto,
            "dias_desde_ultima_compra": dias,
            "cupones_usados_12m": cupones,
            "recibio_oferta": oferta,
            "compro": compro,
        }
    )
    df["region"] = _blank(rng, df["region"], 0.04)
    df["gasto_12m"] = _blank(rng, df["gasto_12m"], 0.03)
    return df, None


def _encuestas(rng: np.random.Generator) -> tuple[pd.DataFrame, None]:
    n = 1500

    def answer(mu: float, sd: float = 1.0) -> np.ndarray:
        return np.clip(np.round(rng.normal(mu, sd, n)), 1, 5)

    producto = answer(3.8, 0.9)
    precio = answer(3.4, 1.0)
    atencion = answer(3.7, 1.1)
    entrega = answer(3.9, 0.9)
    facilidad = answer(3.6, 1.0)
    contactos = np.clip(rng.poisson(0.7, n), 0, 10)
    meses = np.clip(rng.gamma(2.0, 14.0, n), 1, 240).round()
    z = (
        -0.9
        + 0.9 * (producto - 3.5)
        + 0.6 * (atencion - 3.5)
        + 0.4 * (precio - 3.5)
        + 0.3 * (entrega - 3.5)
        + 0.5 * (facilidad - 3.5)
        - 0.35 * contactos
        + 0.01 * meses
        + rng.normal(0, 0.5, n)
    )
    rec = (rng.random(n) < _sigmoid(z)).astype(int)
    fecha = pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 365, n), "D")
    df = pd.DataFrame(
        {
            "id_encuesta": [f"R{i + 1:05d}" for i in range(n)],
            "fecha_respuesta": fecha.strftime("%Y-%m-%d"),
            "valoracion_producto": producto,
            "valoracion_precio": precio,
            "valoracion_atencion": atencion,
            "valoracion_entrega": entrega,
            "facilidad_web": facilidad,
            "veces_contacto_soporte": contactos,
            "meses_como_cliente": meses,
            "recomendaria": rec,
        }
    )
    df["valoracion_entrega"] = _blank(rng, df["valoracion_entrega"], 0.2)
    df["facilidad_web"] = _blank(rng, df["facilidad_web"], 0.15)
    return df, None


_GENERATORS: dict[str, Callable[[np.random.Generator], tuple[pd.DataFrame, np.ndarray | None]]] = {
    "caso_tienda_diaria": _tienda_diaria,
    "caso_morosidad": _morosidad,
    "caso_absentismo": _absentismo,
    "caso_reposicion": _reposicion,
    "caso_encuestas": _encuestas,
    "caso_campana": _campana,
    "caso_abandono": _abandono,
    "caso_ventas": _ventas,
    "caso_riesgo_pago": _riesgo_pago,
    "caso_vivienda": _vivienda,
    "caso_leads": _leads,
    "caso_segmentos": _segmentos,
    "caso_transacciones": _transacciones,
    "caso_demanda": _demanda,
}

DATASET_NAMES: tuple[str, ...] = tuple(_GENERATORS)


def generate(name: str) -> tuple[pd.DataFrame, np.ndarray | None]:
    """Build dataset ``name`` from its fixed seed: ``(frame, planted_anomalies or None)``."""
    if name not in _GENERATORS:
        raise KeyError(f"unknown use-case dataset {name!r}")
    return _GENERATORS[name](np.random.default_rng(SEEDS[name]))


def to_csv_bytes(df: pd.DataFrame) -> bytes:
    """The exact bytes committed for ``df``: UTF-8, ``\\n`` line ends, no index."""
    return df.to_csv(index=False, lineterminator="\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=Path("datasets"), help="target directory")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for name in DATASET_NAMES:
        frame, _ = generate(name)
        path = args.out / f"{name}.csv"
        path.write_bytes(to_csv_bytes(frame))
        print(f"{path}  {len(frame)} rows  {path.stat().st_size} bytes")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
