"""Hugging Face Hub: import datasets and models, push a registered model.

Uses ``huggingface_hub`` (Apache-2.0) and ``datasets`` (Apache-2.0), both optional extras
imported inside the function that needs them. Only the public Hub (huggingface.co) is
supported; its host goes through the egress guard like any other destination.

Rules this module enforces (the API only maps its :class:`InteropError`):

* **Licenses.** A repo's ``license`` metadata is classified (:func:`license_class`):
  ``permissive`` imports freely; ``conditional`` (share-alike, copyleft, OpenRAIL, custom
  community licenses), ``non_commercial`` and ``unknown`` need the caller's explicit
  ``accept_license``. The license is kept with the imported object, and an imported model whose
  license is not permissive cannot be pushed back to the Hub.
* **Gating.** A gated repo needs a token whose owner already got access; without it the Hub's
  answer becomes ``hf_gated_no_access``. We never try to accept terms on someone's behalf.
* **No code from the Hub runs here.** Datasets load without remote code; models import only
  non-pickle file types (safetensors, ONNX, JSON, text, GGUF ...) because ``.bin`` / ``.pt`` /
  ``.pkl`` files execute code when loaded.
"""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.interop.errors import InteropError

HUB_URL = "https://huggingface.co"
_REPO_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,95})?")
_REVISION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}")

PERMISSIVE_LICENSES = frozenset(
    {
        "apache-2.0",
        "mit",
        "bsd",
        "bsd-2-clause",
        "bsd-3-clause",
        "bsd-3-clause-clear",
        "isc",
        "cc0-1.0",
        "cc-by-4.0",
        "cc-by-3.0",
        "cc-by-2.0",
        "odc-by",
        "pddl",
        "unlicense",
        "zlib",
        "bsl-1.0",
        "afl-3.0",
        "wtfpl",
        "artistic-2.0",
        "ms-pl",
    }
)

#: File types a model import may download (none of them runs code when read).
SAFE_SUFFIXES = (
    ".safetensors",
    ".onnx",
    ".json",
    ".md",
    ".txt",
    ".gguf",
    ".tflite",
    ".model",
    ".vocab",
    ".jinja",
)
#: Never imported: pickle-based formats.
PICKLE_SUFFIXES = (".bin", ".pt", ".pth", ".pkl", ".pickle", ".joblib", ".ckpt", ".npy", ".npz", ".h5")


def license_class(licenses: Any) -> str:
    """``permissive`` | ``conditional`` | ``non_commercial`` | ``unknown`` for a repo's license(s)."""
    if isinstance(licenses, str):
        licenses = [licenses]
    ids = [str(x).strip().lower() for x in (licenses or []) if str(x).strip()]
    if not ids:
        return "unknown"
    if any("-nc" in x or x.endswith("-nc") for x in ids):
        return "non_commercial"
    if all(x in PERMISSIVE_LICENSES for x in ids):
        return "permissive"
    if any(x in ("other", "unknown") for x in ids):
        return "unknown"
    return "conditional"


def check_repo_id(repo_id: Any) -> str:
    text = str(repo_id or "").strip()
    if not _REPO_ID.fullmatch(text):
        raise InteropError(
            "hf_repo_invalid",
            "The repository must look like owner/name (letters, digits, '.', '-' and '_').",
        )
    return text


def check_revision(revision: Any) -> str | None:
    if revision in (None, ""):
        return None
    text = str(revision).strip()
    if not _REVISION.fullmatch(text) or ".." in text:
        raise InteropError("hf_revision_invalid", "The revision is not a valid branch, tag or commit.")
    return text


def _guard_host() -> None:
    from pycaret_server.security.egress import EgressBlockedError, hub_url

    try:
        hub_url(None, default=HUB_URL)
    except EgressBlockedError as exc:
        raise InteropError("hf_host_blocked", str(exc), status=422) from exc


