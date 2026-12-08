"""collect(): deduplica tra fonti, sessioni, eventi senza coordinate, forma di stats (#26, test di caratterizzazione)."""

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import httpx

sys.path.insert(0, str(Path(__file__).parents[1]))
from mapping import ROME  # noqa: E402

import run  # noqa: E402

NOW = datetime(2026, 11, 3, tzinfo=ROME)
START = int(datetime(2026, 11, 10, 21, 0, tzinfo=ROME).timestamp() * 1000)
HOUR = 3_600_000
PLACE = {"city": "Modena", "citySlug": "modena", "province": "MO", "region": "Emilia-Romagna"}


def evento(title="Concerto in piazza", start=START, url="https://a.it/e/1", ticket="", lat=44.6471):
    return {"title": title, "shortDescription": "", "category": "music", "priceType": "free", "startTime": start,
            "endTime": start + 2 * HOUR, "venueName": "Piazza Grande", "address": "", "lat": lat, "lng": 10.9252,
            "imageUrl": "", "ticketUrl": ticket, "tags": [], "source": "scraper", "sourceUrl": url,
            "approxLocation": False, "_geocode": [], "_place": dict(PLACE), "id": url[-4:]}


class Fonte:
    """Fonte finta: restituisce una copia degli eventi dati."""
    region, city, province, viewbox = "Emilia-Romagna", "Modena", "MO", None

    def __init__(self, base, eventi, regional=False, sessions=False):
        self.base, self.eventi, self.regional, self.sessions = base, eventi, regional, sessions

    def events(self, client, now, horizon):
        return [dict(e, _place=dict(PLACE), _geocode=[]) for e in self.eventi]


class SenzaLuogo:
    """Geocoder che non trova nulla."""
    def lookup(self, *a, **kw):
        return None


def esegui(monkeypatch, sources, geocoder=None):
    monkeypatch.setattr(run, "SOURCES", sources)
    monkeypatch.setattr(run.time, "sleep", lambda s: None)
    stats: dict = {}
    out = run.collect(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
                      geocoder or SimpleNamespace(), list(sources), NOW, 60, stats)
    return out, stats


def test_helper_delle_caratteristiche_facoltative_delle_fonti():
    """is_regional/has_sessions/is_from_file: False per chi non dichiara l'attributo (finti dei test, adapter dei comuni)."""
    from adapters import has_sessions, is_from_file, is_regional
    assert not (is_regional(object()) or has_sessions(object()) or is_from_file(object()))
    assert is_regional(Fonte("x", [], regional=True)) and has_sessions(Fonte("x", [], sessions=True))
    assert is_from_file(SimpleNamespace(from_file=True)) and not is_regional(SimpleNamespace(from_file=True))


def test_parkable_host_solo_i_siti_dei_comuni():
    assert run.parkable_host(Fonte("https://www.comune.modena.it", [])) == "www.comune.modena.it"
    assert run.parkable_host(Fonte("https://odh.it", [], regional=True)) is None
    assert run.parkable_host(SimpleNamespace(base="https://www.comune.x.it", from_file=True)) is None


def _host(kind="", error=None):
    return run.Got([], error, 0.0, 0, kind)


def test_update_host_una_risposta_azzera_la_scala():
    st = {"h.it": {"fails": 2, "last": "2026-11-02", "reason": "x"}}
    run.update_host(st, "h.it", _host(), NOW.date(), late=False)
    assert st == {}


def test_update_host_la_connessione_fallita_fa_avanzare_la_scala_ma_non_nel_giro_finale():
    st: dict = {}
    run.update_host(st, "h.it", _host("connect", "timeout"), NOW.date(), late=False)
    assert st["h.it"]["fails"] == 1
    run.update_host(st, "h.it", _host("connect", "timeout"), NOW.date(), late=True)
    assert st["h.it"]["fails"] == 1


def test_update_host_errori_non_di_connessione_e_fonti_saltate_non_cambiano_nulla():
    st = {"h.it": {"fails": 1, "last": "2026-11-02", "reason": "x"}}
    before = {h: dict(v) for h, v in st.items()}
    for got in (_host("", "pagina anomala"), _host("budget", "saltata"), _host("parked", "attesa"), _host("cluster", "subnet giù")):
        run.update_host(st, "h.it", got, NOW.date(), late=False)
    assert st == before


