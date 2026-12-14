"""labio tools: read instrument files (JCAMP-DX, mzML, delimited exports, plate readers) into tables.

Every tool takes ``file = {"filename", "content_b64"}`` (8 MB decoded at most, checked before
decoding), returns tables the user can send on to the other tools, and never evaluates anything
from the file. Parsing is on the standard library (``openpyxl`` only for ``.xlsx`` plates).
"""

from __future__ import annotations

import base64
import io
import math
import struct
import zipfile
import zlib
from typing import Any

from pycaret_server.science import params as prm
from pycaret_server.science import result as R
from pycaret_server.science.catalog import P, Tool, opts
from pycaret_server.science.errors import ToolError, bad_input, missing_dependency
from pycaret_server.science.result import L
from pycaret_server.science.tools import _labio_jcamp as jc
from pycaret_server.science.tools import _labio_mzml as mz
from pycaret_server.science.tools import _labio_text as tx
from pycaret_server.science.tools._labio_common import decode_text, read_file, thin_rows

_PLOT_POINTS = 6000


def _decimate(xs: list[float], ys: list[float], limit: int = _PLOT_POINTS) -> tuple[list[float], list[float]]:
    n = len(xs)
    if n <= limit:
        return xs, ys
    nb = limit // 2
    idx: list[int] = []
    for b in range(nb):
        a, c = b * n // nb, (b + 1) * n // nb
        if c <= a:
            continue
        seg = ys[a:c]
        lo, hi = a + seg.index(min(seg)), a + seg.index(max(seg))
        idx.extend(sorted({lo, hi}))
    return [xs[i] for i in idx], [ys[i] for i in idx]


def _file_param(en_help: str, es_help: str) -> Any:
    return P("file", "file", "File", "Archivo", en_help, es_help)


def _stats(vals: list[float]) -> tuple[float, float]:
    f = [v for v in vals if v is not None and math.isfinite(v)]
    return (min(f), max(f)) if f else (math.nan, math.nan)


# ----------------------------------------------------------------------------- parse_jcamp

def _parse_jcamp(p: dict[str, Any]) -> dict[str, Any]:
    name, raw = read_file(p)
    text, _ = decode_text(raw)
    d = jc.parse(text)
    xs, ys = d["x"], d["y"]
    get = d["get"]
    skip = {"XYDATA", "XYPOINTS", "PEAKTABLE", "END"}
    meta = [[lb, v[:300]] for lb, v in d["meta"] if lb not in skip]
    xu, yu = get.get("XUNITS", ""), get.get("YUNITS", "")
    rows, note = thin_rows([[a, b] for a, b in zip(xs, ys, strict=True)])
    xlo, xhi = _stats(xs)
    ylo, yhi = _stats(ys)
    blocks: list[dict[str, Any]] = [
        R.scalars(L("Spectrum", "Espectro"), [(L("Title", "Título"), get.get("TITLE", name)), (L("Data type", "Tipo de datos"), get.get("DATATYPE", "")),
                                              (L("Points", "Puntos"), len(xs)), (L("x units", "Unidades de x"), xu), (L("y units", "Unidades de y"), yu)]),
        R.table(L("Data", "Datos"), [f"x ({xu})" if xu else "x", f"y ({yu})" if yu else "y"], rows, note=note),
    ]
    px, py = _decimate(xs, ys)
    blocks.append(R.plot(get.get("TITLE", name)[:80] or "JCAMP-DX", [R.series("y", px, py, kind="bar" if d["kind"] == "peaks" else "line")],
                         x_label=xu or "x", y_label=yu or "y"))
    blocks.append(R.table(L("Metadata", "Metadatos"), [L("Label", "Etiqueta"), L("Value", "Valor")], meta))
    warns = [L(en, es) for en, es in d["warnings"]]
    return R.finish(blocks, {"n_points": len(xs), "x_min": xlo, "x_max": xhi, "y_min": ylo, "y_max": yhi}, warns)


# ----------------------------------------------------------------------------- parse_mzml