def _api(token: str | None) -> Any:
    """A ``HfApi`` for the public Hub (replaced by tests)."""
    try:
        from huggingface_hub import HfApi
    except ImportError as exc:
        raise InteropError(
            "hf_not_available",
            "Hugging Face support is not installed on this server.",
            status=501,
        ) from exc
    _guard_host()
    return HfApi(endpoint=HUB_URL, token=token or None)


def translate(exc: BaseException) -> BaseException:
    """The Hub's exceptions (by class name / HTTP status) as an :class:`InteropError`."""
    if isinstance(exc, InteropError):
        return exc
    names = {c.__name__ for c in type(exc).__mro__}
    resp = getattr(exc, "response", None)
    http = getattr(resp, "status_code", None)
    if "GatedRepoError" in names:
        return InteropError(
            "hf_gated_no_access",
            "This repository is gated. Accept its terms on huggingface.co with the account of "
            "your token, then try again.",
            status=403,
        )
    if names & {"RepositoryNotFoundError", "RevisionNotFoundError", "EntryNotFoundError"} or http == 404:
        return InteropError(
            "hf_repo_not_found",
            "The repository was not found (or it is private and the token cannot see it).",
            status=404,
        )
    if http == 401 or "LocalTokenNotFoundError" in names:
        return InteropError("hf_token_invalid", "Hugging Face rejected the token.", status=401)
    if http == 403:
        return InteropError(
            "hf_gated_no_access",
            "This token cannot read the repository (it may be gated, or the token lacks access).",
            status=403,
        )
    return exc


def whoami(token: str | None) -> dict[str, Any]:
    """Who the token belongs to (also the connection test)."""
    try:
        me = _api(token).whoami()
    except Exception as exc:  # noqa: BLE001
        t = translate(exc)
        if t is exc:
            raise
        raise t from exc
    return {"name": me.get("name"), "type": me.get("type")}


def _license_of(info: Any) -> list[str]:
    card = getattr(info, "card_data", None) or getattr(info, "cardData", None)
    lic = None
    if card is not None:
        lic = getattr(card, "license", None)
        if lic is None and isinstance(card, dict):
            lic = card.get("license")
    if lic is None:
        for tag in getattr(info, "tags", None) or []:
            if str(tag).startswith("license:"):
                lic = str(tag).split(":", 1)[1]
                break
    if lic is None:
        return []
    return [str(x) for x in lic] if isinstance(lic, list | tuple) else [str(lic)]


def _card_dict(info: Any, repo_id: str, kind: str) -> dict[str, Any]:
    licenses = _license_of(info)
    gated = getattr(info, "gated", False)
    card = getattr(info, "card_data", None)
    configs: list[str] = []
    raw_cfgs = getattr(card, "configs", None) if card is not None else None
    for c in raw_cfgs or []:
        name = c.get("config_name") if isinstance(c, dict) else getattr(c, "config_name", None)
        if name:
            configs.append(str(name))
    return {
        "repo_id": repo_id,
        "kind": kind,
        "license": licenses,
        "license_class": license_class(licenses),
        "gated": gated if gated in ("auto", "manual") else bool(gated),
        "private": bool(getattr(info, "private", False)),
        "sha": getattr(info, "sha", None),
        "downloads": getattr(info, "downloads", None),
        "likes": getattr(info, "likes", None),
        "tags": [str(t) for t in (getattr(info, "tags", None) or [])][:30],
        "configs": configs,
    }


def dataset_card(repo_id: str, *, token: str | None, revision: str | None = None) -> dict[str, Any]:
    repo_id = check_repo_id(repo_id)
    try:
        info = _api(token).dataset_info(repo_id, revision=check_revision(revision))
    except Exception as exc:  # noqa: BLE001
        t = translate(exc)
        if t is exc:
            raise
        raise t from exc
    return _card_dict(info, repo_id, "dataset")


