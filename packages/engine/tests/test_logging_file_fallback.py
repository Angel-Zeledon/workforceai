import logging
import os

import pytest

from pycaret.internal.logging import create_logger


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("PYCARET_LOG_FILE", raising=False)
    monkeypatch.delenv("PYCARET_CUSTOM_LOGGING_PATH", raising=False)


def _handler(logger):
    assert len(logger.handlers) == 1
    return logger.handlers[0]


def test_env_file_is_used(monkeypatch, tmp_path):
    p = tmp_path / "x.log"
    monkeypatch.setenv("PYCARET_LOG_FILE", str(p))
    h = _handler(create_logger(True))
    assert isinstance(h, logging.FileHandler)
    assert os.path.samefile(h.baseFilename, p)
    h.close()


def test_empty_env_disables_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYCARET_LOG_FILE", "")
    h = _handler(create_logger(True))
    assert not isinstance(h, logging.FileHandler)
    assert not (tmp_path / "logs.log").exists()


def test_unwritable_path_falls_back_silently(monkeypatch, tmp_path, recwarn, capsys):
    monkeypatch.setenv("PYCARET_LOG_FILE", str(tmp_path / "missing" / "logs.log"))
    h = _handler(create_logger(True))
    assert not isinstance(h, logging.FileHandler)
    assert len(recwarn) == 0
    assert "Traceback" not in capsys.readouterr().err
