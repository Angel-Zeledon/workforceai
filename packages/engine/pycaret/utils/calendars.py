"""National holidays and retail events as forecasting features.

Sales peaks in Latin America and Spain follow moving dates: Easter, holidays
that a law moves to the next Monday (Colombia's Ley Emiliani, Mexico's
"lunes" holidays, Argentina's and Chile's movable days) and retail campaigns
such as Hot Sale or Buen Fin. A model can only anticipate them when they are
columns of the data, so :func:`calendar_features` turns a time index into
three columns that models with exogenous inputs use:

``cal_holiday``
    1 on a national holiday (for weekly / monthly periods: how many of its
    days are holidays).
``cal_bridge``
    1 on a working day squeezed between a holiday and the weekend (a
    "puente": the Monday before a Tuesday holiday, the Friday after a
    Thursday one).
``cal_event``
    1 on a day of a retail event of that country (Black Friday, Cyber
    Monday, Hot Sale, Buen Fin).

The rules are written out here (no third-party calendar package). They cover
national holidays only; regional holidays and one-off decrees (an extra
bridge day declared for tourism) are not included. Retail events are run by
private organisers, so their dates are the usual pattern, not a decree:
a business with exact dates should bring them as its own 0/1 column.

Pure functions, no state: the same index always gives the same columns.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

#: Countries with a holiday calendar (ISO 3166-1 alpha-2).
COUNTRIES: tuple[str, ...] = ("AR", "CL", "CO", "CR", "ES", "MX", "PE", "US")
#: Columns :func:`calendar_features` adds, in order.
FEATURE_COLUMNS: tuple[str, ...] = ("cal_holiday", "cal_bridge", "cal_event")

_MON, _TUE, _WED, _THU, _FRI, _SAT, _SUN = range(7)


def easter(year: int) -> date:
    """Western (Gregorian) Easter Sunday of ``year`` (anonymous algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month, day = divmod(h + l_ - 7 * m + 114, 31)
    return date(year, month, day + 1)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The ``n``-th ``weekday`` (0 = Monday) of a month; ``n = -1`` is the last."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _next_monday(d: date) -> date:
    """``d`` itself on a Monday, else the following Monday (Colombia's Ley 51 de 1983)."""
    return d + timedelta(days=(7 - d.weekday()) % 7)


def _ar_movable(d: date) -> date:
    """Argentina, Ley 27.399: Tue/Wed go to the Monday before, Thu/Fri to the Monday after."""
    wd = d.weekday()
    if wd in (_TUE, _WED):
        return d - timedelta(days=wd)
    if wd in (_THU, _FRI):
        return d + timedelta(days=7 - wd)
    return d


def _cl_movable(d: date) -> date:
    """Chile, Ley 19.668: Tue-Thu go to that week's Monday, Friday to the next Monday."""
    wd = d.weekday()
    if wd in (_TUE, _WED, _THU):
        return d - timedelta(days=wd)
    if wd == _FRI:
        return d + timedelta(days=3)
    return d


def _cl_reformation(year: int) -> date:
    """Chile, Ley 20.299: 31 October; on a Tuesday it moves to Friday 27, on a Wednesday to Friday 2 November."""
    d = date(year, 10, 31)
    if d.weekday() == _TUE:
        return d - timedelta(days=4)
    if d.weekday() == _WED:
        return d + timedelta(days=2)
    return d


def _cl_solstice(year: int) -> date:
    """Chile's Indigenous Peoples' Day, the winter solstice: 20 or 21 June.

    The solstice drifts within the four-year leap cycle; this approximation
    (20 June in a leap year and the year after) holds for the 2020s and 2030s.
    """
    return date(year, 6, 20 if year % 4 in (0, 1) else 21)


def _us_observed(d: date) -> date:
    """US federal rule: a Saturday holiday is observed on Friday, a Sunday one on Monday."""
    if d.weekday() == _SAT:
        return d - timedelta(days=1)
    if d.weekday() == _SUN:
        return d + timedelta(days=1)
    return d


def _fixed(year: int, days: Iterable[tuple[int, int, str]]) -> dict[date, str]:
    return {date(year, m, d): name for m, d, name in days}


def _holidays_es(year: int) -> dict[date, str]:
    e = easter(year)
    out = _fixed(
        year,
        [
            (1, 1, "new_year"),
            (1, 6, "epiphany"),
            (5, 1, "labour_day"),
            (8, 15, "assumption"),
            (10, 12, "national_day"),
            (11, 1, "all_saints"),
            (12, 6, "constitution_day"),
            (12, 8, "immaculate_conception"),
            (12, 25, "christmas"),
        ],
    )
    out[e - timedelta(days=2)] = "good_friday"
    return out


def _holidays_mx(year: int) -> dict[date, str]:
    e = easter(year)
    out = _fixed(
        year,
        [(1, 1, "new_year"), (5, 1, "labour_day"), (9, 16, "independence"), (12, 25, "christmas")],
    )
    out[nth_weekday(year, 2, _MON, 1)] = "constitution_day"
    out[nth_weekday(year, 3, _MON, 3)] = "benito_juarez"
    out[nth_weekday(year, 11, _MON, 3)] = "revolution_day"
    if year >= 2024 and (year - 2024) % 6 == 0:
        out[date(year, 10, 1)] = "presidential_inauguration"
    # Holy Thursday and Good Friday are not statutory rest days, but most shops
    # and offices close: for sales they behave like holidays.
    out[e - timedelta(days=3)] = "holy_thursday"
    out[e - timedelta(days=2)] = "good_friday"
    return out


def _holidays_co(year: int) -> dict[date, str]:
    e = easter(year)
    out = _fixed(
        year,
        [
            (1, 1, "new_year"),
            (5, 1, "labour_day"),
            (7, 20, "independence"),
            (8, 7, "battle_of_boyaca"),
            (12, 8, "immaculate_conception"),
            (12, 25, "christmas"),
        ],
    )
    # Ley Emiliani: these move to the following Monday.
    for m, d, name in (
        (1, 6, "epiphany"),
        (3, 19, "saint_joseph"),
        (6, 29, "saints_peter_and_paul"),
        (8, 15, "assumption"),
        (10, 12, "columbus_day"),
        (11, 1, "all_saints"),
        (11, 11, "cartagena_independence"),
    ):
        out[_next_monday(date(year, m, d))] = name
    out[e - timedelta(days=3)] = "holy_thursday"
    out[e - timedelta(days=2)] = "good_friday"
    out[e + timedelta(days=43)] = "ascension"
    out[e + timedelta(days=64)] = "corpus_christi"
    out[e + timedelta(days=71)] = "sacred_heart"
    return out


def _holidays_ar(year: int) -> dict[date, str]:
    e = easter(year)
    out = _fixed(
        year,
        [
            (1, 1, "new_year"),
            (3, 24, "memorial_day"),
            (4, 2, "malvinas"),
            (5, 1, "labour_day"),
            (5, 25, "may_revolution"),
            (6, 20, "flag_day"),
            (7, 9, "independence"),
            (12, 8, "immaculate_conception"),
            (12, 25, "christmas"),
        ],
    )
    out[e - timedelta(days=48)] = "carnival"
    out[e - timedelta(days=47)] = "carnival"
    out[e - timedelta(days=2)] = "good_friday"
    for m, d, name in (
        (6, 17, "guemes"),
        (8, 17, "san_martin"),
        (10, 12, "cultural_diversity"),
        (11, 20, "national_sovereignty"),
    ):
        out[_ar_movable(date(year, m, d))] = name
    return out


def _holidays_cl(year: int) -> dict[date, str]:
    e = easter(year)
    out = _fixed(
        year,
        [
            (1, 1, "new_year"),
            (5, 1, "labour_day"),
            (5, 21, "navy_day"),
            (7, 16, "our_lady_of_mount_carmel"),
            (8, 15, "assumption"),
            (9, 18, "independence"),
            (9, 19, "army_day"),
            (11, 1, "all_saints"),
            (12, 8, "immaculate_conception"),
            (12, 25, "christmas"),
        ],
    )
    out[e - timedelta(days=2)] = "good_friday"
    out[e - timedelta(days=1)] = "holy_saturday"
    out[_cl_solstice(year)] = "indigenous_peoples_day"
    out[_cl_movable(date(year, 6, 29))] = "saints_peter_and_paul"
    out[_cl_movable(date(year, 10, 12))] = "meeting_of_two_worlds"
    out[_cl_reformation(year)] = "reformation_day"
    return out


def _holidays_pe(year: int) -> dict[date, str]:
    e = easter(year)
    days = [
        (1, 1, "new_year"),
        (5, 1, "labour_day"),
        (6, 29, "saints_peter_and_paul"),
        (7, 28, "independence"),
        (7, 29, "independence"),
        (8, 30, "santa_rosa"),
        (10, 8, "battle_of_angamos"),
        (11, 1, "all_saints"),
        (12, 8, "immaculate_conception"),
        (12, 25, "christmas"),
    ]
    if year >= 2022:
        days += [(8, 6, "battle_of_junin"), (12, 9, "battle_of_ayacucho")]
    if year >= 2023:
        days.append((7, 23, "air_force_day"))
    if year >= 2024:
        days.append((6, 7, "battle_of_arica"))
    out = _fixed(year, days)
    out[e - timedelta(days=3)] = "holy_thursday"
    out[e - timedelta(days=2)] = "good_friday"
    return out


def _holidays_cr(year: int) -> dict[date, str]:
    e = easter(year)
    days = [
        (1, 1, "new_year"),
        (4, 11, "juan_santamaria"),
        (5, 1, "labour_day"),
        (7, 25, "guanacaste"),
        (8, 2, "our_lady_of_the_angels"),
        (8, 15, "mothers_day"),
        (9, 15, "independence"),
        (12, 25, "christmas"),
    ]
    if year >= 2020:
        days.append((12, 1, "army_abolition"))
    if year >= 2021:
        days.append((8, 31, "black_persons_day"))
    out = _fixed(year, days)
    out[e - timedelta(days=3)] = "holy_thursday"
    out[e - timedelta(days=2)] = "good_friday"
    return out


def _holidays_us(year: int) -> dict[date, str]:
    fixed = [
        (1, 1, "new_year"),
        (7, 4, "independence"),
        (11, 11, "veterans_day"),
        (12, 25, "christmas"),
    ]
    if year >= 2021:
        fixed.append((6, 19, "juneteenth"))
    out: dict[date, str] = {}
    for m, d, name in fixed:
        day = date(year, m, d)
        out[day] = name
        out.setdefault(_us_observed(day), name)
    out[nth_weekday(year, 1, _MON, 3)] = "martin_luther_king"
    out[nth_weekday(year, 2, _MON, 3)] = "presidents_day"
    out[nth_weekday(year, 5, _MON, -1)] = "memorial_day"
    out[nth_weekday(year, 9, _MON, 1)] = "labor_day"
    out[nth_weekday(year, 10, _MON, 2)] = "columbus_day"
    out[nth_weekday(year, 11, _THU, 4)] = "thanksgiving"
    return out


_RULES = {
    "AR": _holidays_ar,
    "CL": _holidays_cl,
    "CO": _holidays_co,
    "CR": _holidays_cr,
    "ES": _holidays_es,
    "MX": _holidays_mx,
    "PE": _holidays_pe,
    "US": _holidays_us,
}


def _check_country(country: str) -> str:
    code = str(country or "").strip().upper()
    if code not in _RULES:
        raise ValueError(f"no holiday calendar for {country!r}; choose one of {list(COUNTRIES)}")
    return code


def holidays(country: str, years: Iterable[int]) -> dict[date, str]:
    """National holidays of ``country`` in ``years`` as ``{date: name}``."""
    rule = _RULES[_check_country(country)]
    out: dict[date, str] = {}
    for year in years:
        out.update(rule(int(year)))
    return out


def _span(start: date, days: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(days)]


def retail_events(country: str, years: Iterable[int]) -> dict[date, str]:
    """Days of the usual retail campaigns of ``country`` as ``{date: name}``.

    Black Friday (the day after US Thanksgiving) and Cyber Monday (the Monday
    after it) everywhere; in Mexico Hot Sale (from the last Monday of May,
    nine days) and Buen Fin (the Friday before the third Monday of November to
    that Monday); in Argentina Hot Sale (from the second Monday of May, three
    days). Organisers set the exact dates each year; these are the patterns.
    """
    code = _check_country(country)
    out: dict[date, str] = {}
    for year in (int(y) for y in years):
        thanksgiving = nth_weekday(year, 11, _THU, 4)
        out[thanksgiving + timedelta(days=1)] = "black_friday"
        out[thanksgiving + timedelta(days=4)] = "cyber_monday"
        if code == "MX":
            for d in _span(nth_weekday(year, 5, _MON, -1), 9):
                out[d] = "hot_sale"
            revolution = nth_weekday(year, 11, _MON, 3)
            for d in _span(revolution - timedelta(days=3), 4):
                out[d] = "buen_fin"
        elif code == "AR":
            for d in _span(nth_weekday(year, 5, _MON, 2), 3):
                out[d] = "hot_sale"
    return out


def bridge_days(holiday_days: Iterable[date]) -> set[date]:
    """Working days between a holiday and the weekend (the "puente")."""
    hol = set(holiday_days)
    out: set[date] = set()
    for h in hol:
        if h.weekday() == _TUE:
            out.add(h - timedelta(days=1))
        elif h.weekday() == _THU:
            out.add(h + timedelta(days=1))
    return {d for d in out if d not in hol}


def calendar_features(index: Any, country: str, *, events: bool = True) -> Any:
    """Holiday, bridge-day and retail-event columns for a time index.

    Parameters
    ----------
    index : pandas.DatetimeIndex or pandas.PeriodIndex
        The series' time index. Daily (or finer) stamps get 0/1 flags; a
        weekly, monthly or longer period gets how many of its days are
        holidays / bridge days / event days.
    country : str
        One of :data:`COUNTRIES`.
    events : bool, default True
        Fill ``cal_event``; ``False`` leaves it out of the result.

    Returns
    -------
    pandas.DataFrame
        Indexed like ``index``; columns from :data:`FEATURE_COLUMNS`.
    """
    import numpy as np
    import pandas as pd

    code = _check_country(country)
    if isinstance(index, pd.PeriodIndex):
        starts = index.start_time.normalize()
        ends = index.end_time.normalize()
    else:
        stamps = pd.DatetimeIndex(index)
        starts = ends = stamps.normalize()
    columns = list(FEATURE_COLUMNS if events else FEATURE_COLUMNS[:2])
    if len(index) == 0:
        return pd.DataFrame(columns=columns, index=index, dtype=float)
    years = range(int(starts.min().year) - 1, int(ends.max().year) + 2)
    hol = set(holidays(code, years))
    sets = {"cal_holiday": hol, "cal_bridge": bridge_days(hol)}
    if events:
        sets["cal_event"] = set(retail_events(code, years))
    out: dict[str, Any] = {}
    if bool((starts == ends).all()):
        days = [d.date() for d in starts]
        for name in columns:
            out[name] = np.array([1.0 if d in sets[name] else 0.0 for d in days])
    else:
        spans = [
            [d.date() for d in pd.date_range(s, e, freq="D")]
            for s, e in zip(starts, ends, strict=True)
        ]
        for name in columns:
            out[name] = np.array([float(sum(d in sets[name] for d in span)) for span in spans])
    return pd.DataFrame(out, index=index)
