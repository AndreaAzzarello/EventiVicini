"""Dipendenze Python: requirements.txt è il lock con hash generato da requirements.in e ogni installazione lo verifica."""

import re
from pathlib import Path

HERE = Path(__file__).parents[1]
WORKFLOWS = Path(__file__).parents[3] / ".github" / "workflows"
INSTALL = "pip install --require-hashes --only-binary=:all: -r requirements.txt"


def test_ogni_dipendenza_del_lock_ha_versione_esatta_e_hash():
    lock = (HERE / "requirements.txt").read_text(encoding="utf-8").replace("\\\n", " ")
    lines = [line for line in lock.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert len(lines) > 7 and all("==" in line and "--hash=sha256:" in line for line in lines)


def test_le_dirette_sono_nel_lock_con_la_stessa_versione():
    lock = (HERE / "requirements.txt").read_text(encoding="utf-8").lower()
    direct = [line.strip().lower() for line in (HERE / "requirements.in").read_text(encoding="utf-8").splitlines() if "==" in line]
    assert len(direct) == 7 and all(re.search(rf"(?m)^{re.escape(d)}\b", lock) for d in direct)


def test_ogni_pip_install_dei_workflow_verifica_gli_hash():
    found = []
    for wf in sorted(WORKFLOWS.glob("*.yml")):
        found += [line.strip() for line in wf.read_text(encoding="utf-8").splitlines() if "pip install" in line]
    assert len(found) == 7
    for line in found:  # da sola su una riga (blocco `run: |`): con «:all:» in linea il YAML non si legge
        assert line.removeprefix(".venv/bin/").replace("--quiet ", "") == INSTALL
