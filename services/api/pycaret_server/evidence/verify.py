"""Verify an evidence pack: are the files and the manifest as the server signed them?

Library: :func:`verify_zip`. Command line (needs no running server)::

    python -m pycaret_server.evidence.verify pack.zip [--key-id <key id published by the server>] [--json]

Exit code 0 = intact, 1 = altered, 2 = not a readable evidence pack, 3 = signed by another key.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from typing import Any, BinaryIO

from pycaret_server.evidence import signing

MANIFEST = "manifest.json"
SIGNATURE = "manifest.sig.json"
MAX_ENTRIES = 5000
MAX_UNCOMPRESSED = 1_500_000_000
_CHUNK = 1 << 20


def _hash_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> str:
    h = hashlib.sha256()
    with zf.open(info) as fh:
        while chunk := fh.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _result(status: str, **extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "status": status,
        "reasons": [],
        "signature": {"present": False, "valid": False, "key_id": None, "key_matches_server": None},
        "manifest": None,
        "files": {"total": 0, "ok": 0, "modified": [], "missing": [], "extra": []},
    }
    base.update(extra)
    return base


def verify_zip(source: BinaryIO | bytes, server_key_id: str | None = None) -> dict[str, Any]:
    """``status``: ``intact``; ``altered`` (a file or the manifest changed); ``unverified_key`` (consistent,
    but signed with a key other than ``server_key_id``); ``invalid`` (not an evidence pack at all)."""
    fh: BinaryIO = io.BytesIO(source) if isinstance(source, bytes | bytearray) else source
    try:
        zf = zipfile.ZipFile(fh)
    except (zipfile.BadZipFile, OSError, ValueError):
        return _result("invalid", reasons=["not_a_zip"])
    with zf:
        infos = {i.filename: i for i in zf.infolist() if not i.is_dir()}
        if len(zf.infolist()) > MAX_ENTRIES or sum(i.file_size for i in infos.values()) > MAX_UNCOMPRESSED:
            return _result("invalid", reasons=["pack_too_large"])
        if MANIFEST not in infos or SIGNATURE not in infos:
            return _result("invalid", reasons=["manifest_or_signature_missing"])
        try:
            manifest_bytes = zf.read(MANIFEST)
            manifest = json.loads(manifest_bytes)
            sig_doc = json.loads(zf.read(SIGNATURE))
            listed = {f["path"]: f for f in manifest["files"]}
        except (ValueError, KeyError, TypeError, zipfile.BadZipFile):
            return _result("invalid", reasons=["manifest_unreadable"])

        out = _result("intact")
        out["manifest"] = {
            "pack_id": manifest.get("pack_id"),
            "generated_at": manifest.get("generated_at"),
            "deployment_id": manifest.get("deployment_id"),
            "period": manifest.get("period"),
            "file_count": len(listed),
        }
        valid, reason = signing.check(sig_doc, manifest_bytes)
        key_id = sig_doc.get("key_id") if isinstance(sig_doc, dict) else None
        out["signature"] = {
            "present": True,
            "valid": valid,
            "key_id": key_id,
            "key_matches_server": (key_id == server_key_id) if server_key_id else None,
        }
        reasons: list[str] = []
        if not valid:
            reasons.append(reason or "signature_invalid")
        if valid and server_key_id and key_id != server_key_id:
            reasons.append("signed_with_another_key")
        modified: list[str] = []
        missing: list[str] = []
        ok = 0
        for path, entry in sorted(listed.items()):
            info = infos.get(path)
            if info is None:
                missing.append(path)
                continue
            try:
                same = _hash_member(zf, info) == entry.get("sha256") and info.file_size == entry.get("size")
            except (zipfile.BadZipFile, OSError, RuntimeError):
                same = False
            if same:
                ok += 1
            else:
                modified.append(path)
        extra = sorted(set(infos) - set(listed) - {MANIFEST, SIGNATURE})
        out["files"] = {
            "total": len(listed),
            "ok": ok,
            "modified": modified,
            "missing": missing,
            "extra": extra,
        }
        if modified:
            reasons.append("files_modified")
        if missing:
            reasons.append("files_missing")
        if extra:
            reasons.append("files_added")
        out["reasons"] = reasons
        hard = [r for r in reasons if r != "signed_with_another_key"]
        if hard:
            out["status"] = "altered"
        elif reasons:
            # Consistent and validly signed, but not by the key you asked about.
            out["status"] = "unverified_key"
        return out


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in args
    key_id = None
    if "--key-id" in args:
        i = args.index("--key-id")
        key_id = args[i + 1] if i + 1 < len(args) else None
        del args[i : i + 2]
    paths = [a for a in args if not a.startswith("--")]
    if len(paths) != 1:
        print("usage: python -m pycaret_server.evidence.verify pack.zip [--key-id ID] [--json]", file=sys.stderr)
        return 2
    try:
        with open(paths[0], "rb") as fh:
            res = verify_zip(fh, key_id)
    except OSError as exc:
        print(f"cannot read {paths[0]}: {exc.strerror}", file=sys.stderr)
        return 2
    if as_json:
        print(json.dumps(res, indent=2))
    else:
        f = res["files"]
        print(f"status: {res['status']}  (files ok {f['ok']}/{f['total']})")
        for label in ("modified", "missing", "extra"):
            for p in f[label]:
                print(f"  {label}: {p}")
        for r in res["reasons"]:
            print(f"  reason: {r}")
    return {"intact": 0, "altered": 1, "unverified_key": 3}.get(res["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