def model_card_info(repo_id: str, *, token: str | None, revision: str | None = None) -> dict[str, Any]:
    repo_id = check_repo_id(repo_id)
    try:
        info = _api(token).model_info(repo_id, revision=check_revision(revision), files_metadata=True)
    except Exception as exc:  # noqa: BLE001
        t = translate(exc)
        if t is exc:
            raise
        raise t from exc
    card = _card_dict(info, repo_id, "model")
    files = []
    for s in getattr(info, "siblings", None) or []:
        name = str(getattr(s, "rfilename", ""))
        if name:
            files.append({"name": name, "size": getattr(s, "size", None)})
    card["files"] = files
    return card


def require_acceptance(card: dict[str, Any], *, accept_license: bool) -> None:
    """Refuse unless the caller accepted a license that is not plainly permissive."""
    if card.get("license_class") != "permissive" and not accept_license:
        lic = ", ".join(card.get("license") or []) or "none declared"
        raise InteropError(
            "hf_license_needs_acceptance",
            f"This repository's license ({lic}) needs your confirmation before it is imported. "
            "Check that your use is allowed, then confirm.",
            license=lic,
            license_class=str(card.get("license_class")),
        )


# ------------------------------------------------------------------ datasets


def _cell_ok(v: Any) -> bool:
    if v is None or isinstance(v, str | int | float | bool):
        return True
    if isinstance(v, list | tuple):
        return all(_cell_ok(x) for x in v[:50])
    if isinstance(v, dict):
        if "bytes" in v or "array" in v:  # image / audio payloads
            return False
        return all(_cell_ok(x) for x in v.values())
    return False


def load_dataset_frame(
    repo_id: str,
    *,
    config_name: str | None,
    split: str | None,
    revision: str | None,
    token: str | None,
    max_rows: int,
) -> tuple[Any, dict[str, Any]]:
    """``(DataFrame, meta)`` of a dataset split, streamed and cut at ``max_rows``.

    ``meta`` has ``rows``, ``truncated`` (the split was longer than the cap) and
    ``dropped_columns`` (image / audio / binary columns, which are not tabular data).
    """
    import itertools

    import pandas as pd

    repo_id = check_repo_id(repo_id)
    _guard_host()
    try:
        from datasets import load_dataset
    except ImportError as exc:
        raise InteropError(
            "hf_not_available",
            "Hugging Face support is not installed on this server.",
            status=501,
        ) from exc
    try:
        ds = load_dataset(
            repo_id,
            name=config_name or None,
            split=split or "train",
            revision=check_revision(revision),
            token=token or None,
            streaming=True,
        )
        rows = list(itertools.islice(iter(ds), max_rows + 1))
    except Exception as exc:  # noqa: BLE001
        t = translate(exc)
        if t is exc:
            raise InteropError(
                "hf_dataset_unreadable",
                "This dataset could not be read as a table. Pick another configuration or split.",
            ) from exc
        raise t from exc
    truncated = len(rows) > max_rows
    rows = rows[:max_rows]
    if not rows:
        raise InteropError("hf_no_rows", "This split has no rows.")
    dropped = sorted({k for r in rows[:200] for k, v in r.items() if not _cell_ok(v)})
    clean = [{k: v for k, v in r.items() if k not in dropped} for r in rows]
    df = pd.json_normalize(clean) if any(isinstance(v, dict) for v in clean[0].values()) else pd.DataFrame(clean)
    if df.shape[1] == 0:
        raise InteropError("hf_no_rows", "This split has no tabular columns (only images, audio or binary data).")
    from pycaret_server.datasources.type_mapping import normalise_frame

    return normalise_frame(df), {"rows": len(df), "truncated": truncated, "dropped_columns": dropped}


# -------------------------------------------------------------------- models