def _parse_mzml(p: dict[str, Any]) -> dict[str, Any]:
    _, raw = read_file(p)
    idx = prm.integer(p, "scan_index", 0, lo=0, hi=10_000_000)
    level = prm.integer(p, "ms_level", 0, lo=0, hi=10) or 0
    d = mz.parse(raw, want_index=idx, ms_level=level)
    heads = d["heads"]
    sel = [h for h in heads if h["rt"] is not None and (level == 0 or h["level"] == level)]
    blocks: list[dict[str, Any]] = []
    levels: dict[Any, int] = {}
    for h in heads:
        levels[h["level"]] = levels.get(h["level"], 0) + 1
    rts = [h["rt"] for h in sel]
    blocks.append(R.scalars(L("Run", "Corrida"), [(L("Spectra", "Espectros"), len(heads)),
                                                  (L("MS levels", "Niveles MS"), ", ".join(f"MS{k}: {v}" for k, v in sorted(levels.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)))),
                                                  (L("Retention time range (min)", "Rango de tiempo de retención (min)"), f"{min(rts):.3f} - {max(rts):.3f}" if rts else "")]))
    if sel:
        px, py = _decimate([h["rt"] for h in sel], [h["tic"] or 0.0 for h in sel])
        blocks.append(R.plot(L("Total ion chromatogram", "Cromatograma de iones totales"), [R.series("TIC", px, py)],
                             x_label=L("Retention time (min)", "Tiempo de retención (min)"), y_label=L("Total ion current", "Corriente iónica total")))
    hrows, hnote = thin_rows([[h["index"], h["id"], h["level"], h["rt"], h["tic"], h["bp_mz"], h["bp_int"], h["n"]] for h in heads])
    blocks.append(R.table(L("Spectra", "Espectros"), [L("Index", "Índice"), "ID", L("MS level", "Nivel MS"), L("RT (min)", "RT (min)"), "TIC",
                                                     L("Base peak m/z", "m/z del pico base"), L("Base peak intensity", "Intensidad del pico base"), L("Points", "Puntos")],
                          hrows, note=hnote))
    ch = d["chosen"]
    warns: list[Any] = []
    if ch is not None:
        pairs = list(zip(ch["mz"], ch["int"], strict=False))
        note = None
        if len(pairs) > 5000:
            top = sorted(sorted(pairs, key=lambda t: -t[1])[:5000])
            note = L(f"The {len(top)} most intense of {len(pairs)} points, in m/z order.", f"Los {len(top)} puntos más intensos de {len(pairs)}, en orden de m/z.")
            pairs = top
        blocks.append(R.table(L(f"Spectrum {idx}", f"Espectro {idx}"), ["m/z", L("Intensity", "Intensidad")], [list(t) for t in pairs], note=note))
        px, py = _decimate(ch["mz"], ch["int"])
        blocks.append(R.plot(L(f"Mass spectrum, scan {idx}", f"Espectro de masas, barrido {idx}"), [R.series(L("Intensity", "Intensidad"), px, py, kind="bar" if ch["head"]["centroid"] else "line")],
                             x_label="m/z", y_label=L("Intensity", "Intensidad")))
    else:
        warns.append(L(f"There is no spectrum with index {idx} (or it has no m/z and intensity arrays).", f"No hay un espectro con índice {idx} (o no tiene arreglos de m/z e intensidad)."))
    m = {"n_spectra": len(heads), "n_ms1": levels.get(1, 0), "n_ms2": levels.get(2, 0)}
    if rts:
        m["rt_min"], m["rt_max"] = min(rts), max(rts)
    return R.finish(blocks, m, warns)


# ----------------------------------------------------------------------------- parse_delimited / parse_xy

