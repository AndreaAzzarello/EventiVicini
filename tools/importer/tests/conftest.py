"""In CI il runner imposta GITHUB_STEP_SUMMARY e GITHUB_OUTPUT: i test non devono scriverci (riepilogo del run vero)."""

import pytest


@pytest.fixture(autouse=True)
def _isola_file_del_runner(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
