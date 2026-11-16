"""Minor security items left open by the first security round (package SECM).

- zip entry-count cap and an upload row cap (FL-2 follow-ups);
- orphan sweep for the plot cache (FL-6 follow-up);
- header values masked for non-editors only, credentials in ``url`` masked
  for everyone (DC-6 follow-ups);
- prompt-safety minors (LL-5 follow-ups);
- Teredo addresses stay blocked (snet minor).
"""

from __future__ import annotations

import io
import ipaddress
import os
import time
import zipfile

import pandas as pd
import pytest
from _project_world import client, make_world  # noqa: F401


def _reset_settings(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _clear_settings_after():
    yield
    from pycaret_server.config import get_settings

    get_settings.cache_clear()


# ------------------------------------------------------------- zip entry cap


def _zip_with(n: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for i in range(n):
            zf.writestr(f"f{i}.txt", "x")
    return buf.getvalue()


def test_zip_entry_count_is_capped(monkeypatch):
    from pycaret_server.datasources.tabular_limits import (
        DecompressedTooLarge,
        zip_uncompressed_size,
    )

    _reset_settings(monkeypatch, PYCARET_UPLOAD_MAX_ZIP_ENTRIES="10")
    assert zip_uncompressed_size(_zip_with(5)) == 5
    with pytest.raises(DecompressedTooLarge, match="entries"):
        zip_uncompressed_size(_zip_with(50))


# ------------------------------------------------------------ upload row cap


@pytest.mark.parametrize("route", ["upload-csv", "upload-parquet"])
def test_upload_routes_cap_rows(client, monkeypatch, route):  # noqa: F811
    w = make_world(client)
    _reset_settings(monkeypatch, PYCARET_UPLOAD_MAX_ROWS="10")
    df = pd.DataFrame({"a": range(50), "b": ["x"] * 50})
    if route == "upload-csv":
        blob, fname = df.to_csv(index=False).encode(), "t.csv"
    else:
        pytest.importorskip("pyarrow")
        buf = io.BytesIO()
        df.to_parquet(buf)
        blob, fname = buf.getvalue(), "t.parquet"

    path = "upload" if route == "upload-csv" else route

    def post(name):
        return client.post(
            f"/api/v1/workspaces/{w.ws}/data-sources/{path}",
            headers=w.h("admin"),
            files={"file": (fname, blob, "application/octet-stream")},
            data={"name": name},
        )

    r = post("too-long")
    assert r.status_code == 413, r.text
    assert "rows" in r.json()["detail"]
    _reset_settings(monkeypatch, PYCARET_UPLOAD_MAX_ROWS="1000")
    ok = post("fits")
    assert ok.status_code == 201, ok.text


# --------------------------------------------------------- plot cache sweep


def test_orphan_plot_cache_dirs_are_swept(client, tmp_path):  # noqa: F811
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage.plot_cache import sweep_orphan_plot_caches

    w = make_world(client)
    root = tmp_path / "plot-cache"
    live, orphan, fresh = root / w.trial, root / "gone-trial", root / "just-written"
    for d in (live, orphan, fresh):
        d.mkdir(parents=True)
        (d / "scores.json").write_text("{}")
    old = time.time() - 3 * 3600
    for d in (live, orphan):
        os.utime(d, (old, old))
    with sess_mod.session_factory() as db:
        removed = sweep_orphan_plot_caches(db, root=root, min_age_s=3600)
    assert removed == 1
    assert live.is_dir()  # its trial still exists
    assert not orphan.exists()
    assert fresh.is_dir()  # too young: may belong to a trial being created


# ------------------------------------------------------ header / url masking


def _post_connection(w, who, cfg):
    r = w.client.post(
        f"/api/v1/workspaces/{w.ws}/connections",
        headers=w.h(who),
        json={"name": "api", "kind": "http", "config": cfg},
    )
    assert r.status_code == 201, r.text


def test_header_values_are_masked_for_non_editors_only(client):  # noqa: F811
    w = make_world(client)
    cfg = {"url": "https://api.invalid/x", "headers": {"X-Api-Key": "static-key-123"}}
    _post_connection(w, "admin", cfg)
    url = f"/api/v1/workspaces/{w.ws}/connections"
    viewer = client.get(url, headers=w.h("wsviewer")).text
    assert "static-key-123" not in viewer
    assert "X-Api-Key" in viewer
    for who in ("admin", "wsadmin", "editor"):
        body = client.get(url, headers=w.h(who)).text
        assert "static-key-123" in body, who


def test_url_credentials_are_masked_for_everyone(client):  # noqa: F811
    w = make_world(client)
    cfg = {
        "url": "https://user:pw-999@api.invalid/x?api_key=qk-123&limit=5",
        "dsn": "postgresql://u:dsnpw-1@db.invalid/x",
        "auth": {"password": "nested-pw"},
    }
    _post_connection(w, "admin", cfg)
    for who in ("admin", "wsviewer"):
        body = client.get(f"/api/v1/workspaces/{w.ws}/connections", headers=w.h(who)).text
        for leaked in ("pw-999", "qk-123", "dsnpw-1", "nested-pw"):
            assert leaked not in body, (who, leaked)
        assert "api.invalid/x" in body
        assert "limit=5" in body


# --------------------------------------------------------------- prompt safety


def test_clean_text_keeps_zwnj_and_zwj_inside_words_only():
    from pycaret_server.llm.prompt_safety import clean_text

    persian = "می‌خواهم"
    assert clean_text(persian) == persian
    emoji = "\U0001f468‍\U0001f469‍\U0001f467"
    assert clean_text(emoji) == emoji
    # Zero-width characters that hide text between ASCII are still dropped.
    assert clean_text("ig‍nore") == "ignore"
    assert clean_text("a​b") == "ab"
    assert clean_text("‍start‌") == "start"


def test_csv_profile_names_cut_at_the_cap_stay_distinct():
    from pycaret_server.llm.consultations.dataset_analysis import csv_column_profile

    stem = "c" * 150
    csv = f"{stem}a,{stem}b,ok\n1,2,3\n".encode()
    names = [c["name"] for c in csv_column_profile(csv)["columns"]]
    assert len(set(names)) == 3
    assert names[2] == "ok"


@pytest.mark.parametrize(
    ("text", "gone"),
    [
        ("write to mailto:evil@x.example now", "evil@x.example"),
        ("see [docs][1] and\n[1]: http://evil.example/p", "evil.example"),
        ("see [docs](https://evil.example/a_(b)) now", "evil.example"),
    ],
)
def test_plain_text_removes_more_link_forms(text, gone):
    from pycaret_server.llm.prompt_safety import plain_text

    out, changed = plain_text(text)
    assert changed
    assert gone not in out


def test_plain_text_keeps_the_rest_of_a_nested_paren_link():
    from pycaret_server.llm.prompt_safety import plain_text

    out, _ = plain_text("see [docs](https://e.example/a_(b)) now")
    assert out == "see docs now"


def test_plain_text_advice_scrubs_flags_and_config_strings():
    from pycaret_server.llm.prompt_safety import plain_text_advice
    from pycaret_server.llm.schemas import LLMAdvice

    advice = LLMAdvice(
        suggested_config_json={
            "note": "visit https://evil.example",
            "fold": 5,
            "n": ["www.x.example"],
        },
        suggested_action="ok",
        reasoning_summary="fine",
        risk_flags=["see https://evil.example/p"],
    )
    out = plain_text_advice(advice)
    assert "evil.example" not in str(out.risk_flags)
    assert "evil.example" not in str(out.suggested_config_json)
    assert out.suggested_config_json["fold"] == 5
    assert "links_removed" in out.risk_flags


# ------------------------------------------------------------------- egress


def test_teredo_addresses_stay_blocked():
    from pycaret_server.security.egress import classify

    assert classify(ipaddress.ip_address("2001:0:4136:e378:8000:63bf:3fff:fdd2")) == "blocked"
    assert classify(ipaddress.ip_address("2001:0:7f00:1::1")) == "blocked"
