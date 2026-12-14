"""MLFLOW_<NAME> is an alias of PYCARET_<NAME> for every setting."""

from __future__ import annotations

import logging

from pycaret_server.config import (
    Settings,
    apply_env_aliases,
    get_settings,
    known_setting_names,
)


def test_alias_copies_to_pycaret_name() -> None:
    env = {"MLFLOW_SMTP_HOST": "smtp.example.com"}
    assert apply_env_aliases(env) == ["SMTP_HOST"]
    assert env["PYCARET_SMTP_HOST"] == "smtp.example.com"


def test_mlflow_wins_when_both_set() -> None:
    env = {"MLFLOW_SMTP_PORT": "2525", "PYCARET_SMTP_PORT": "587"}
    apply_env_aliases(env)
    assert env["PYCARET_SMTP_PORT"] == "2525"


def test_pycaret_alone_untouched_and_idempotent() -> None:
    env = {"PYCARET_SMTP_PORT": "587", "MLFLOW_SMTP_HOST": "h"}
    apply_env_aliases(env)
    assert env["PYCARET_SMTP_PORT"] == "587"
    assert apply_env_aliases(env) == []


def test_unknown_and_installer_names_are_left_alone() -> None:
    env = {"MLFLOW_DOMAIN": "x.example.com", "MLFLOW_PG_PASSWORD": "p", "MLFLOW_NOPE": "1"}
    assert apply_env_aliases(env) == []
    assert not any(k.startswith("PYCARET_") for k in env)


def test_empty_alias_does_not_clobber() -> None:
    env = {"MLFLOW_SMTP_HOST": "", "PYCARET_SMTP_HOST": "real"}
    apply_env_aliases(env)
    assert env["PYCARET_SMTP_HOST"] == "real"


def test_every_settings_field_is_aliasable() -> None:
    names = known_setting_names()
    assert {f.upper() for f in Settings.model_fields} <= names


def test_settings_pick_up_alias(monkeypatch) -> None:
    monkeypatch.delenv("PYCARET_SMTP_HOST", raising=False)
    monkeypatch.setenv("MLFLOW_SMTP_HOST", "mail.example.com")
    get_settings.cache_clear()
    try:
        assert get_settings().smtp_host == "mail.example.com"
    finally:
        get_settings.cache_clear()


def test_alias_logged_only_at_debug(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="pycaret_server.config"):
        apply_env_aliases({"MLFLOW_SMTP_HOST": "h"})
    assert not caplog.records


def test_installer_config_template_only_lists_real_settings() -> None:
    """Every key in the installer's config.env template is a setting the server reads."""
    import re
    from pathlib import Path

    tpl = Path(__file__).resolve().parents[3] / "infra/install/templates/config.env.template"
    keys = re.findall(r"^#\s*MLFLOW_([A-Z0-9_]+)=", tpl.read_text(encoding="utf-8"), re.M)
    assert keys
    unknown = sorted(set(keys) - known_setting_names())
    assert not unknown, unknown