def _ev(url, start=START, ticket=""):
    return {"title": "Concerto in piazza", "startTime": start, "citySlug": "modena", "ticketUrl": ticket, "sourceUrl": url}


def _merge(monkeypatch, fonti, passi):
    """passi: [(nome, evento)] nell'ordine; restituisce (events, stats) dopo le chiamate a keep_or_merge."""
    monkeypatch.setattr(run, "SOURCES", fonti)
    events: dict = {}
    owner: dict = {}
    stats = {n: {"events": 0, "duplicates": 0} for n in fonti}
    for nome, ev in passi:
        run.keep_or_merge(events, owner, stats, nome, fonti[nome], ev)
    return events, stats


def test_keep_or_merge_tra_fonti_dello_stesso_tipo_resta_la_prima(monkeypatch):
    fonti = {"a": Fonte("https://www.comune.a.it", []), "b": Fonte("https://www.comune.b.it", [])}
    events, stats = _merge(monkeypatch, fonti, [("a", _ev("a")), ("b", _ev("b"))])
    assert [e["sourceUrl"] for e in events.values()] == ["a"]
    assert stats == {"a": {"events": 1, "duplicates": 0}, "b": {"events": 0, "duplicates": 1}}


def test_keep_or_merge_il_comune_prende_il_posto_della_regionale_e_i_conti_si_spostano(monkeypatch):
    fonti = {"reg": Fonte("https://odh.it", [], regional=True), "com": Fonte("https://www.comune.modena.it", [])}
    events, stats = _merge(monkeypatch, fonti, [("reg", _ev("reg", ticket="https://t.it/buy")), ("com", _ev("com"))])
    assert [e["sourceUrl"] for e in events.values()] == ["com"]
    assert list(events.values())[0]["ticketUrl"] == "https://t.it/buy"  # il vincitore senza biglietti prende il link
    assert stats == {"reg": {"events": 0, "duplicates": 1}, "com": {"events": 1, "duplicates": 0}}


def test_keep_or_merge_sessioni_a_orari_diversi_della_stessa_fonte_sono_due_eventi(monkeypatch):
    fonti = {"tm": Fonte("https://app.ticketmaster.com", [], regional=True, sessions=True)}
    events, stats = _merge(monkeypatch, fonti, [("tm", _ev("1")), ("tm", _ev("2", start=START + HOUR)), ("tm", _ev("3"))])
    assert sorted(e["sourceUrl"] for e in events.values()) == ["1", "2"]  # il terzo ha l'orario del primo: doppione
    assert stats["tm"] == {"events": 2, "duplicates": 1}


def test_finish_event_senza_coordinate_si_scarta():
    assert run.finish_event(evento(lat=None), Fonte("https://www.comune.x.it", []), SenzaLuogo()) is None


def test_finish_event_completa_l_evento_e_conta_le_immagini_http():
    ev = evento()
    ev["imageUrl"] = "http://a.it/i.jpg"
    assert run.finish_event(ev, Fonte("https://www.comune.x.it", []), SimpleNamespace()) == 1
    assert ev["imageUrl"] == "https://a.it/i.jpg"
    assert ev["importRegion"] == "emilia-romagna" and len(ev["contentHash"]) == 64 and "_place" not in ev


def test_la_forma_di_stats_per_fonte(monkeypatch):
    out, stats = esegui(monkeypatch, {"modena": Fonte("https://www.comune.modena.it", [evento()])})
    assert len(out) == 1
    assert stats["modena"] == {"events": 1, "skipped": 0, "excluded": 0, "duplicates": 0, "error": None,
                               "seconds": stats["modena"]["seconds"], "requests": 0}


