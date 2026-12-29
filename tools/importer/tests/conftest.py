"""In CI il runner imposta GITHUB_STEP_SUMMARY e GITHUB_OUTPUT: i test non devono scriverci (riepilogo del run vero)."""

import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import fetch  # noqa: E402
import logsafe  # noqa: E402


@pytest.fixture(autouse=True)
def _senza_dns(monkeypatch):
    """Il controllo sugli indirizzi di fetch.py non interroga il DNS nei test."""
    monkeypatch.setattr(fetch, "resolve", lambda host: [])


@pytest.fixture(autouse=True)
def _isola_file_del_runner(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)


@pytest.fixture(autouse=True)
def _isola_logging():
    """Gli script chiamano logsafe.setup(): senza questo il suo handler (su uno stream poi chiuso) e i livelli restano ai test dopo."""
    root = logging.getLogger()
    handlers = list(root.handlers)
    levels = {log: log.level for log in (root, logging.getLogger("httpx"), logging.getLogger("httpcore"))}
    yield
    for h in list(root.handlers):  # la lista non si riassegna: pytest aggiunge i suoi handler a ogni fase
        if h not in handlers and isinstance(h.formatter, logsafe.RedactingFormatter):
            root.removeHandler(h)
    for log, level in levels.items():
        log.setLevel(level)
