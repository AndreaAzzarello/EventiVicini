"""Adapter HTML Design Comuni: fixture reali (tests/fixtures/html/<comune>/), nessuna rete."""

import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from adapters.design_comuni_html import (DesignComuniHtmlAdapter, next_weekday, parse_dates, parse_detail, parse_list,  # noqa: E402
                                         span)
from mapping import ROME  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "html"
adapter = DesignComuniHtmlAdapter("x", "https://x.it", "X", "BO", "Emilia-Romagna")


def event(slug: str, n: int, today: str) -> dict:
    index = (FIX / "INDEX.md").read_text(encoding="utf-8")
    row = next(line for line in index.splitlines() if line.startswith(f"| {slug} "))
    url = row.split("|")[3].split(" ; ")[n - 1].strip()
    page = (FIX / slug / f"dettaglio-{n}.html").read_text(encoding="utf-8")
    ev = adapter.event_from_page(page, url, datetime.fromisoformat(today).replace(tzinfo=ROME), 365)
    assert ev is not None
    ev["start"] = datetime.fromtimestamp(ev["startTime"] / 1000, ROME).strftime("%Y-%m-%d %H:%M")
    ev["end"] = datetime.fromtimestamp(ev["endTime"] / 1000, ROME).strftime("%Y-%m-%d %H:%M")
    return ev


# (comune, dettaglio, "oggi", titolo, inizio, fine, luogo, indirizzo, prezzo, categoria)
CASES = [
    ("sarsina", 1, "2026-10-20", "Ludi Plautini Sarsinates VIII – 24 ottobre 2026", "2026-10-24 10:15",
     "2026-10-24 18:00", "Teatro Silvio Pellico", "Largo Alcide De Gasperi, 1", "unknown", "culture"),
    ("mercato-saraceno", 1, "2026-10-20", None, "2026-10-23 21:00", "2026-10-23 23:30", "Palazzo Dolcini",
     "Viale Giacomo Matteotti, 2", "free", "culture"),
    ("verghereto", 1, "2025-10-01", None, "2025-10-12 09:00", "2025-10-19 23:00", "Comune di Verghereto",
     "Via Caduti d'Ungheria 11", "free", "food"),
    ("montiano", 1, "2025-09-10", "Sagra del cicciolo", "2025-09-18 19:00", "2025-09-21 23:00", "", "X", "free", "food"),
    ("bagno-di-romagna", 1, "2025-04-20", None, "2025-04-26 20:45", "2025-04-27 09:30", "", "X", "low", "other"),
    ("casina", 1, "2026-06-01", None, "2026-06-09 20:30", "2026-06-09 23:00", "Casa Cantoniera", "via Roma 13, Casina",
     "free", "culture"),
    ("medicina", 2, "2026-10-27", "Pensare Francesco. Storia, memoria e uso politico", "2026-10-27 20:45",
     "2026-10-27 22:00", "Sala del Consiglio", "Via Libertà, 103", "free", "culture"),
    ("pavullo-nel-frignano", 1, "2026-10-27", "Salone dell’Orientamento 2026", "2026-11-07 15:00",
     "2026-11-07 17:00", "Sala Consiliare del Comune di Pavullo", "X", "free", "other"),
    ("granarolo-dell-emilia", 1, "2026-10-20", "La Scuola di Pozioni: un laboratorio di Halloween alla biblioteca Rodari",
     "2026-10-31 00:00", "2026-10-31 23:59", "", "X", "free", "culture"),
    # Municipium (Maggioli): più <h1>, id sulle àncore, "Inizio evento"/"Fine evento" su due giorni
    ("riccione", 1, "2026-10-27", "Il Parco delle zucche: la magia dell'autunno a Villa Lodi Fé", "2026-10-24 10:00",
     "2026-11-01 19:00", "Villa Lodi Fè", "Viale delle Magnolie, 2", "low", "other"),
]