def test_il_comune_batte_la_fonte_regionale_qualunque_sia_l_ordine(monkeypatch):
    for ordine in (("reg", "com"), ("com", "reg")):
        fonti = {"reg": Fonte("https://odh.it", [evento(url="https://odh.it/e/1")], regional=True),
                 "com": Fonte("https://www.comune.modena.it", [evento(url="https://www.comune.modena.it/e/1")])}
        out, stats = esegui(monkeypatch, {k: fonti[k] for k in ordine})
        assert [e["sourceUrl"] for e in out] == ["https://www.comune.modena.it/e/1"]
        assert (stats["com"]["events"], stats["com"]["duplicates"]) == (1, 0)
        assert (stats["reg"]["events"], stats["reg"]["duplicates"]) == (0, 1)


def test_due_fonti_comunali_stesso_evento_resta_la_prima(monkeypatch):
    out, stats = esegui(monkeypatch, {"a": Fonte("https://www.comune.a.it", [evento(url="https://a.it/e/1")]),
                                      "b": Fonte("https://www.comune.b.it", [evento(url="https://b.it/e/1")])})
    assert [e["sourceUrl"] for e in out] == ["https://a.it/e/1"]
    assert stats["a"]["events"] == 1 and stats["b"]["duplicates"] == 1


def test_il_vincitore_senza_biglietti_prende_il_link_dell_altra_fonte(monkeypatch):
    fonti = {"com": Fonte("https://www.comune.modena.it", [evento(url="https://www.comune.modena.it/e/1")]),
             "tm": Fonte("https://app.ticketmaster.com", [evento(url="https://tm.it/e/1", ticket="https://tm.it/buy")], regional=True)}
    out, _ = esegui(monkeypatch, fonti)
    assert out[0]["ticketUrl"] == "https://tm.it/buy"
    senza, _ = esegui(monkeypatch, {"com": fonti["com"]})
    assert senza[0]["contentHash"] != out[0]["contentHash"]  # il link entra nell'hash: il documento si riscrive


def test_sessioni_della_stessa_fonte_non_sono_doppioni(monkeypatch):
    sera = evento(url="https://tm.it/e/1")
    notte = evento(url="https://tm.it/e/2", start=START + HOUR)
    out, stats = esegui(monkeypatch, {"tm": Fonte("https://app.ticketmaster.com", [sera, notte], regional=True, sessions=True)})
    assert len(out) == 2 and stats["tm"]["events"] == 2 and stats["tm"]["duplicates"] == 0


def test_senza_il_flag_sessions_due_orari_dello_stesso_giorno_sono_un_doppione(monkeypatch):
    sera = evento(url="https://x.it/e/1")
    notte = evento(url="https://x.it/e/2", start=START + HOUR)
    out, stats = esegui(monkeypatch, {"x": Fonte("https://www.comune.x.it", [sera, notte])})
    assert len(out) == 1 and stats["x"]["duplicates"] == 1


class Rotta(Fonte):
    """Fonte che solleva un'eccezione non di rete (un bug o una pagina anomala)."""
    def events(self, client, now, horizon):
        raise RuntimeError("boom")


def test_eccezione_imprevista_in_una_fonte_non_ferma_le_altre(monkeypatch):
    out, stats = esegui(monkeypatch, {"rotta": Rotta("https://www.comune.r.it", []),
                                      "ok": Fonte("https://www.comune.ok.it", [evento()])})
    assert [e["sourceUrl"] for e in out] == ["https://a.it/e/1"]
    assert "boom" in stats["rotta"]["error"] and stats["rotta"]["events"] == 0
    assert stats["ok"]["error"] is None and stats["ok"]["events"] == 1
    assert not any(stats["rotta"].get(k) for k in ("connect", "parked", "budget"))


def test_evento_senza_coordinate_e_senza_luogo_si_scarta(monkeypatch):
    out, stats = esegui(monkeypatch, {"x": Fonte("https://www.comune.x.it", [evento(lat=None)])}, SenzaLuogo())
    assert out == [] and stats["x"]["skipped"] == 1 and stats["x"]["events"] == 0


def test_ogni_evento_tenuto_ha_geohash_hash_e_regione_di_import(monkeypatch):
    out, _ = esegui(monkeypatch, {"x": Fonte("https://www.comune.x.it", [evento()])})
    e = out[0]
    assert len(e["geohash"]) == 10 and len(e["contentHash"]) == 64 and e["importRegion"] == "emilia-romagna"
    assert "_place" not in e and "_geocode" not in e
