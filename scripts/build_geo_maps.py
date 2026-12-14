"""Build the bundled choropleth geometry of dashboards (``dashboards/geo/*.json``).

Input: Natural Earth GeoJSON (public domain, https://www.naturalearthdata.com): 110m countries and
110m admin-1 (the United States are the only country that file carries states for). Output: one
compact JSON per map with every region as an already projected SVG path, so no map library and no
tile server is needed by the web app, the public page or the PDF/PNG export.

    python scripts/build_geo_maps.py ne_110m_admin_0_countries.geojson ne_110m_admin_1_states_provinces.geojson

Projection: equirectangular for the world, Albers-like cosine scaling for the US. Lines are thinned
with Ramer-Douglas-Peucker; coordinates are rounded to one decimal.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "services/api/pycaret_server/dashboards/geo"


def rdp(points: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = math.hypot(dx, dy)
    far, idx = 0.0, 0
    for i in range(1, len(points) - 1):
        x, y = points[i]
        if norm < 1e-9:  # a closed ring: distance to its start point
            d = math.hypot(x - x1, y - y1)
        else:
            d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
        if d > far:
            far, idx = d, i
    if far <= eps:
        return [points[0], points[-1]]
    return rdp(points[: idx + 1], eps)[:-1] + rdp(points[idx:], eps)


def rings_of(geom: dict) -> list[list[list[float]]]:
    if geom["type"] == "Polygon":
        return [r for poly in [geom["coordinates"]] for r in poly[:1]]
    if geom["type"] == "MultiPolygon":
        return [poly[0] for poly in geom["coordinates"]]
    return []


def build(features: list[dict], pick, project, scale: float, eps: float, min_area: float) -> dict:
    out = []
    xs, ys = [], []
    for f in features:
        ident = pick(f["properties"])
        if ident is None:
            continue
        paths = []
        for ring in rings_of(f["geometry"]):
            pts = [project(lon, lat) for lon, lat in ring]
            pts = [(x * scale, y * scale) for x, y in pts]
            area = abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2
            if area < min_area:
                continue
            pts = rdp(pts, eps)
            if len(pts) < 3:
                continue
            xs += [p[0] for p in pts]
            ys += [p[1] for p in pts]
            paths.append(pts)
        if not paths:
            continue
        out.append({"id": ident[0], "a3": ident[1], "name": ident[2], "pts": paths})
    x0, y0 = min(xs), min(ys)
    feats = []
    for o in out:
        d = ""
        for pts in o["pts"]:
            d += "M" + "L".join(f"{p[0] - x0:.1f},{p[1] - y0:.1f}" for p in pts) + "Z"
        feats.append({"id": o["id"], "a3": o["a3"], "name": o["name"], "d": d})
    return {"viewBox": [0, 0, round(max(xs) - x0, 1), round(max(ys) - y0, 1)], "features": feats}


def main(world: str, states: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    w = json.load(open(world))

    def pick_world(p: dict):
        a2 = p.get("ISO_A2")
        if a2 in (None, "-99"):
            a2 = p.get("ISO_A2_EH")
        if a2 in (None, "-99"):
            a2 = p.get("WB_A2")
        a3 = p.get("ADM0_A3") or p.get("ISO_A3")
        if a2 in (None, "-99") or p.get("NAME") == "Antarctica":
            return None
        return a2, a3, p.get("NAME")

    world_map = build(w["features"], pick_world, lambda lon, lat: (lon + 180, 90 - lat), 3.0, 0.9, 0.5)
    (OUT / "world.json").write_text(json.dumps(world_map, separators=(",", ":"), ensure_ascii=False))
    s = json.load(open(states))
    us = [f for f in s["features"] if f["properties"].get("iso_a2") == "US"]

    def pick_us(p: dict):
        return p["postal"], p.get("adm1_code", "")[:3], p["name"]

    us_map = build(
        us,
        pick_us,
        lambda lon, lat: ((lon + 98) * math.cos(math.radians(lat * 0.9)) + 100, 55 - lat),
        12.0,
        1.2,
        2.0,
    )
    (OUT / "us.json").write_text(json.dumps(us_map, separators=(",", ":"), ensure_ascii=False))
    for n in ("world", "us"):
        p = OUT / f"{n}.json"
        print(n, p.stat().st_size, "bytes")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
