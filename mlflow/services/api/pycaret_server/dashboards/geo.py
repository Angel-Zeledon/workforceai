"""Bundled choropleth geometry (Natural Earth, public domain; ``scripts/build_geo_maps.py``) and region matching.

A map is ``{"viewBox": [0, 0, w, h], "features": [{"id", "a3", "name", "d"}]}`` with ``d`` an SVG path in
the viewBox. No tile server, no network, no map library: the web app, the public page and the export
draw the same paths.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

REGIONS = ("world", "us")
_DIR = Path(__file__).parent / "geo"

# Names people write that are not the Natural Earth name (compared after ``_norm``).
_ALIASES = {
    "world": {
        "usa": "US", "united states of america": "US", "estados unidos": "US", "uk": "GB", "great britain": "GB",
        "united kingdom": "GB", "reino unido": "GB", "espana": "ES", "spain": "ES", "alemania": "DE", "germany": "DE",
        "francia": "FR", "france": "FR", "italia": "IT", "italy": "IT", "mexico": "MX", "brasil": "BR", "brazil": "BR",
        "japon": "JP", "japan": "JP", "china": "CN", "india": "IN", "canada": "CA", "portugal": "PT",
        "paises bajos": "NL", "holanda": "NL", "netherlands": "NL", "suiza": "CH", "switzerland": "CH",
        "russia": "RU", "rusia": "RU", "korea": "KR", "south korea": "KR", "corea del sur": "KR",
        "czech republic": "CZ", "czechia": "CZ", "republica checa": "CZ", "suecia": "SE", "noruega": "NO",
        "dinamarca": "DK", "irlanda": "IE", "belgica": "BE", "austria": "AT", "polonia": "PL", "turquia": "TR",
        "grecia": "GR", "argentina": "AR", "chile": "CL", "colombia": "CO", "peru": "PE", "australia": "AU",
    },
    "us": {},
}


def _norm(v: Any) -> str:
    s = unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


@lru_cache(maxsize=4)
def load(region: str) -> dict[str, Any]:
    if region not in REGIONS:
        raise KeyError(region)
    return json.loads((_DIR / f"{region}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _index(region: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    feats = load(region)["features"]
    for f in feats:
        for key in (f["id"].lower(), f["a3"].lower(), _norm(f["name"])):
            out.setdefault(key, f)
    for alias, ident in _ALIASES.get(region, {}).items():
        hit = next((f for f in feats if f["id"] == ident), None)
        if hit is not None:
            out.setdefault(alias, hit)
    return out


def match(region: str, label: Any) -> dict[str, Any] | None:
    """The map feature a cell value names (ISO 2 / ISO 3 code, or the name), else ``None``."""
    if label is None:
        return None
    idx = _index(region)
    s = str(label).strip()
    return idx.get(s.lower()) or idx.get(_norm(s))


def regions_of(region: str, labels: list[Any], values: list[Any]) -> tuple[list[dict[str, Any]], int]:
    """``([{id, name, value}], unmatched)``: values of the same region add up."""
    acc: dict[str, dict[str, Any]] = {}
    unmatched = 0
    for lab, val in zip(labels, values, strict=False):
        f = match(region, lab)
        if f is None or not isinstance(val, int | float) or isinstance(val, bool):
            unmatched += 1 if f is None else 0
            continue
        slot = acc.setdefault(f["id"], {"id": f["id"], "name": f["name"], "value": 0})
        slot["value"] += val
    return list(acc.values()), unmatched