@pytest.mark.parametrize("slug,n,today,title,start,end,venue,address,price,category", CASES)
def test_evento_da_fixture(slug, n, today, title, start, end, venue, address, price, category):
    ev = event(slug, n, today)
    assert (ev["start"], ev["end"]) == (start, end)
    assert (ev["venueName"], ev["address"], ev["priceType"], ev["category"]) == (venue, address, price, category)
    if title:
        assert ev["title"] == title
    assert ev["title"] and ev["source"] == "scraper" and ev["lat"] is None and ev["_geocode"] is not None
    assert ev["sourceUrl"].startswith("https://") and len(ev["id"]) == 20


def test_immagine_e_url_canonico():
    ev = event("sarsina", 1, "2026-10-20")
    assert ev["imageUrl"].endswith("Immagine-2026-10-14-112856.png")  # non l'icona og:image del tema
    assert ev["sourceUrl"].endswith("/ludi-plautini-sarsinates-viii-sarsina-24-ottobre-2026/")


@pytest.mark.parametrize("first,last,today,start,end", [
    (("15", "dic"), ("05", "gen"), "2027-01-01", "2026-12-15", "2027-01-05"),  # a cavallo d'anno (Piacenza, 01/01/2027)
    (("01", "mar"), ("30", "giu"), "2026-06-01", "2026-03-01", "2026-06-30"),  # iniziato da più di 60 giorni
    (("15", "dic"), ("05", "gen"), "2026-12-20", "2026-12-15", "2027-01-05"),
    (("05", "dic"), ("07", "nov"), "2026-11-20", "2026-12-05", "2026-12-05"),  # fine sbagliata, deve ancora iniziare
])
def test_inizio_e_fine_senza_anno(first, last, today, start, end):
    points = "".join(
        f'<div class="point-list"><span class="point-date">{d}</span><span class="point-month">{m}</span>'
        f'<div class="point-list-content">{hour} - {label} evento</div></div>'
        for (d, m), hour, label in ((first, "09:00", "Inizio"), (last, "18:00", "Fine")))
    page = f'<main><h1>Mostra</h1><div id="date-e-orari">{points}</div></main>'
    ev = adapter.event_from_page(page, "https://x.it/eventi/mostra", datetime.fromisoformat(today).replace(tzinfo=ROME), 60)
    assert ev is not None
    assert [str(datetime.fromtimestamp(ev[k] / 1000, ROME).date()) for k in ("startTime", "endTime")] == [start, end]


def _punti(first, last, extra=""):
    points = "".join(
        f'<div class="point-list"><span class="point-date">{d}</span><span class="point-month">{m}</span>'
        f'<div class="point-list-content">{hour} - {label} evento</div></div>'
        for (d, m), hour, label in ((first, "09:00", "Inizio"), (last, "18:00", "Fine")))
    return f'<main><h1>Mostra</h1><div id="date-e-orari">{points}</div>{extra}</main>'


def test_giorno_di_chiusura_non_e_un_giorno_di_svolgimento():
    """Piacenza, "Le carte piacentine": la mostra restava solo lunedì 4 gennaio."""
    chiusa = '<div id="cos-e"><p>Chiusa tutti i lunedì (tranne il 4 gennaio) e il 25 dicembre</p></div>'
    ev = adapter.event_from_page(_punti(("12", "dic"), ("17", "gen"), chiusa), "https://x.it/eventi/mostra",
                                 datetime(2027, 1, 1, tzinfo=ROME), 60)
    assert [str(datetime.fromtimestamp(ev[k] / 1000, ROME).date()) for k in ("startTime", "endTime")] == ["2026-12-12", "2027-01-17"]


@pytest.mark.parametrize("text", ["Chiusa tutti i lunedì", "Giorno di chiusura: ogni lunedì", "Aperta tranne tutti i lunedì",
                                  "Chiusa tutti i lunedì e tutti i martedì", "Tutti i lunedì chiuso"])
def test_chiusura_non_e_ricorrenza(text):
    assert next_weekday(text, date(2026, 9, 1), date(2026, 12, 31), T) is None


@pytest.mark.parametrize("text", ["tutti i lunedì", "Ogni sabato (chiuso ad agosto)", "Ogni sabato – chiuso a Natale",
                                  "Tutti i sabati chiusura ore 19", "Chiusa a Natale e aperta tutti i sabati",
                                  "Chiusa tutti i lunedì. Visite ogni sabato"])
