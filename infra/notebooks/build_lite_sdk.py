"""Build the ``mlflow_es_lite`` wheel with the standard library only (deterministic).

    python build_lite_sdk.py OUTPUT_DIR [SOURCE_DIR]

The same sources always give the same bytes (sorted entries, fixed timestamps and
permissions), so the notebooks image layer caches and the wheel can be diffed.
"""

from __future__ import annotations

import base64
import hashlib
import re
import sys
import zipfile
from pathlib import Path

NAME = "mlflow_es_lite"
SUMMARY = "mymlflow SDK for JupyterLite (Pyodide), no dependencies"
_EPOCH = (2020, 1, 1, 0, 0, 0)


def read_version(src: Path) -> str:
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', (src / "__init__.py").read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit("__version__ not found in __init__.py")
    return m.group(1)


def _entry(name: str, data: bytes) -> tuple[zipfile.ZipInfo, bytes]:
    zi = zipfile.ZipInfo(name, _EPOCH)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    zi.create_system = 3
    return zi, data


def build(out_dir: Path, src: Path) -> Path:
    version = read_version(src)
    dist = f"{NAME}-{version}.dist-info"
    files: dict[str, bytes] = {}
    for p in sorted(src.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        # Normalise line endings so a Windows checkout builds the same wheel.
        files[f"{NAME}/{p.relative_to(src).as_posix()}"] = p.read_bytes().replace(b"\r\n", b"\n")
    files[f"{dist}/METADATA"] = (
        f"Metadata-Version: 2.1\nName: {NAME.replace('_', '-')}\nVersion: {version}\nSummary: {SUMMARY}\n"
        "License: MIT\nRequires-Python: >=3.11\n"
    ).encode()
    files[f"{dist}/WHEEL"] = b"Wheel-Version: 1.0\nGenerator: build_lite_sdk\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    files[f"{dist}/top_level.txt"] = f"{NAME}\n".encode()
    record = []
    for n, d in sorted(files.items()):
        h = base64.urlsafe_b64encode(hashlib.sha256(d).digest()).rstrip(b"=").decode()
        record.append(f"{n},sha256={h},{len(d)}")
    record.append(f"{dist}/RECORD,,")
    files[f"{dist}/RECORD"] = ("\n".join(record) + "\n").encode()

    out_dir.mkdir(parents=True, exist_ok=True)
    wheel = out_dir / f"{NAME}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as zf:
        for n in sorted(files):
            zi, d = _entry(n, files[n])
            zf.writestr(zi, d)
    return wheel


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: build_lite_sdk.py OUTPUT_DIR [SOURCE_DIR]", file=sys.stderr)
        return 2
    here = Path(__file__).resolve().parent
    src = Path(argv[1]) if len(argv) > 1 else here.parents[1] / "packages" / "sdk-python" / NAME
    if not (src / "__init__.py").is_file():
        print(f"no package at {src}", file=sys.stderr)
        return 1
    print(build(Path(argv[0]), src))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
