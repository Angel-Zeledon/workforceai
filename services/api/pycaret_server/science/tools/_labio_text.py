"""Delimited instrument exports and plate-reader grids."""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.science.errors import bad_input
from pycaret_server.science.result import L

MAX_LINES = 1_000_000
_NUM = re.compile(r"^[+-]?(?:\d+[.,]?\d*|[.,]\d+)(?:[eE][+-]?\d+)?$")
_PRIORITY = ["\t", ";", "|", ",", " "]


def is_num(cell: str) -> bool:
    return bool(_NUM.match(cell.strip()))


def to_float(cell: str, decimal: str) -> float | None:
    c = cell.strip()
    if not c:
        return None
    if decimal == ",":
        c = c.replace(".", "").replace(",", ".") if re.search(r"\d\.\d{3}(?!\d)", c) and "," in c else c.replace(",", ".")
    elif decimal == "." and "," in c and "." not in c:
        return None
    try:
        return float(c)
    except ValueError:
        return None


def split_line(line: str, delim: str) -> list[str]:
    if delim == " ":
        return line.split()
    cells = line.split(delim)
    if delim == ",":  # honour simple double-quoted cells
        if '"' in line:
            import csv

            try:
                return next(csv.reader([line], delimiter=","))
            except (csv.Error, StopIteration):
                return cells
    return [c.strip().strip('"') for c in cells] if delim != "," else [c.strip() for c in cells]


def detect_delimiter(lines: list[str]) -> str:
    sample = [ln for ln in lines if ln.strip()][-60:] or lines[:60]
    best, best_score = " ", -1.0
    for d in _PRIORITY:
        counts = [len(split_line(ln, d)) for ln in sample]
        if not counts:
            continue
        modal = max(set(counts), key=counts.count)
        if modal < 2:
            continue
        consistency = counts.count(modal) / len(counts)
        if consistency < 0.7:
            continue
        score = consistency * 10 + (0.5 if d != " " else 0) + min(modal, 20) * 0.01 - _PRIORITY.index(d) * 0.001
        if score > best_score:
            best, best_score = d, score
    return best


def is_comment(line: str, delim: str) -> bool:
    s = line.lstrip()
    return s.startswith(("#", "//", "%")) or (s.startswith(";") and delim != ";")


def kv(line: str) -> tuple[str, str]:
    s = line.strip().lstrip("#;/% ").strip()
    for sep in (":", "=", "\t", ";"):
        if sep in s:
            k, _, v = s.partition(sep)
            if k.strip():
                return k.strip()[:120], v.strip()[:500]
    return "", s[:500]


def parse_delimited(text: str, *, decimal: str = "auto", delimiter: str = "auto") -> dict[str, Any]:
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise bad_input("The file has too many lines.", "El archivo tiene demasiadas líneas.")
    lines = [ln for ln in lines if ln.strip()]
    if not lines:
        raise bad_input("The file has no content.", "El archivo no tiene contenido.")
    delim = {"tab": "\t", "semicolon": ";", "comma": ",", "space": " ", "pipe": "|"}.get(delimiter) or detect_delimiter(
        [ln for ln in lines if not is_comment(ln, ";")] or lines)
    body: list[tuple[int, str]] = []
    meta: list[tuple[str, str]] = []
    for i, ln in enumerate(lines):
        if is_comment(ln, delim):
            meta.append(kv(ln))
        else:
            body.append((i, ln))
    cells = [split_line(ln, delim) for _, ln in body]
    dec = decimal
    if dec == "auto":
        comma = sum(1 for r in cells for c in r if re.match(r"^[+-]?\d+,\d+$", c.strip()))
        dot = sum(1 for r in cells for c in r if re.match(r"^[+-]?\d+\.\d+$", c.strip()))
        dec = "," if delim != "," and comma > dot else "."

    def numfrac(row: list[str]) -> float:
        nonempty = [c for c in row if c.strip()]
        return sum(1 for c in nonempty if is_num(c)) / len(nonempty) if nonempty else 0.0

    first = None
    for i in range(len(cells)):
        r = cells[i]
        if len(r) >= 1 and numfrac(r) >= 0.7 and (i + 1 >= len(cells) or numfrac(cells[i + 1]) >= 0.7 or len(cells) - i <= 2):
            first = i
            break
    if first is None:
        raise bad_input("No numeric data rows were found in the file.", "No se encontraron filas de datos numéricos en el archivo.")
    ncols = max(set(len(r) for r in cells[first: first + 50]), key=[len(r) for r in cells[first: first + 50]].count)
    head_rows: list[list[str]] = []
    j = first - 1
    while j >= 0 and len(head_rows) < 2 and len(cells[j]) == ncols and numfrac(cells[j]) < 0.5:
        head_rows.insert(0, cells[j])
        j -= 1
    for k in range(j + 1):  # non-comment lines above the header are metadata too
        kk, vv = kv(body[k][1])
        meta.append((kk, vv))
    names = units = None
    if len(head_rows) == 2:
        names, units = head_rows
    elif len(head_rows) == 1:
        names = head_rows[0]
    if names is None:
        names = [f"col{i + 1}" for i in range(ncols)]
    names = [(n.strip() or f"col{i + 1}") for i, n in enumerate(names)]
    cols: list[list[float | None]] = [[] for _ in range(ncols)]
    skipped = 0
    for r in cells[first:]:
        if len(r) != ncols or numfrac(r) < 0.5:
            skipped += 1
            continue
        for c in range(ncols):
            cols[c].append(to_float(r[c], dec))
    if not cols[0]:
        raise bad_input("No numeric data rows were found in the file.", "No se encontraron filas de datos numéricos en el archivo.")
    return {"delimiter": delim, "decimal": dec, "names": names, "units": units, "columns": cols, "meta": [m for m in meta if m != ("", "")],
            "skipped": skipped, "nrows": len(cols[0])}