def test_ricorrenza_vera_resta(text):
    assert next_weekday(text, date(2026, 9, 1), date(2026, 12, 31), T) is not None


@pytest.mark.parametrize("first,last,today,end", [
    (("15", "dic"), ("05", "gen"), date(2027, 1, 6), date(2027, 1, 5)),
    (("10", "dic"), ("31", "dic"), date(2027, 1, 6), date(2026, 12, 31)),
    (("01", "ott"), ("05", "gen"), date(2027, 1, 6), date(2027, 1, 5)),
    (("01", "mar"), ("30", "giu"), date(2027, 7, 5), date(2027, 6, 30)),
])
def test_evento_senza_anno_finito_resta_nel_passato(first, last, today, end):
    assert parse_detail(_punti(first, last), "https://x.it/eventi/mostra", today)["end"].date() == end


def test_dal_al_senza_anno_a_cavallo_danno():
    page = "<main><h1>Mostra</h1><small>Dal</small><h4>15 dicembre</h4><small>Al</small><h4>5 gennaio</h4></main>"
    d = parse_detail(page, "https://x.it/eventi/mostra", date(2027, 1, 1))
    assert (d["start"].date(), d["end"].date()) == (date(2026, 12, 15), date(2027, 1, 5))


def test_evento_finito_o_oltre_orizzonte_scartato():
    page = (FIX / "sarsina" / "dettaglio-1.html").read_text(encoding="utf-8")
    url = "https://x.it/eventi/ludi/"
    assert adapter.event_from_page(page, url, datetime(2026, 10, 30, tzinfo=ROME), 60) is None  # finito
    assert adapter.event_from_page(page, url, datetime(2026, 5, 1, tzinfo=ROME), 60) is None  # troppo lontano


def test_lista_sarsina_e_paginazione():
    page = (FIX / "sarsina" / "lista.html").read_text(encoding="utf-8")
    links, nxt = parse_list(page, "https://www.comune.sarsina.fc.it/vivere-il-comune/eventi/", date(2025, 1, 1))
    assert len(links) == 3 and all("/vivere-il-comune/eventi/" in u for u in links) and nxt is None
    # una card già finita non porta a scaricare il dettaglio
    later, _ = parse_list(page, "https://www.comune.sarsina.fc.it/vivere-il-comune/eventi/", date(2026, 12, 1))
    assert later == []


def test_lista_senza_link_a_categorie():
    page = (FIX / "granarolo-dell-emilia" / "lista.html").read_text(encoding="utf-8")
    links, _ = parse_list(page, "https://www.comune.granarolo-dellemilia.bo.it/it-it/vivere-il-comune/eventi",
                          date(2026, 10, 20))
    assert len(links) == 4 and not any("?c=" in u or u.endswith(("/storico", "/eventi-principali")) for u in links)


T = date(2026, 10, 27)


@pytest.mark.parametrize("text,expected", [
    ("dal 3 al 5 novembre 2026", (date(2026, 11, 3), date(2026, 11, 5))),
    ("dal 28 ottobre al 2 novembre 2026", (date(2026, 10, 28), date(2026, 11, 2))),
    ("Sabato 24 Ottobre 2026 ore 21:00", (date(2026, 10, 24), date(2026, 10, 24))),
    ("24/10/26", (date(2026, 10, 24), date(2026, 10, 24))),
    ("il 3 novembre", (date(2026, 11, 3), date(2026, 11, 3))),
    ("il 15 gennaio", (date(2027, 1, 15), date(2027, 1, 15))),  # senza anno, a fine anno: il prossimo
    ("nessuna data", None),
])
def test_parse_dates(text, expected):
    assert parse_dates(text, T) == expected


def test_tutti_i_sabati():
    # 27/10/2026 è un martedì: il prossimo sabato è il 31
    assert next_weekday("Ogni sabato dalle 9 alle 12", date(2026, 9, 1), date(2026, 12, 31), T) == date(2026, 10, 31)
    assert next_weekday("tutti i sabati", date(2026, 9, 1), date(2026, 10, 28), T) is None  # finito il periodo
    assert next_weekday("domani", date(2026, 9, 1), date(2026, 12, 31), T) is None


