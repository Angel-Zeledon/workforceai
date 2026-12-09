"""Hostile-ZIP-safe ingest of a labelled image set.

Nothing here calls ``ZipFile.extract``. Entries are read through counting
readers and only ever written under a name we mint (``<sha256>.jpg``); the
name inside the archive is data (a label and a display name), never a path.
Anything that smells like an attack (traversal, absolute path, symlink,
encryption, a lying size, a compression ratio no photo has) refuses the whole
archive; plain problems with single files are warnings.
"""

from __future__ import annotations

import csv
import io
import stat
import struct
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from pycaret_server.images.errors import ImageError
from pycaret_server.images.sniff import ALLOWED_EXTENSIONS, BadImage, normalize_image

MIN_PER_CLASS_WARN = 10
IMBALANCE_RATIO = 5.0
MAX_NAME_LEN = 255
MAX_LABEL_LEN = 64
MAX_CSV_BYTES = 5 * 1024 * 1024
_JUNK_NAMES = frozenset({"thumbs.db", "desktop.ini", ".ds_store"})
_EXAMPLES = 5


@dataclass(frozen=True)
class IngestLimits:
    max_images: int
    max_image_bytes: int
    max_pixels: int
    max_uncompressed: int
    max_entries: int
    max_ratio: int
    max_classes: int
    #: Sum of width x height of every decoded image (a budget on decode work).
    max_total_pixels: int = 2_000_000_000
    #: Bytes of re-encoded photos written to the staging disk.
    max_output_bytes: int = 1 << 30
    #: Wall clock of the whole ingest; checked between images.
    max_seconds: float = 600.0


@dataclass
class IngestedImage:
    sha256: str
    label: str
    name: str  # path inside the archive, display only
    width: int
    height: int
    bytes: int
    orig_format: str


@dataclass
class IngestResult:
    images: list[IngestedImage] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    classes: dict[str, int] = field(default_factory=dict)
    ignored: int = 0


def _unsafe(name: str) -> bool:
    n = name.replace("\\", "/")
    if not n or len(n) > 1024 or "\x00" in n or any(ord(c) < 32 for c in n):
        return True
    if n.startswith("/") or (len(n) > 1 and n[1] == ":"):
        return True
    return any(part == ".." for part in n.split("/"))


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return bool(mode) and stat.S_ISLNK(mode)


def _is_junk(parts: tuple[str, ...]) -> bool:
    return (
        parts[0] == "__MACOSX"
        or any(p.startswith(".") for p in parts)
        or parts[-1].lower() in _JUNK_NAMES
    )


def _clean_label(raw: str) -> str | None:
    label = unicodedata.normalize("NFC", raw).strip()
    label = "".join(c for c in label if c.isprintable())[:MAX_LABEL_LEN].strip()
    return label or None


class _Warn:
    def __init__(self) -> None:
        self._by: dict[str, dict[str, Any]] = {}

    def add(self, code: str, example: str | None = None, **extra: Any) -> None:
        w = self._by.setdefault(code, {"code": code, "count": 0, "examples": []})
        w["count"] += 1
        if example is not None and len(w["examples"]) < _EXAMPLES:
            w["examples"].append(example[:120])
        w.update(extra)

    def out(self) -> list[dict[str, Any]]:
        return list(self._by.values())


def parse_labels_csv(blob: bytes) -> dict[str, str]:
    """``file -> label`` from a two-column CSV (header names are recognised)."""
    if len(blob) > MAX_CSV_BYTES:
        raise ImageError("images_csv_invalid", "the labels CSV is larger than 5 MB", status=413)
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImageError("images_csv_invalid", "the labels CSV is not UTF-8 text") from exc
    try:
        rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    except csv.Error as exc:
        raise ImageError(
            "images_csv_invalid", "the labels CSV could not be read as a table"
        ) from exc
    if len(rows) < 2 or len(rows[0]) < 2:
        raise ImageError(
            "images_csv_invalid", "the labels CSV needs a header, a file column and a label column"
        )
    head = [c.strip().lower() for c in rows[0]]
    file_i = next(
        (i for i, h in enumerate(head) if h in ("file", "filename", "image", "path")), None
    )
    label_i = next(
        (i for i, h in enumerate(head) if h in ("label", "class", "target", "category")), None
    )
    if file_i is None or label_i is None:
        file_i, label_i = 0, 1
    out: dict[str, str] = {}
    for r in rows[1:]:
        if len(r) <= max(file_i, label_i):
            continue
        key = r[file_i].strip().replace("\\", "/")
        while key.startswith("./"):
            key = key[2:]
        label = _clean_label(r[label_i])
        if key and label:
            out[key] = label
    return out


