"""Fetcher: si richiedono solo indirizzi pubblici, a ogni passo dei rimandi. Nessuna rete né DNS."""

import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import fetch  # noqa: E402

RISOLVI = fetch.resolve  # quella vera: nei test conftest.py la sostituisce
NOMI = {"fonte.example": ["93.184.216.34"], "misto.example": ["93.184.216.34", "192.168.1.1"], "ignoto.example": []}


def richieste(destinazione: str, monkeypatch) -> list[str]:
    monkeypatch.setattr(fetch, "resolve", lambda host: NOMI.get(host, [host]))
    viste = []

    def handler(req):
        viste.append(str(req.url))
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        if req.url.path == "/eventi":
            return httpx.Response(302, headers={"location": destinazione})
        return httpx.Response(200, text="ok")

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        fetch.Fetcher(client, min_interval=0, backoff=0).get("https://fonte.example/eventi")
    return viste


@pytest.mark.parametrize("destinazione", [
    "http://192.168.1.1/a", "http://10.0.0.1/a", "http://127.0.0.1/a", "http://169.254.169.254/a", "http://100.64.0.1/a",
    "http://[::1]/a", "http://[fe80::1]/a", "http://[::ffff:127.0.0.1]/a", "http://misto.example/a",
])
def test_un_rimando_a_un_indirizzo_non_pubblico_non_si_richiede(destinazione, monkeypatch):
    with pytest.raises(fetch.NonPublicAddress):
        richieste(destinazione, monkeypatch)


@pytest.mark.parametrize("destinazione", ["http://93.184.216.34/a", "https://ignoto.example/a"])
def test_indirizzi_pubblici_e_nomi_non_risolti_come_prima(destinazione, monkeypatch):
    assert richieste(destinazione, monkeypatch)[-1] == destinazione


def test_l_errore_e_http_ma_non_di_trasporto():
    assert issubclass(fetch.NonPublicAddress, httpx.HTTPError)  # la fonte risulta in errore, non vuota
    assert not issubclass(fetch.NonPublicAddress, httpx.TransportError)  # niente ritentativi né parcheggio dell'host


def test_resolve_su_un_indirizzo_letterale():
    assert RISOLVI("127.0.0.1") == ["127.0.0.1"]
