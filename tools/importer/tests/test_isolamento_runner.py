"""I test non scrivono nel riepilogo né nell'output del job che li esegue (GITHUB_STEP_SUMMARY, GITHUB_OUTPUT)."""

import os
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).parent


def test_la_fixture_toglie_le_variabili_del_runner():
    assert "GITHUB_STEP_SUMMARY" not in os.environ and "GITHUB_OUTPUT" not in os.environ


def test_con_le_variabili_del_runner_i_test_dei_guard_non_scrivono(tmp_path):
    summary, output = tmp_path / "summary.md", tmp_path / "output.txt"
    summary.write_text("", encoding="utf-8")
    output.write_text("", encoding="utf-8")
    env = {**os.environ, "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_OUTPUT": str(output)}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(TESTS / "test_guard_mac.py"),
                        str(TESTS / "test_guard.py"), str(TESTS / "test_mac_artifact.py")],
                       env=env, capture_output=True, text=True, cwd=TESTS.parent)
    assert r.returncode == 0, r.stdout + r.stderr
    assert summary.read_text(encoding="utf-8") == "" and output.read_text(encoding="utf-8") == ""