def test_span_orari():
    d = date(2026, 11, 3)
    from datetime import time
    assert span(d, d, []) == (datetime(2026, 11, 3, 0, 0, tzinfo=ROME), datetime(2026, 11, 3, 23, 59, tzinfo=ROME))
    assert span(d, d, [time(21, 0)])[1] == datetime(2026, 11, 3, 23, 0, tzinfo=ROME)  # un solo orario: +2 ore
    assert span(d, d, [time(21, 0), time(22, 30)])[1] == datetime(2026, 11, 3, 22, 30, tzinfo=ROME)


def test_robots_non_raggiungibile_o_lista_assente_e_un_errore_non_zero_eventi():
    import httpx

    from fetch import Fetcher

    def client(robots_status: int, list_status: int) -> httpx.Client:
        def handler(req: httpx.Request) -> httpx.Response:
            if req.url.path == "/robots.txt":
                return httpx.Response(robots_status, text="User-agent: *\nAllow: /")
            return httpx.Response(list_status, text="<html></html>")
        return httpx.Client(transport=httpx.MockTransport(handler))

    now = datetime(2026, 10, 27, tzinfo=ROME)
    for robots, lista in [(503, 200), (200, 404)]:
        a = DesignComuniHtmlAdapter("x", "https://x.it", "X", "BO", "Emilia-Romagna", None, "https://x.it/eventi/",
                                    fetcher=Fetcher(client(robots, lista), min_interval=0, backoff=0))
        with pytest.raises(httpx.HTTPError):
            list(a.events(None, now, 60))
    # lista raggiungibile ma senza eventi: zero eventi, nessun errore
    ok = DesignComuniHtmlAdapter("x", "https://x.it", "X", "BO", "Emilia-Romagna", None, "https://x.it/eventi/",
                                 fetcher=Fetcher(client(200, 200), min_interval=0, backoff=0))
    assert list(ok.events(None, now, 60)) == []


def test_mostra_lunga_importata_e_long_running():
    from mapping import is_long_running

    ev = event("riccione", 2, "2026-10-27")  # Mostra "Vissi d'arte": dal 18 ottobre al 15 novembre
    assert ev["title"].startswith("Mostra") and (ev["start"], ev["end"]) == ("2026-10-18 09:00", "2026-11-15 19:00")
    assert is_long_running(ev)


def test_giorni_inesistenti_nel_testo_libero_non_fanno_cadere_la_fonte():
    from datetime import date

    from adapters.design_comuni_html import parse_dates

    today = date(2026, 10, 28)
    assert parse_dates("0 gennaio", today) is None and parse_dates("31 aprile 2027", today) is None and parse_dates("30/02/2027", today) is None
    assert parse_dates("dal 31 giugno al 2 luglio 2027", today) is None
    assert parse_dates("31 aprile e poi 3 novembre 2026", today) == (date(2026, 11, 3), date(2026, 11, 3))


