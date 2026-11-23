"""Every machine error code the API can raise has an English and Spanish string."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from _error_codes import placeholders, scan, scan_coded_raises

from pycaret_server.errors import ApiError

LOCALES = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "i18n" / "locales"


def _catalogue(lang: str) -> dict[str, str]:
    data = json.loads((LOCALES / lang / "errors.json").read_text(encoding="utf8"))
    return data["codes"]


CODES = {**scan(), **scan_coded_raises()}


def test_scan_finds_the_codes():
    assert len(CODES) > 300
    assert not [c for c in CODES if c.startswith("<non-literal")], "error codes must be literals"
    for code in ("tuning_grid_too_large", "plan_limit", "email_unverified", "run_not_found"):
        assert code in CODES


def test_codes_are_stable_snake_case():
    bad = [c for c in CODES if not re.fullmatch(r"[a-z][a-z0-9_]*", c)]
    assert not bad


@pytest.mark.parametrize("lang", ["en", "es"])
def test_every_code_has_a_string(lang):
    cat = _catalogue(lang)
    missing = sorted(set(CODES) - set(cat))
    assert not missing, f"{lang}: no string for {missing}"
    empty = [c for c in CODES if not cat[c].strip()]
    assert not empty


def test_no_orphan_strings():
    for lang in ("en", "es"):
        extra = sorted(set(_catalogue(lang)) - set(CODES))
        assert not extra, f"{lang}: strings for codes nothing raises: {extra}"


def test_placeholders_match_the_raise_site_params():
    """A string may only interpolate params the raise site actually sends."""
    for lang in ("en", "es"):
        cat = _catalogue(lang)
        for code, info in CODES.items():
            unknown = placeholders(cat[code]) - set(info["params"])
            assert not unknown, f"{lang}/{code} uses {unknown}, sends {info['params']}"


def test_api_error_body_has_detail_code_params(client_factory=None):
    err = ApiError(422, "x_y", "bad {z}", z=["a", 1], w={"k": object()})
    assert err.detail == "bad {z}"
    assert err.code == "x_y"
    assert err.params["z"] == ["a", 1]
    assert isinstance(err.params["w"]["k"], str)
