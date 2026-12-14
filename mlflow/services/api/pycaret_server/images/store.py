"""Where an image source's bytes live, and who may read them.

Layout (object-store keys)::

    images/<workspace_id>/<source_id>/manifest.json
    images/<workspace_id>/<source_id>/files/<sha256>.jpg
    images/<workspace_id>/<source_id>/thumbs/<sha256>-<size>.jpg
    images/<workspace_id>/<source_id>/emb-<model8>.npz

``config["manifest_uri"]`` is the only stored location; every other object is
derived from it by sibling path, and only after it was checked to end with
``/images/<workspace_id>/<source_id>/manifest.json`` of the row asking, so a
forged row cannot point at another tenant's files. A sha256 is served only if
the manifest lists it.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from typing import Any

from pycaret_server.images.errors import ImageError

KEY_PREFIX = "images"
THUMB_SIZES = (96, 160, 320)
_SHA = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")

MANIFEST_VERSION = 1


def is_sha256(value: str) -> bool:
    return bool(_SHA.fullmatch(value or ""))


def source_key(workspace_id: str, source_id: str, *tail: str) -> str:
    if not _ID.fullmatch(str(workspace_id)) or not _ID.fullmatch(str(source_id)):
        raise ValueError("invalid id for an image key")
    return "/".join([KEY_PREFIX, workspace_id, source_id, *tail])


def _gone() -> ImageError:
    return ImageError(
        "image_source_files_missing",
        "the files of this image source could not be read; upload the images again",
        status=410,
    )


def base_uri(config: dict[str, Any], workspace_id: str, source_id: str) -> str:
    """Folder URI of the source, from its (checked) ``manifest_uri``."""
    uri = str((config or {}).get("manifest_uri") or "")
    suffix = f"/{KEY_PREFIX}/{workspace_id}/{source_id}/manifest.json"
    if not uri.endswith(suffix) or ".." in uri or not uri.startswith(("file://", "s3://")):
        raise _gone()
    return uri[: -len("/manifest.json")]


def _get(uri: str) -> bytes:
    from pycaret_server.storage import get_object_store

    try:
        return get_object_store().get_bytes(uri)
    except Exception as exc:  # noqa: BLE001
        raise _gone() from exc


def read_manifest(config: dict[str, Any], workspace_id: str, source_id: str) -> dict[str, Any]:
    base = base_uri(config, workspace_id, source_id)
    try:
        data = json.loads(_get(base + "/manifest.json"))
    except ValueError as exc:
        raise _gone() from exc
    if not isinstance(data, dict) or not isinstance(data.get("images"), list):
        raise _gone()
    return data


def write_source(
    workspace_id: str,
    source_id: str,
    staging: Path,
    manifest: dict[str, Any],
) -> str:
    """Upload every staged file then the manifest; return the manifest URI."""
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    blob = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
    uri = store.put_bytes(source_key(workspace_id, source_id, "manifest.json"), blob)
    base = uri[: -len("/manifest.json")]
    try:
        for img in manifest["images"]:
            sha = img["sha256"]
            with (staging / f"{sha}.jpg").open("rb") as fh:
                store.put_file(source_key(workspace_id, source_id, "files", f"{sha}.jpg"), fh)
    except Exception:
        delete_source(base, [i["sha256"] for i in manifest["images"]])
        raise
    return uri


def image_uri(base: str, sha: str) -> str:
    if not is_sha256(sha):
        raise ImageError("image_not_found", "image not found", status=404)
    return f"{base}/files/{sha}.jpg"


def read_image(base: str, sha: str) -> bytes:
    return _get(image_uri(base, sha))


def thumbnail(base: str, sha: str, size: int) -> bytes:
    """JPEG thumbnail (cached in the store); ``size`` is one of THUMB_SIZES."""
    from pycaret_server.storage import get_object_store

    if size not in THUMB_SIZES:
        raise ImageError("image_thumb_size_invalid", "unsupported thumbnail size", size=size)
    store = get_object_store()
    uri = f"{base}/thumbs/{sha}-{size}.jpg"
    try:
        if store.exists(uri):
            return store.get_bytes(uri)
    except Exception:  # noqa: BLE001 - fall through and rebuild
        pass
    from PIL import Image

    with Image.open(io.BytesIO(read_image(base, sha))) as im:
        im = im.convert("RGB")
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=80)
    blob = out.getvalue()
    try:
        folder, _, name = uri.rpartition("/thumbs/")
        store.put_bytes(source_key_from_base(folder, "thumbs", name), blob)
    except Exception:  # noqa: BLE001 - the cache is an optimisation
        pass
    return blob


def source_key_from_base(base: str, *tail: str) -> str:
    """Object key for a path below ``base`` (``.../images/<ws>/<id>``)."""
    i = base.index(f"/{KEY_PREFIX}/")
    return base[i + 1 :] + "/" + "/".join(tail)


def object_uris(base: str, shas: list[str]) -> list[str]:
    """Every URI a source may own (for delete / purge)."""
    out = [base + "/manifest.json"]
    for sha in shas:
        out.append(f"{base}/files/{sha}.jpg")
        out.extend(f"{base}/thumbs/{sha}-{s}.jpg" for s in THUMB_SIZES)
    return out


def delete_source(base: str, shas: list[str], extra: list[str] | None = None) -> None:
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    for uri in [*object_uris(base, shas), *(extra or [])]:
        try:
            store.delete(uri)
        except Exception:  # noqa: BLE001 - best effort, like every purge
            pass