def _delimited_blocks(res: dict[str, Any], name: str, enc: str) -> list[dict[str, Any]]:
    names, units, cols = res["names"], res["units"], res["columns"]
    heads = [f"{n} ({u})" if units and units[i].strip() else n for i, (n, u) in enumerate(zip(names, units or [""] * len(names), strict=True))]
    nrows = res["nrows"]
    rows, note = thin_rows([[c[i] for c in cols] for i in range(nrows)])
    summary = []
    for i, n in enumerate(names):
        vals = [v for v in cols[i] if v is not None]
        summary.append([n, units[i] if units else "", len(vals), min(vals) if vals else None, max(vals) if vals else None, sum(vals) / len(vals) if vals else None])
    blocks: list[dict[str, Any]] = [
        R.scalars(L("File", "Archivo"), [(L("Name", "Nombre"), name), (L("Rows", "Filas"), nrows), (L("Columns", "Columnas"), len(names)),
                                         (L("Delimiter", "Delimitador"), {"\t": "tab", " ": "space"}.get(res["delimiter"], res["delimiter"])),
                                         (L("Decimal mark", "Marca decimal"), res["decimal"]), (L("Encoding", "Codificación"), enc)]),
        R.table(L("Columns", "Columnas"), [L("Name", "Nombre"), L("Unit", "Unidad"), L("Values", "Valores"), "Min", "Max", L("Mean", "Media")], summary),
        R.table(L("Data", "Datos"), heads, rows, note=note),
    ]
    if res["meta"]:
        blocks.append(R.table(L("Metadata", "Metadatos"), [L("Key", "Clave"), L("Value", "Valor")], [list(m) for m in res["meta"][:500]]))
    numeric = [i for i in range(1, len(names)) if any(v is not None for v in cols[i])]
    if numeric and any(v is not None for v in cols[0]):
        xs = [v if v is not None else math.nan for v in cols[0]]
        series = []
        for i in numeric[:4]:
            pairs = [(a, b) for a, b in zip(xs, cols[i], strict=True) if b is not None and math.isfinite(a)]
            if pairs:
                px, py = _decimate([a for a, _ in pairs], [b for _, b in pairs])
                series.append(R.series(heads[i], px, py))
        if series:
            blocks.append(R.plot(name[:80], series, x_label=heads[0], y_label=""))
    return blocks


def _parse_delimited(p: dict[str, Any]) -> dict[str, Any]:
    name, raw = read_file(p)
    text, enc = decode_text(raw)
    res = tx.parse_delimited(text, decimal=prm.choice(p, "decimal", ["auto", ".", ","], "auto"),
                             delimiter=prm.choice(p, "delimiter", ["auto", "tab", "semicolon", "comma", "space", "pipe"], "auto"))
    warns = [L(f"{res['skipped']} lines that do not look like data rows were skipped.", f"Se omitieron {res['skipped']} líneas que no parecen filas de datos.")] if res["skipped"] else []
    return R.finish(_delimited_blocks(res, name, enc), {"n_rows": res["nrows"], "n_columns": len(res["names"]), "n_metadata": len(res["meta"])}, warns)


def _parse_xy(p: dict[str, Any]) -> dict[str, Any]:
    name, raw = read_file(p)
    text, enc = decode_text(raw)
    res = tx.parse_delimited(text, decimal=prm.choice(p, "decimal", ["auto", ".", ","], "auto"))
    if len(res["names"]) < 2:
        raise bad_input("The file needs at least two columns (x and y).", "El archivo necesita al menos dos columnas (x e y).")
    res["names"] = res["names"][:2] if res["names"][0].startswith("col") else res["names"][:2]
    res["columns"] = res["columns"][:2]
    if res["units"]:
        res["units"] = res["units"][:2]
    pairs = [(a, b) for a, b in zip(*res["columns"], strict=True) if a is not None and b is not None]
    if len(pairs) < 3:
        raise bad_input("Fewer than 3 numeric (x, y) rows were found.", "Se encontraron menos de 3 filas numéricas (x, y).")
    xs, ys = [a for a, _ in pairs], [b for _, b in pairs]
    res["columns"] = [xs, ys]
    res["nrows"] = len(xs)
    if len(res["names"]) == 2 and all(n.startswith("col") for n in res["names"]):
        res["names"] = ["x", "y"]
    asc = all(xs[i] <= xs[i + 1] for i in range(len(xs) - 1))
    step = (xs[-1] - xs[0]) / (len(xs) - 1) if len(xs) > 1 else 0.0
    blocks = _delimited_blocks(res, name, enc)
    hints: list[Any] = []
    if asc and 0 <= xs[0] and xs[-1] <= 180 and step <= 0.5 and xs[-1] - xs[0] >= 5:
        hints.append(L(f"This looks like an XRD pattern: 2-theta from {xs[0]:g} to {xs[-1]:g}, step about {step:.4g}.",
                       f"Parece un difractograma de rayos X: 2-theta de {xs[0]:g} a {xs[-1]:g}, paso cercano a {step:.4g}."))
    if not asc:
        hints.append(L("x is not ascending (typical of IR spectra in wavenumber); other tools sort it by x.", "x no es ascendente (típico de espectros IR en número de onda); las otras herramientas lo ordenan por x."))
    xlo, xhi = min(xs), max(xs)
    return R.finish(blocks, {"n_points": len(xs), "x_min": xlo, "x_max": xhi, "step": step, "y_min": min(ys), "y_max": max(ys)}, hints)


# ----------------------------------------------------------------------------- parse_plate

