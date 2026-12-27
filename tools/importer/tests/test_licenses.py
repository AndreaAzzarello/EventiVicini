"""licenses.py: limiti di rete del percorso normale."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import licenses  # noqa: E402


def test_il_percorso_normale_usa_il_limite_per_ip(monkeypatch, tmp_path):
    gates = []
    monkeypatch.setattr(licenses, "read_rows", lambda: [{"comune": "Alfa", "sito": "https://a.it", "stato": "candidato", "regione": "Lazio"}])
    monkeypatch.setattr(licenses, "analyze", lambda f, r: gates.append(f.gate) or {
        "comune": "Alfa", "cms": "plone", "classe": "x", "frase": "", "pagina": "", "errore": "", "conflitto": False})
    monkeypatch.setattr(licenses, "recommend", lambda a: ("", "no"))
    monkeypatch.setattr(licenses, "render", lambda results: "")
    assert licenses.main(["--no-csv", "--out", str(tmp_path / "r.md")]) == 0
    assert gates[0].ip_interval == 1.0