# ----------------------------------------------------------------------------- plate grids

def find_plates(rows: list[list[Any]]) -> list[dict[str, Any]]:
    """Plates found in a grid of cells: blocks of rows led by consecutive letters A, B, C..."""
    plates: list[dict[str, Any]] = []
    i, n = 0, len(rows)

    def lead(row: list[Any]) -> tuple[str, int] | None:
        for k, c in enumerate(row[:3]):
            s = str(c).strip() if c is not None else ""
            if not s:
                continue
            return (s, k) if len(s) == 1 and s.isalpha() and s.isupper() else None
        return None

    while i < n:
        ld = lead(rows[i])
        if ld and ld[0] == "A":
            block = [(rows[i], ld[1])]
            expect = ord("B")
            j = i + 1
            while j < n:
                lj = lead(rows[j])
                if lj and ord(lj[0]) == expect:
                    block.append((rows[j], lj[1]))
                    expect += 1
                    j += 1
                else:
                    break
            if len(block) >= 2:
                width = max(len(r) - k - 1 for r, k in block)
                data = []
                for r, k in block:
                    vals = list(r[k + 1:])
                    vals += [None] * (width - len(vals))
                    data.append(vals)
                while width and all(str(v).strip() == "" if v is not None else True for v in (row[width - 1] for row in data)):
                    width -= 1
                    data = [row[:width] for row in data]
                if width >= 2:
                    plates.append({"letters": [chr(ord("A") + k) for k in range(len(block))], "data": data, "width": width, "start": i})
            i = j
        else:
            i += 1
    return plates


def plate_label(nr: int, nc: int) -> str:
    return {(8, 12): "96-well", (16, 24): "384-well", (4, 6): "24-well", (2, 3): "6-well", (6, 8): "48-well", (32, 48): "1536-well"}.get((nr, nc), f"{nr}x{nc}")


def plate_values(plate: dict[str, Any], decimal: str) -> list[list[float | None]]:
    out = []
    for row in plate["data"]:
        vals: list[float | None] = []
        for c in row:
            if isinstance(c, (int, float)) and not isinstance(c, bool):
                vals.append(float(c))
            else:
                vals.append(to_float(str(c), decimal) if c is not None else None)
        out.append(vals)
    return out


def describe_split(text: str) -> tuple[list[list[str]], str]:
    lines = [ln for ln in text.splitlines()]
    delim = detect_delimiter([ln for ln in lines if ln.strip()])
    return [split_line(ln, delim) if ln.strip() else [] for ln in lines], delim


def note_plate(name: str) -> Any:
    return L(f"Read from {name}.", f"Leído de {name}.")