def _xlsx_rows(raw: bytes, sheet: int) -> list[list[Any]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise bad_input("The .xlsx file is not a valid workbook.", "El archivo .xlsx no es un libro válido.") from None
    infos = zf.infolist()
    if len(infos) > 300 or sum(i.file_size for i in infos) > 80 * 1024 * 1024:
        raise ToolError("science_too_large", "The workbook is too large when unpacked.", "El libro es demasiado grande al descomprimirlo.")
    try:
        import openpyxl
    except ImportError:
        raise missing_dependency("openpyxl") from None
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    try:
        names = wb.sheetnames
        if sheet > len(names):
            raise bad_input(f"The workbook has only {len(names)} sheet(s).", f"El libro tiene solo {len(names)} hoja(s).")
        ws = wb[names[sheet - 1]]
        return [list(r) for r in ws.iter_rows(values_only=True, max_row=3000, max_col=80)]
    finally:
        wb.close()


def _parse_plate(p: dict[str, Any]) -> dict[str, Any]:
    name, raw = read_file(p)
    which = prm.integer(p, "plate", 1, lo=1, hi=50) or 1
    dec = prm.choice(p, "decimal", ["auto", ".", ","], "auto")
    plates: list[dict[str, Any]] = []
    if name.lower().endswith(".xlsx"):
        grid = _xlsx_rows(raw, prm.integer(p, "sheet", 1, lo=1, hi=100) or 1)
        plates = tx.find_plates(grid)
        dec = "." if dec == "auto" else dec
    else:
        text, _ = decode_text(raw)
        lines = text.splitlines()
        for delim in (None, "\t", ";", ",", " "):
            d = delim or tx.detect_delimiter([ln for ln in lines if ln.strip()])
            plates = tx.find_plates([tx.split_line(ln, d) if ln.strip() else [] for ln in lines])
            if plates:
                if dec == "auto":
                    cells = [c for pl in plates for r in pl["data"] for c in r]
                    commas = sum(1 for c in cells if isinstance(c, str) and tx.re.match(r"^[+-]?\d+,\d+$", c.strip()))
                    dec = "," if d != "," and commas else "."
                break
    if not plates:
        raise bad_input("No plate grid was found (rows led by the letters A, B, C...).", "No se encontró ninguna cuadrícula de placa (filas encabezadas por las letras A, B, C...).")
    if which > len(plates):
        raise bad_input(f"The file has only {len(plates)} plate(s).", f"El archivo tiene solo {len(plates)} placa(s).")
    pl = plates[which - 1]
    z = tx.plate_values(pl, dec)
    nr, nc = len(z), pl["width"]
    long_rows = [[f"{pl['letters'][i]}{j + 1}", pl["letters"][i], j + 1, z[i][j]] for i in range(nr) for j in range(nc)]
    vals = [v for row in z for v in row if v is not None]
    mean = sum(vals) / len(vals) if vals else math.nan
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)) if len(vals) > 1 else math.nan
    blocks: list[dict[str, Any]] = [
        R.scalars(L("Plate", "Placa"), [(L("Format", "Formato"), tx.plate_label(nr, nc)), (L("Wells with a value", "Pocillos con valor"), len(vals)),
                                        (L("Mean", "Media"), mean), (L("Standard deviation", "Desviación estándar"), sd),
                                        (L("CV %", "CV %"), 100 * sd / mean if mean and math.isfinite(sd) else None)]),
        R.heatmap(L("Plate map", "Mapa de la placa"), z, list(range(1, nc + 1)), pl["letters"], x_label=L("Column", "Columna"), y_label=L("Row", "Fila")),
        R.table(L("Wells", "Pocillos"), [L("Well", "Pocillo"), L("Row", "Fila"), L("Column", "Columna"), L("Value", "Valor")], long_rows),
    ]
    m: dict[str, Any] = {"n_wells": nr * nc, "n_values": len(vals), "plates_in_file": len(plates)}
    if vals:
        m.update({"mean": mean, "min": min(vals), "max": max(vals)})
        if math.isfinite(sd):
            m["sd"] = sd
    return R.finish(blocks, m, [L(f"The file holds {len(plates)} plates; plate {which} was read.", f"El archivo tiene {len(plates)} placas; se leyó la placa {which}.")] if len(plates) > 1 else [])


# ----------------------------------------------------------------------------- examples (tiny valid files)

def _b64(text: str | bytes) -> str:
    return base64.b64encode(text.encode() if isinstance(text, str) else text).decode()


