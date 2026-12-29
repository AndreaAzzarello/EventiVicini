"""Parità tra i CSV delle fonti e web/src/lib/data/fonti-licenze.ts (#40).

Il file è generato da build_source_licenses.py; lo legge anche web/src/lib/fonti-licenze.test.ts. Se cambi `stato` o `licenza`
in un CSV e non rigeneri il file, questo test diventa rosso.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from build_source_licenses import OUT, host_of, licenses_by_host, render  # noqa: E402


def test_il_file_del_web_coincide_con_i_csv():
    assert OUT.read_text(encoding="utf-8") == render(licenses_by_host())  # tutto il file, non solo l'oggetto


def test_ogni_host_ha_una_sola_licenza_e_nessuno_ha_www():
    table = licenses_by_host()
    hosts = [h for hs in table.values() for h in hs]
    assert len(hosts) == len(set(hosts))
    assert not [h for h in hosts if h.startswith("www.") or h != h.lower()]


def test_host_of():
    assert host_of("https://www.Comune.Acuto.fr.it/eventi") == "comune.acuto.fr.it"
    assert host_of("") == ""


def test_licenze_non_aperte_o_non_chiare_restano_fuori(tmp_path):
    (tmp_path / "x.csv").write_text(
        "regione;provincia;comune;codice_istat;sito;url_eventi;cms;fornitore;stato;licenza;robots_ok;note;comune_alt\n"
        "R;P;A;1;https://www.a.it;;c;;attivo;CC-BY-4.0;si;;\n"
        "R;P;B;2;https://b.it;;c;;attivo;non-chiara;si;;\n"
        "R;P;C;3;https://c.it;;c;;da_verificare;CC-BY-4.0;si;;\n"
        "R;P;D;4;https://d.it;https://eventi.d.it/x;c;;attivo;CC-BY-3.0;si;;\n",
        encoding="utf-8",
    )
    assert licenses_by_host(tmp_path) == {"CC-BY-4.0": ["a.it"], "CC-BY-3.0": ["d.it", "eventi.d.it"]}