def test_lista_senza_link_scrive_una_riga_di_diagnosi(caplog):
    """Molise 27 e 28/11: lista vuota a intermittenza. La riga dice se la pagina viene dalla rete o dalla cache, quanto pesa,
    che titolo ha e quante card contiene, così si distingue «nessun evento» da una pagina di manutenzione."""
    import logging

    import httpx

    from adapters.design_comuni_html import describe_page
    from fetch import Fetcher

    assert describe_page("<html><title> Eventi – Comune </title><article>a</article></html>") .startswith("dalla rete, ")
    assert "titolo «Eventi – Comune», 1 card" in describe_page("<html><title> Eventi – Comune </title><article>a</article></html>")
    assert describe_page("<html></html>", cached=True).startswith("da cache, ") and "titolo «», 0 card" in describe_page("<html></html>")

    # 22/12: Lanuvio e Nettuno con la view eventi vuota (solo card di navigazione); Colleferro vuota davvero
    nav = '<article class="it-card"><h3><a href="/tipi-di-evento/commemorazione">Commemorazione</a></h3></article>'
    colleferro = ('<html><title>Eventi | Comune di Colleferro</title><div class="container py-5 view-empty"><p></p></div>'
                  + nav + nav.replace("commemorazione", "convegno") + "</html>")
    url = "https://www.comune.colleferro.rm.it/vivere-il-comune/eventi"
    assert "titolo «Eventi | Comune di Colleferro», 2 card, 0 con link a evento" in describe_page(colleferro, url=url)
    lanuvio = ('<html><title>Eventi | Comune di Lanuvio</title><article class="it-card it-card-image"><h2><a href="/vivere-il-comune/eventi/'
               'lanuvio-natale-2026">Lanuvio Natale 2026</a></h2><p class="it-card-subtitle">1 dicembre 2026</p>'
               '<a href="/tipi-di-evento/evento-religioso">Evento religioso</a></article>' + nav + "</html>")
    assert describe_page(lanuvio, url="https://www.comune.lanuvio.rm.it/vivere-il-comune/eventi").endswith("2 card, 1 con link a evento")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, text="<html><head><title>Sito in manutenzione</title></head></html>")

    a = DesignComuniHtmlAdapter("x", "https://x.it", "X", "BO", "Emilia-Romagna", None, "https://x.it/eventi/",
                                fetcher=Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), min_interval=0, backoff=0))
    with caplog.at_level(logging.INFO):
        assert list(a.events(None, datetime(2026, 10, 27, tzinfo=ROME), 60)) == []
    assert any("lista senza link a eventi: dalla rete" in r.message and "Sito in manutenzione" in r.message and "0 card" in r.message
               for r in caplog.records)


def test_pagina_anti_bot_e_un_errore_non_zero_eventi():
    """Marche 13, 17 e 21/12: la pagina «One moment, please...» non è «ok, 0 eventi»: la fonte risulta in errore (saltata, eventi conservati)."""
    import httpx

    from fetch import Fetcher

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, text="<html><head><title>One moment, please...</title></head></html>")

    a = DesignComuniHtmlAdapter("x", "https://x.it", "X", "MC", "Marche", None, "https://x.it/eventi/",
                                fetcher=Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), min_interval=0, backoff=0))
    with pytest.raises(httpx.HTTPError, match="anti-bot"):
        list(a.events(None, datetime(2026, 12, 21, tzinfo=ROME), 60))


def _lista_vuota(memo, ends):
    """Adapter con lista senza link a eventi (view vuota) e memo con dettagli di fine `ends` (ms) sull'host."""
    import httpx

    from fetch import Fetcher

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, text="<html><head><title>Eventi | Comune di X</title></head><body><p></p></body></html>")

    if memo is not None:
        for i, end in enumerate(ends):
            memo.record(f"https://x.it/vivere-il-comune/eventi/e{i}", end, date(2026, 12, 22))
    return DesignComuniHtmlAdapter("x", "https://x.it", "X", "RM", "Lazio", None, "https://x.it/vivere-il-comune/eventi",
                                   fetcher=Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), min_interval=0, backoff=0),
                                   memo=memo)


NOW_LV = datetime(2026, 12, 22, 12, tzinfo=ROME)
FUT = int(datetime(2026, 12, 30, tzinfo=ROME).timestamp() * 1000)
PAST = int(datetime(2026, 12, 1, tzinfo=ROME).timestamp() * 1000)


def test_lista_vuota_con_tre_eventi_noti_non_finiti_e_un_errore():
    import httpx

    from detailmemo import DetailMemo

    a = _lista_vuota(DetailMemo(None), [FUT, FUT, FUT])
    with pytest.raises(httpx.HTTPError, match="lista vuota ma 3 eventi noti non ancora finiti"):
        list(a.events(None, NOW_LV, 60))


@pytest.mark.parametrize("ends", [[FUT, PAST, PAST], [PAST, PAST, PAST], []])
def test_lista_vuota_sotto_soglia_resta_zero_eventi(ends):
    from detailmemo import DetailMemo

    assert list(_lista_vuota(DetailMemo(None), ends).events(None, NOW_LV, 60)) == []  # Colleferro


def test_lista_vuota_senza_memo_invariata(monkeypatch):
    import detailmemo

    monkeypatch.setattr(detailmemo, "shared", lambda cache_dir: None)  # nessuna memoria su disco
    assert list(_lista_vuota(None, []).events(None, NOW_LV, 60)) == []