_JCAMP = """##TITLE=Example IR spectrum
##JCAMP-DX=5.01
##DATA TYPE=INFRARED SPECTRUM
##ORIGIN=example
##XUNITS=1/CM
##YUNITS=ABSORBANCE
##XFACTOR=1
##YFACTOR=1
##FIRSTX=1000
##LASTX=1009
##NPOINTS=10
##FIRSTY=0.01
##XYDATA=(X++(Y..Y))
1000 0.01 0.02 0.05 0.20 0.80
1005 0.95 0.40 0.10 0.03 0.01
##END=
"""


def _mzml() -> bytes:
    def arr(vals: list[float], acc: str, name: str, comp: bool) -> str:
        data = struct.pack(f"<{len(vals)}d", *vals)
        if comp:
            data = zlib.compress(data)
        c = '<cvParam cvRef="MS" accession="MS:1000574" name="zlib compression"/>' if comp else '<cvParam cvRef="MS" accession="MS:1000576" name="no compression"/>'
        return (f'<binaryDataArray encodedLength="{len(base64.b64encode(data))}"><cvParam cvRef="MS" accession="MS:1000523" name="64-bit float"/>{c}'
                f'<cvParam cvRef="MS" accession="{acc}" name="{name}"/><binary>{base64.b64encode(data).decode()}</binary></binaryDataArray>')

    spectra = []
    for i, rt in enumerate((0.1, 0.2, 0.3)):
        mzs = [100.0 + i, 150.5, 200.25]
        ints = [10.0 * (i + 1), 500.0 * (2 - abs(i - 1)), 40.0]
        spectra.append(f'<spectrum index="{i}" id="scan={i + 1}" defaultArrayLength="3"><cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="1"/>'
                       f'<cvParam cvRef="MS" accession="MS:1000127" name="centroid spectrum"/>'
                       f'<scanList count="1"><scan><cvParam cvRef="MS" accession="MS:1000016" name="scan start time" value="{rt}" unitName="minute"/></scan></scanList>'
                       f'<binaryDataArrayList count="2">{arr(mzs, "MS:1000514", "m/z array", True)}{arr(ints, "MS:1000515", "intensity array", i != 1)}</binaryDataArrayList></spectrum>')
    xml = ('<?xml version="1.0" encoding="utf-8"?><mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0"><run id="example">'
           f'<spectrumList count="3">{"".join(spectra)}</spectrumList></run></mzML>')
    return xml.encode()


_CSV = """# Instrument: UV-Vis X1
# Sample: calibration 1
Wavelength;Absorbance
nm;AU
400,0;0,010
410,0;0,020
420,0;0,045
430,0;0,120
440,0;0,310
450,0;0,520
460,0;0,410
470,0;0,200
"""

_XY = """# XRD example
# step 0.5
10.0 120
10.5 135
11.0 160
11.5 410
12.0 980
12.5 420
13.0 170
13.5 130
14.0 118
"""


def _plate_text() -> str:
    rows = ["\t".join([""] + [str(j) for j in range(1, 13)])]
    for i, letter in enumerate("ABCDEFGH"):
        rows.append("\t".join([letter] + [f"{0.05 + 0.04 * i + 0.01 * j:.3f}" for j in range(12)]))
    return "\n".join(rows) + "\n"


def _ex(name: str, content: str | bytes, **extra: Any) -> dict[str, Any]:
    return {"file": {"filename": name, "content_b64": _b64(content)}, **extra}


_FILE_EN = "Choose the instrument file. It is read in memory and never stored or executed (8 MB at most)."
_FILE_ES = "Elige el archivo del instrumento. Se lee en memoria y nunca se guarda ni se ejecuta (8 MB como máximo)."
_DEC = P("decimal", "choice", "Decimal mark", "Marca decimal", "Auto looks at the numbers; choose a comma when a semicolon or tab file writes 1,5 for 1.5.",
         "Automático mira los números; elige coma cuando un archivo con punto y coma o tabulador escribe 1,5 en lugar de 1.5.", required=False, default="auto",
         choices=opts(("auto", "Automatic", "Automática"), (".", "Point", "Punto"), (",", "Comma", "Coma")))

