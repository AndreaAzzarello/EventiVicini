"""Azioni dei workflow: fissate allo SHA; in CI e import il checkout non salva credenziali."""

import re
from pathlib import Path

WORKFLOWS = Path(__file__).parents[3] / ".github" / "workflows"


def test_ogni_azione_e_fissata_allo_sha_con_la_versione_nel_commento():
    sbagliate = [f"{f.name}: {riga.strip()}" for f in sorted(WORKFLOWS.glob("*.yml"))
                 for riga in f.read_text(encoding="utf-8").splitlines()
                 if re.match(r"\s*(- )?uses:", riga) and not re.search(r"@[0-9a-f]{40} # v\d+\.\d+\.\d+$", riga)]
    assert sbagliate == []


def test_i_checkout_di_ci_e_import_non_salvano_le_credenziali():
    for nome, attesi in (("ci.yml", 5), ("import-events.yml", 4)):
        passi = (WORKFLOWS / nome).read_text(encoding="utf-8").split("\n      - ")
        checkout = [p for p in passi if p.startswith("uses: actions/checkout@")]
        assert len(checkout) == attesi and all("persist-credentials: false" in p for p in checkout), nome
