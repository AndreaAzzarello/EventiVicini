"""controlla_csv.py: nei CSV delle fonti il ricontrollo può aggiornare solo `stato` e `note` di righe già presenti."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import controlla_csv  # noqa: E402

HEAD = "\ufeffcomune;sito;stato;note\n"
PRIMA = HEAD + "A;https://a.it;da_verificare;x\nB;https://b.it;sospeso;y\nC;https://c.it;attivo;z\n"


def test_accetta_stato_e_note_di_una_riga_da_valutare():
    assert controlla_csv.problemi(PRIMA, PRIMA.replace("da_verificare;x", 'attivo;"nuova; con punto e virgola"')) == []


@pytest.mark.parametrize("dopo", [
    PRIMA + "D;https://d.it;attivo;w\n",                              # riga in più
    PRIMA.replace("https://a.it;da_verificare", "https://e.it;attivo"),  # altra colonna
    PRIMA.replace("sospeso;y", "attivo;y"),                           # stato che il ricontrollo non tocca
    PRIMA.replace("attivo;z", "attivo;altro"),                        # riga già attiva
    PRIMA.replace("da_verificare;x", "escluso;x"),
    PRIMA.replace("stato;note", "stato;note;extra"),
])
def test_rifiuta_ogni_altro_cambio(dopo):
    assert controlla_csv.problemi(PRIMA, dopo)


def test_da_riga_di_comando_confronta_i_csv_di_due_commit(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    csv = tmp_path / "tools" / "importer" / "sources" / "x.csv"
    csv.parent.mkdir(parents=True)

    def commit(text: str) -> str:
        csv.write_text(text, encoding="utf-8", newline="\n")
        for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "m"]):
            subprocess.run(["git", *args], check=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    subprocess.run(["git", "init", "-q"], check=True)
    base = commit(PRIMA)
    assert controlla_csv.main([base, commit(PRIMA.replace("da_verificare;x", "attivo;x"))]) == 0
    assert controlla_csv.main([base, commit(PRIMA.replace("a.it", "e.it"))]) == 1
    assert "::error" in capsys.readouterr().out
