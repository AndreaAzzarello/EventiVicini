"""Autorizzazioni scritte dei Comuni (autorizzazioni.csv, #209): superano solo la clausola non commerciale."""

import sys
from datetime import date
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

import activate  # noqa: E402
import licenses  # noqa: E402
import run  # noqa: E402
from geo import slugify  # noqa: E402
from registry import read_authorizations, read_rows  # noqa: E402

CC = "<p>I contenuti del sito sono rilasciati con licenza CC-BY 4.0.</p>"
NC = "<p>Nulla potrà essere copiato o rivenduto per fini di lucro.</p>"
RISERVATI = "<p>Tutti i diritti riservati.</p>"
ROW = {"codice_istat": "016042", "note": "licenza[attivare]: https://x.it/note — «x»"}


def motivo(body, row=ROW, robots=""):
    handler = lambda req: httpx.Response(200, text=robots if req.url.path == "/robots.txt" else body)  # noqa: E731
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return activate.legal_reason(licenses.check_clause(licenses.Fetcher(client, min_interval=0, cache_dir=None), row))


def test_supera_solo_la_clausola_non_commerciale_del_comune_autorizzato():
    assert motivo(CC + NC) is None
    assert "non commerciale" in motivo(CC + NC, ROW | {"codice_istat": "016001"})
    assert "restrittiva" in motivo(CC + NC + RISERVATI)
    assert "non verificabili" in motivo(NC)  # senza la licenza aperta nella pagina
    assert "robots" in motivo(CC + NC, robots="User-agent: *\nDisallow: /")


@pytest.mark.parametrize("istat, pagina, conflitto", [("016042", CC + NC, False), ("016001", CC + NC, True),
                                                      ("016042", CC + NC + RISERVATI, True)])
def test_licenses_non_segna_conflitto_per_la_sola_clausola_autorizzata(monkeypatch, istat, pagina, conflitto):
    monkeypatch.setattr(licenses, "get", lambda f, url: httpx.Response(200, text=pagina, request=httpx.Request("GET", url)))
    monkeypatch.setattr(licenses, "robots_state", lambda f, url: "si")
    row = {"comune": "X", "codice_istat": istat, "cms": "plone", "sito": "https://x.it", "url_eventi": ""}
    assert licenses.analyze(None, row)["conflitto"] is conflitto


def test_report_clausole_separa_le_autorizzate_anche_con_l_esito_gia_salvato():
    rows = [ROW | {"comune": "Brusaporto", "provincia": "BG"}]
    state = {"016042": {"url": "https://x.it/note", "pagina": "https://x.it/note", "esito": "presente", "frase": "f", "dubbie": []}}
    testo = licenses.render_clauses(rows, state)
    assert "- Presente: 0" in testo and "- Autorizzate: 1" in testo
    assert "Brusaporto (BG)" in testo.split("## Autorizzate")[1].split("## Non verificabile")[0]


@pytest.mark.parametrize("nome, attesa", [("brusaporto", ""), ("altro", "https://x.it/a.jpg")])
def test_immagini_non_pubblicate_se_l_autorizzazione_non_le_comprende(monkeypatch, nome, attesa):
    for f in ("locate", "enrich", "use_italian_name", "clean_texts", "place_of", "fallback_place"):
        monkeypatch.setattr(run, f, lambda *a: None)
    monkeypatch.setattr(run, "NO_IMAGES", {"brusaporto"})  # non dipende dal registro reale
    source = type("F", (), {"name": nome, "region": "Lombardia"})()
    ev = {"title": "t", "lat": 45.0, "lng": 9.0, "startTime": 1, "endTime": 2, "imageUrl": "https://x.it/a.jpg"}
    run.finish_event(ev, source, None)
    assert ev["imageUrl"] == attesa


def test_il_registro_reale_e_valido():
    comuni = {r["codice_istat"]: r["comune"] for r in read_rows()}
    registro = read_authorizations()
    assert "016042" in registro
    for istat, a in registro.items():
        assert comuni[istat] == a["comune"]
        assert a["licenza"] in ("CC0", "CC-BY-4.0", "CC-BY-3.0") and a["canale"] and a["immagini"] in ("si", "no")
        date.fromisoformat(a["data"])
        assert a["immagini"] == "si" or slugify(a["comune"]) in run.NO_IMAGES