def pick_model_files(card: dict[str, Any], *, max_bytes: int) -> list[dict[str, Any]]:
    """The files of a model repo an import may download (safe types, under the byte cap)."""
    chosen = []
    total = 0
    skipped_pickle = 0
    for f in card.get("files") or []:
        name = str(f["name"]).lower()
        if name.endswith(PICKLE_SUFFIXES):
            skipped_pickle += 1
            continue
        if name.endswith(SAFE_SUFFIXES) and ".." not in name and not name.startswith("/"):
            chosen.append(f)
            total += int(f.get("size") or 0)
    if not chosen:
        raise InteropError(
            "hf_no_safe_files",
            "This model has no files that can be imported safely (only pickle-based weights such "
            "as .bin or .pt, which can run code when loaded).",
            skipped=skipped_pickle,
        )
    if total > max_bytes:
        raise InteropError(
            "hf_too_large",
            f"The model files add up to {total:,} bytes, more than the {max_bytes:,}-byte limit.",
            size=total,
            cap=max_bytes,
        )
    return chosen


def download_model_files(
    repo_id: str, *, files: list[dict[str, Any]], revision: str | None, token: str | None, local_dir: str
) -> list[str]:
    """Download ``files`` into ``local_dir``; returns the relative names."""
    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise InteropError(
            "hf_not_available", "Hugging Face support is not installed on this server.", status=501
        ) from exc
    _guard_host()
    out = []
    for f in files:
        try:
            hf_hub_download(
                repo_id,
                filename=f["name"],
                revision=check_revision(revision),
                token=token or None,
                local_dir=local_dir,
            )
        except Exception as exc:  # noqa: BLE001
            t = translate(exc)
            if t is exc:
                raise
            raise t from exc
        out.append(str(f["name"]))
    return out


# ---------------------------------------------------------------------- push


def render_model_card(
    *,
    name: str,
    license_id: str,
    task: str | None,
    metrics: dict[str, Any],
    params: dict[str, Any],
    export_format: str,
    source_note: str,
) -> str:
    """A short model card (README.md with Hub metadata), written from our own template."""
    lines = [
        "---",
        f"license: {license_id}",
        "library_name: scikit-learn" if export_format in ("joblib", "pickle") else f"library_name: {export_format}",
        "tags:",
        "  - tabular",
        "  - mymlflow",
    ]
    if task:
        lines.append(f"  - {task}")
    lines += ["---", "", f"# {name}", "", source_note, ""]
    if metrics:
        lines += ["## Metrics", "", "| metric | value |", "| --- | --- |"]
        for k in sorted(metrics)[:30]:
            v = metrics[k]
            lines.append(f"| {k} | {round(v, 4) if isinstance(v, float) else v} |")
        lines.append("")
    if params:
        lines += ["## Training settings", ""]
        for k in sorted(params)[:30]:
            lines.append(f"- {k}: {params[k]}")
        lines.append("")
    if export_format in ("joblib", "pickle"):
        lines += [
            "## Loading",
            "",
            "The file is a Python pickle. Only load it if you trust who published it.",
            "",
        ]
    return "\n".join(lines)


def push_files(
    repo_id: str,
    *,
    files: dict[str, bytes],
    token: str | None,
    private: bool,
    commit_message: str,
) -> dict[str, Any]:
    """Create the repo if needed (private unless asked) and commit ``files`` to it."""
    import io

    repo_id = check_repo_id(repo_id)
    if "/" not in repo_id:
        raise InteropError("hf_repo_invalid", "Use owner/name so the repository is created under your account.")
    if not token:
        raise InteropError("hf_token_invalid", "A Hugging Face token with write access is needed.", status=401)
    api = _api(token)
    try:
        api.create_repo(repo_id=repo_id, repo_type="model", private=private, exist_ok=True)
        last = None
        for path, data in files.items():
            last = api.upload_file(
                path_or_fileobj=io.BytesIO(data),
                path_in_repo=path,
                repo_id=repo_id,
                repo_type="model",
                commit_message=commit_message[:200],
            )
    except Exception as exc:  # noqa: BLE001
        t = translate(exc)
        if isinstance(t, InteropError) and t.code != "hf_repo_not_found":
            raise t from exc
        raise InteropError(
            "hf_push_failed",
            "Hugging Face did not accept the upload. Check the repository name and that the token "
            "can write to it.",
            status=502,
        ) from exc
    return {"repo_id": repo_id, "url": f"{HUB_URL}/{repo_id}", "commit": str(last) if last else None}