def _layout(entries: list[tuple[zipfile.ZipInfo, tuple[str, ...]]]) -> int:
    """How many leading path parts are a wrapper folder (0 or 1)."""
    first = entries[0][1][0]
    return 1 if all(len(p) >= 3 and p[0] == first for _, p in entries) else 0


def _read_capped(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes | None:
    """Read an entry, never more than ``cap`` bytes whatever its header says."""
    try:
        with zf.open(info) as fh:
            data = fh.read(cap + 1)
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
        return b""  # becomes "unreadable" in the sniffer
    return None if len(data) > cap else data


#: Bytes one central-directory record may use on average (46 fixed + name + extras).
RECORD_BUDGET = 600
# Signatures spelled as escapes on purpose: a formatter or a copy-paste that
# drops raw control bytes must not be able to change them.
_EOCD = b"PK\x05\x06"  # end of central directory
_CD_SIG = b"PK\x01\x02"  # central directory record
_ZIP64_LOCATOR = b"PK\x06\x07"
_ZIP64_EOCD = b"PK\x06\x06"
_ZIP64_EXTRA_ID = 0x0001


def guard_central_directory(path: Path, max_entries: int) -> None:
    """Refuse an archive whose central directory is bigger than a real one can be.

    ``zipfile`` builds one ``ZipInfo`` per record until ``size_cd`` bytes are
    consumed and ignores the entry count in the end record, so that count is
    never trusted: this reads the end record, caps ``size_cd``, then walks the
    records itself and stops at ``max_entries``. It runs before ``ZipFile()``,
    so nothing big is allocated for a hostile directory.

    ZIP64 is refused in every form (a photo set never needs more than 65,535
    entries): ``zipfile`` replaces the sizes of the classic end record by those
    of a ZIP64 end record whenever a ZIP64 locator sits right before it, so the
    classic fields cannot be trusted next to one. A locator or a ZIP64 end
    record near the end, the 0xFFFF / 0xFFFFFFFF markers, and any record
    carrying a ZIP64 extra field are all refused.
    """
    too_many = ImageError(
        "images_zip_too_many_entries",
        f"the ZIP lists more than the {max_entries:,} entries allowed",
        status=413,
        entries=max_entries + 1,
        cap=max_entries,
    )
    invalid = ImageError("images_zip_invalid", "the file is not a valid ZIP archive")
    zip64 = ImageError(
        "images_zip_invalid", "ZIP64 archives are not accepted; save the photos as a plain ZIP"
    )
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            fh.seek(max(0, size - 65_557 - 98))
            tail = fh.read()
            at = tail.rfind(_EOCD)
            if at < 0 or len(tail) < at + 22:
                raise invalid
            before = tail[max(0, at - 98) : at]
            if _ZIP64_LOCATOR in before or _ZIP64_EOCD in before:
                raise zip64
            count = int.from_bytes(tail[at + 10 : at + 12], "little")
            cd_size = int.from_bytes(tail[at + 12 : at + 16], "little")
            cd_off = int.from_bytes(tail[at + 16 : at + 20], "little")
            if count == 0xFFFF or cd_size == 0xFFFFFFFF or cd_off == 0xFFFFFFFF:
                raise zip64
            if cd_size > max_entries * RECORD_BUDGET:
                raise too_many
            eocd_pos = size - len(tail) + at
            start = eocd_pos - cd_size
            if start < 0:
                raise invalid
            fh.seek(start)
            cd = fh.read(cd_size)
    except OSError as exc:
        raise invalid from exc
    pos = n = 0
    while pos < len(cd):
        if cd[pos : pos + 4] != _CD_SIG or pos + 46 > len(cd):
            raise invalid
        nlen, elen, clen = struct.unpack_from("<HHH", cd, pos + 28)
        extra = cd[pos + 46 + nlen : pos + 46 + nlen + elen]
        e = 0
        while e + 4 <= len(extra):
            ident, esize = struct.unpack_from("<HH", extra, e)
            if ident == _ZIP64_EXTRA_ID:
                raise zip64
            e += 4 + esize
        pos += 46 + nlen + elen + clen
        n += 1
        if n > max_entries:
            raise too_many


def ingest_zip(
    zip_path: Path,
    staging_dir: Path,
    limits: IngestLimits,
    labels_csv: bytes | None = None,
) -> IngestResult:
    """Validate and sanitise the archive; write ``<sha256>.jpg`` files to ``staging_dir``."""
    labels_by_file = parse_labels_csv(labels_csv) if labels_csv is not None else None
    guard_central_directory(zip_path, limits.max_entries)
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as exc:
        raise ImageError("images_zip_invalid", "the file is not a valid ZIP archive") from exc
    res = IngestResult()
    warn = _Warn()
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_entries:
            raise ImageError(
                "images_zip_too_many_entries",
                f"the ZIP lists {len(infos):,} entries, more than the "
                f"{limits.max_entries:,} allowed",
                status=413,
                entries=len(infos),
                cap=limits.max_entries,
            )
        declared = 0
        candidates: list[tuple[zipfile.ZipInfo, tuple[str, ...]]] = []
        for info in infos:
            name = info.filename
            if _unsafe(name) or _is_symlink(info):
                raise ImageError(
                    "images_zip_unsafe_entry",
                    "the ZIP has an entry that tries to leave its folder or is a link; "
                    "it was refused",
                )
            if info.flag_bits & 0x1:
                raise ImageError("images_zip_encrypted", "encrypted ZIP files are not accepted")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                # Photos never need bzip2 or LZMA, and an LZMA header can ask for a 4 GB dictionary.
                raise ImageError("images_zip_invalid", "the file is not a valid ZIP archive")
            if info.is_dir():
                continue
            declared += info.file_size
            if declared > limits.max_uncompressed:
                raise ImageError(
                    "images_zip_too_large_uncompressed",
                    "the ZIP would expand past the allowed size",
                    status=413,
                    cap_mb=limits.max_uncompressed // (1024 * 1024),
                )
            if info.file_size > 1024 * 1024 and info.file_size > limits.max_ratio * max(
                info.compress_size, 1
            ):
                raise ImageError(
                    "images_zip_bomb",
                    "the ZIP compresses far more than photos do and was refused",
                )
            parts = tuple(
                p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", ".")
            )
            if not parts or _is_junk(parts):
                res.ignored += 1
                continue
            if PurePosixPath(parts[-1]).suffix.lower() not in ALLOWED_EXTENSIONS:
                warn.add("unsupported_format", name)
                continue
            candidates.append((info, parts))
        if len(candidates) > limits.max_images:
            raise ImageError(
                "images_over_plan_limit",
                f"the ZIP has {len(candidates):,} images, more than the "
                f"{limits.max_images:,} this account allows",
                status=413,
                images=len(candidates),
                cap=limits.max_images,
            )
        if not candidates:
            raise ImageError("images_zip_empty", "the ZIP has no jpg, png or webp images")

        strip = _layout(candidates) if labels_by_file is None else 0
        by_base: dict[str, list[str]] = defaultdict(list)
        if labels_by_file is not None:
            for key in labels_by_file:
                by_base[PurePosixPath(key).name].append(key)

        staging_dir.mkdir(parents=True, exist_ok=True)
        total_read = 0
        total_pixels = 0
        total_out = 0
        t_end = time.monotonic() + limits.max_seconds
        seen: dict[str, str] = {}  # sha256 -> label
        matched: set[str] = set()
        for info, parts in candidates:
            rel = "/".join(parts[strip:])
            if labels_by_file is not None:
                full = "/".join(parts)
                key = full if full in labels_by_file else None
                if key is None and parts[-1] in by_base and len(by_base[parts[-1]]) == 1:
                    key = by_base[parts[-1]][0]
                label = labels_by_file.get(key) if key else None
                if key:
                    matched.add(key)
            else:
                p = parts[strip:]
                label = _clean_label(p[0]) if len(p) >= 2 else None
            if label is None:
                warn.add("unlabelled", rel)
                continue
            if time.monotonic() > t_end:
                raise ImageError(
                    "image_ingest_time_budget",
                    "checking the photos took longer than allowed; upload fewer or smaller photos",
                    status=408,
                )
            data = _read_capped(zf, info, limits.max_image_bytes)
            if data is None:
                warn.add("too_large", rel)
                continue
            total_read += len(data)
            if total_read > limits.max_uncompressed:
                raise ImageError(
                    "images_zip_too_large_uncompressed",
                    "the ZIP would expand past the allowed size",
                    status=413,
                    cap_mb=limits.max_uncompressed // (1024 * 1024),
                )
            try:
                norm = normalize_image(
                    data, max_pixels=limits.max_pixels, max_bytes=limits.max_image_bytes
                )
            except BadImage as bad:
                warn.add(bad.reason, rel)
                continue
            total_pixels += norm.orig_width * norm.orig_height
            if total_pixels > limits.max_total_pixels:
                raise ImageError(
                    "image_ingest_too_heavy",
                    "the photos are too large in total to check; upload smaller photos",
                    status=413,
                    megapixels=limits.max_total_pixels // 1_000_000,
                )
            prev = seen.get(norm.sha256)
            if prev is not None:
                warn.add("duplicate_in_class" if prev == label else "duplicate_across_classes", rel)
                continue
            total_out += len(norm.data)
            if total_out > limits.max_output_bytes:
                raise ImageError(
                    "images_zip_too_large_uncompressed",
                    "the ZIP would expand past the allowed size",
                    status=413,
                    cap_mb=limits.max_output_bytes // (1024 * 1024),
                )
            seen[norm.sha256] = label
            (staging_dir / f"{norm.sha256}.jpg").write_bytes(norm.data)
            res.images.append(
                IngestedImage(
                    sha256=norm.sha256,
                    label=label,
                    name=rel[-MAX_NAME_LEN:],
                    width=norm.width,
                    height=norm.height,
                    bytes=len(norm.data),
                    orig_format=norm.orig_format,
                )
            )
    if labels_by_file is not None:
        for key in labels_by_file:
            if key not in matched:
                warn.add("csv_unmatched", key)
    counts = Counter(i.label for i in res.images)
    if len(counts) < 2:
        raise ImageError(
            "images_need_two_classes",
            "found fewer than two classes; put the photos in one folder per class "
            "or add a CSV that names each file's class",
            classes=len(counts),
        )
    if len(counts) > limits.max_classes:
        raise ImageError(
            "images_too_many_classes",
            f"found {len(counts)} classes, more than the {limits.max_classes} allowed",
            classes=len(counts),
            cap=limits.max_classes,
        )
    few = sorted(k for k, v in counts.items() if v < MIN_PER_CLASS_WARN)
    if few:
        warn.add(
            "too_few_per_class",
            ", ".join(few[:_EXAMPLES]),
            classes=len(few),
            min=MIN_PER_CLASS_WARN,
        )
    if max(counts.values()) >= IMBALANCE_RATIO * min(counts.values()):
        warn.add(
            "class_imbalance", None, ratio=round(max(counts.values()) / min(counts.values()), 1)
        )
    res.classes = dict(sorted(counts.items()))
    res.warnings = warn.out()
    return res