TOOLS: list[Tool] = [
    Tool("labio.parse_jcamp", "labio", L("Read a JCAMP-DX spectrum", "Leer un espectro JCAMP-DX"),
         L("Read a JCAMP-DX file (IR, NMR, UV, MS peak tables) into x and y columns, metadata and a plot. Handles AFFN, SQZ, DIF and DUP compression.",
           "Lee un archivo JCAMP-DX (IR, RMN, UV, tablas de picos de MS) como columnas x e y, metadatos y gráfica. Admite compresión AFFN, SQZ, DIF y DUP."),
         (_file_param(_FILE_EN, _FILE_ES),), _parse_jcamp, example=_ex("example.jdx", _JCAMP)),
    Tool("labio.parse_mzml", "labio", L("Read an mzML mass spectrometry run", "Leer una corrida de espectrometría de masas mzML"),
         L("Read an mzML file: total ion chromatogram, the list of spectra and the m/z spectrum of the scan you choose.",
           "Lee un archivo mzML: cromatograma de iones totales, la lista de espectros y el espectro m/z del barrido que elijas."),
         (_file_param(_FILE_EN, _FILE_ES),
          P("scan_index", "integer", "Scan index", "Índice del barrido", "Index of the spectrum whose m/z and intensity values you want (the Index column of the spectra table).",
            "Índice del espectro cuyos valores de m/z e intensidad quieres (la columna Índice de la tabla de espectros).", required=False, default=0, min=0),
          P("ms_level", "integer", "MS level for the chromatogram", "Nivel MS del cromatograma", "Use only spectra of this MS level in the total ion chromatogram (0 for all).",
            "Usa solo los espectros de este nivel MS en el cromatograma de iones totales (0 para todos).", required=False, default=0, min=0, max=10)),
         _parse_mzml, example=_ex("example.mzML", _mzml(), scan_index=1)),
    Tool("labio.parse_delimited", "labio", L("Read a delimited instrument export", "Leer una exportación delimitada de instrumento"),
         L("Read CSV, TSV, semicolon or space exports with metadata header lines, a units row and decimal commas into columns, metadata and a plot.",
           "Lee exportaciones CSV, TSV, con punto y coma o espacios, con líneas de metadatos, fila de unidades y comas decimales, como columnas, metadatos y gráfica."),
         (_file_param(_FILE_EN, _FILE_ES),
          P("delimiter", "choice", "Delimiter", "Delimitador", "Auto detects tab, semicolon, pipe, comma or spaces from the lines of data.", "Automático detecta tabulador, punto y coma, barra vertical, coma o espacios a partir de las líneas de datos.",
            required=False, default="auto", choices=opts(("auto", "Automatic", "Automático"), ("tab", "Tab", "Tabulador"), ("semicolon", "Semicolon", "Punto y coma"), ("comma", "Comma", "Coma"), ("space", "Spaces", "Espacios"), ("pipe", "Pipe", "Barra vertical"))),
          _DEC),
         _parse_delimited, example=_ex("uvvis.csv", _CSV)),
    Tool("labio.parse_plate", "labio", L("Read a plate-reader grid", "Leer una cuadrícula de lector de placas"),
         L("Read a 96 or 384-well grid (text or .xlsx) into a long table of wells and a plate heat map.",
           "Lee una cuadrícula de 96 o 384 pocillos (texto o .xlsx) como tabla larga de pocillos y mapa de calor de la placa."),
         (_file_param(_FILE_EN + " Text grids and .xlsx workbooks work.", _FILE_ES + " Sirven cuadrículas de texto y libros .xlsx."),
          P("plate", "integer", "Plate number", "Número de placa", "Which grid to read when the file holds several (in the order they appear).", "Qué cuadrícula leer cuando el archivo tiene varias (en el orden en que aparecen).", required=False, default=1, min=1, max=50),
          P("sheet", "integer", "Sheet (.xlsx)", "Hoja (.xlsx)", "Sheet number to read in a workbook.", "Número de hoja a leer en un libro.", required=False, default=1, min=1, max=100), _DEC),
         _parse_plate, example=_ex("plate.txt", _plate_text())),
    Tool("labio.parse_xy", "labio", L("Read an x-y text file", "Leer un archivo de texto x-y"),
         L("Read a two-column ASCII file (spectra, XRD two-theta scans) with comment lines into x and y columns and a plot.",
           "Lee un archivo ASCII de dos columnas (espectros, barridos de 2-theta de DRX) con líneas de comentario como columnas x e y y gráfica."),
         (_file_param(_FILE_EN, _FILE_ES), _DEC), _parse_xy, example=_ex("pattern.xy", _XY)),
]
