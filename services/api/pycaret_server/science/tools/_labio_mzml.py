"""mzML reader on the standard library, with the XML entity attack surface closed first.

The file is refused when it declares a DOCTYPE or any ENTITY (no external or recursive entities can
exist without one) and every binary array is decoded under hard size caps (zlib bombs included).
"""

from __future__ import annotations

import array
import base64
import binascii
import sys
import xml.etree.ElementTree as ET  # noqa: S405 - guarded: DOCTYPE / ENTITY are refused before parsing
import zlib
from io import BytesIO
from typing import Any

from pycaret_server.science.errors import ToolError, bad_input, unsupported

MAX_SPECTRA = 20_000
MAX_ARRAY_POINTS = 1_000_000
MAX_TOTAL_POINTS = 12_000_000

_ACC = {
    "MS:1000514": "mz", "MS:1000515": "int", "MS:1000595": "time", "MS:1000516": "charge",
    "MS:1000521": "f32", "MS:1000523": "f64", "MS:1000519": "i32", "MS:1000522": "i64",
    "MS:1000574": "zlib", "MS:1000576": "none",
}
_NUMPRESS = ("MS:1002312", "MS:1002313", "MS:1002314", "MS:1002746", "MS:1002747", "MS:1002748")


def refuse_dangerous_xml(raw: bytes) -> None:
    low = raw.lower()
    if b"<!doctype" in low or b"<!entity" in low:
        raise bad_input("The file declares a DOCTYPE or ENTITY, which is refused for safety.",
                        "El archivo declara un DOCTYPE o una ENTITY, lo cual se rechaza por seguridad.")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _decode_array(binary: str, dtype: str, comp: str) -> list[float]:
    try:
        data = base64.b64decode("".join(binary.split()), validate=True)
    except (binascii.Error, ValueError):
        raise bad_input("A binary data array is not valid base64.", "Un arreglo binario de datos no es base64 válido.") from None
    size = {"f32": 4, "f64": 8, "i32": 4, "i64": 8}[dtype]
    cap = MAX_ARRAY_POINTS * size
    if comp == "zlib":
        d = zlib.decompressobj()
        try:
            data = d.decompress(data, cap + 1)
        except zlib.error:
            raise bad_input("A compressed data array is corrupt.", "Un arreglo de datos comprimido está dañado.") from None
        if d.unconsumed_tail:
            raise ToolError("science_too_large", "A data array is too large once decompressed.", "Un arreglo de datos es demasiado grande al descomprimirlo.")
    if len(data) > cap:
        raise ToolError("science_too_large", "A data array has too many points.", "Un arreglo de datos tiene demasiados puntos.")
    if len(data) % size:
        raise bad_input("A binary data array has a wrong length.", "Un arreglo binario de datos tiene una longitud incorrecta.")
    a = array.array({"f32": "f", "f64": "d", "i32": "i", "i64": "q"}[dtype])
    a.frombytes(data)
    if sys.byteorder == "big":
        a.byteswap()
    return [float(v) for v in a]


def parse(raw: bytes, *, want_index: int | None, ms_level: int = 0, max_spectra: int = MAX_SPECTRA) -> dict[str, Any]:
    """Headers (index, id, level, rt in minutes, TIC, base peak) of every spectrum and the arrays of one."""
    refuse_dangerous_xml(raw)
    heads: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None
    total_points = 0
    try:
        for _, el in ET.iterparse(BytesIO(raw), events=("end",)):
            if _local(el.tag) != "spectrum":
                continue
            if len(heads) >= max_spectra:
                raise ToolError("science_too_large", f"The file has more than {max_spectra} spectra.", f"El archivo tiene más de {max_spectra} espectros.", max=max_spectra)
            idx = int(el.get("index", len(heads)))
            h: dict[str, Any] = {"index": idx, "id": el.get("id", ""), "level": None, "rt": None, "tic": None, "bp_mz": None, "bp_int": None,
                                 "n": int(el.get("defaultArrayLength", 0) or 0), "centroid": None}
            arrays: dict[str, list[float]] = {}
            for node in el.iter():
                tag = _local(node.tag)
                if tag == "cvParam":
                    acc, val = node.get("accession", ""), node.get("value", "")
                    if acc == "MS:1000511" and val:
                        h["level"] = int(float(val))
                    elif acc == "MS:1000016" and val:
                        t = float(val)
                        unit = (node.get("unitName") or "").lower()
                        h["rt"] = t / 60.0 if unit.startswith("sec") else t / 60.0 / 60.0 if unit.startswith("hour") else t
                    elif acc == "MS:1000285" and val:
                        h["tic"] = float(val)
                    elif acc == "MS:1000504" and val:
                        h["bp_mz"] = float(val)
                    elif acc == "MS:1000505" and val:
                        h["bp_int"] = float(val)
                    elif acc == "MS:1000127":
                        h["centroid"] = True
                    elif acc == "MS:1000128":
                        h["centroid"] = False
            wants = want_index is not None and idx == want_index
            need = wants or h["tic"] is None or h["bp_int"] is None
            if need:
                for bda in el.iter():
                    if _local(bda.tag) != "binaryDataArray":
                        continue
                    kinds = {_ACC.get(c.get("accession", "")) for c in bda if _local(c.tag) == "cvParam"}
                    accs = {c.get("accession", "") for c in bda if _local(c.tag) == "cvParam"}
                    if accs & set(_NUMPRESS):
                        raise unsupported("Numpress-compressed arrays are not supported; export with zlib or no compression.",
                                          "Los arreglos comprimidos con Numpress no están soportados; exporta con zlib o sin compresión.")
                    dtype = next((k for k in ("f64", "f32", "i64", "i32") if k in kinds), None)
                    role = "mz" if "mz" in kinds else "int" if "int" in kinds else None
                    bin_el = next((c for c in bda if _local(c.tag) == "binary"), None)
                    if dtype is None or role is None or bin_el is None or not (bin_el.text or "").strip():
                        continue
                    arrays[role] = _decode_array(bin_el.text or "", dtype, "zlib" if "zlib" in kinds else "none")
                    total_points += len(arrays[role])
                    if total_points > MAX_TOTAL_POINTS:
                        raise ToolError("science_too_large", "The file holds too many data points.", "El archivo tiene demasiados puntos de datos.")
            mz, it = arrays.get("mz"), arrays.get("int")
            if it:
                if h["tic"] is None:
                    h["tic"] = float(sum(it))
                if h["bp_int"] is None:
                    k = max(range(len(it)), key=it.__getitem__)
                    h["bp_int"] = it[k]
                    if mz and h["bp_mz"] is None and k < len(mz):
                        h["bp_mz"] = mz[k]
                h["n"] = len(it)
            if wants and mz is not None and it is not None:
                chosen = {"head": h, "mz": mz, "int": it}
            heads.append(h)
            el.clear()
    except ET.ParseError:
        raise bad_input("The file is not valid mzML (XML error).", "El archivo no es mzML válido (error de XML).") from None
    if not heads:
        raise bad_input("No spectra were found: is this an mzML file?", "No se encontraron espectros: ¿es un archivo mzML?")
    return {"heads": heads, "chosen": chosen}
