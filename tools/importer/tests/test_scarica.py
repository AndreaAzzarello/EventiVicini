"""scarica.py: un file per fonte con eventi grezzi, errori isolati, elenco del Mac coerente col registro."""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import detailmemo  # noqa: E402
import run  # noqa: E402
import scarica  # noqa: E402
from adapters import SOURCES  # noqa: E402

NOW = datetime(2026, 11, 12, 5, 0, tzinfo=timezone.utc)


def src(events=None, exc=None, regional=False):
    def gen(client, now, horizon):
        if exc:
            raise exc
        yield from events or []
    return SimpleNamespace(base="https://www.comune.example.it", regional=regional, events=gen)


def client():
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))


def test_elenco_del_mac_ha_solo_fonti_attive_non_regionali_e_senza_doppioni():
    names = scarica.read_list()
    assert names and len(names) == len(set(names))
    assert [n for n in names if n not in SOURCES] == []
    assert [n for n in names if getattr(SOURCES[n], "regional", False)] == []


def test_read_list_ignora_commenti_righe_vuote_e_doppioni(tmp_path):
    f = tmp_path / "l.txt"
    f.write_text("# titolo\n\nfondi  # nota\nrieti\nfondi\n", encoding="utf-8")
    assert scarica.read_list(f) == ["fondi", "rieti"]


def test_un_file_per_fonte_con_eventi_grezzi_e_ora(monkeypatch, tmp_path):
    ev = {"id": "e1", "title": "Sagra", "startTime": 1, "_geocode": ["Via Roma, X"], "_place": {"city": "X"}}
    monkeypatch.setattr(run, "SOURCES", {"x": src([ev])})
    res = scarica.download(["x"], tmp_path, client(), NOW, 60)
    assert res == {"x": {"events": 1, "error": None}}
    doc = json.loads((tmp_path / "x.json").read_text(encoding="utf-8"))
    assert doc["ok"] and doc["events"] == [ev] and doc["fetchedAt"] == NOW.isoformat() and doc["host"] == "www.comune.example.it"
    assert not list(tmp_path.glob("*.tmp"))


def test_errore_di_una_fonte_non_ferma_le_altre_e_non_lascia_eventi(monkeypatch, tmp_path):
    monkeypatch.setattr(run, "SOURCES", {"giu": src(exc=httpx.ConnectTimeout("timeout")), "bug": src(exc=ValueError("pagina strana")),
                                         "ok": src([{"id": "e"}])})
    res = scarica.download(["giu", "bug", "ok"], tmp_path, client(), NOW, 60)
    assert res["giu"]["error"] and res["bug"]["error"] and res["ok"] == {"events": 1, "error": None}
    bad = json.loads((tmp_path / "giu.json").read_text(encoding="utf-8"))
    assert bad["ok"] is False and bad["events"] == []


def test_nome_sconosciuto_o_regionale_non_si_scarica(monkeypatch, tmp_path):
    monkeypatch.setattr(run, "SOURCES", {"reg": src([{"id": "e"}], regional=True)})
    res = scarica.download(["reg", "boh"], tmp_path, client(), NOW, 60)
    assert all(r["error"] for r in res.values()) and not list(tmp_path.glob("*.json"))


def test_main_esce_1_solo_se_nessuna_fonte_riesce(monkeypatch, tmp_path):
    lst = tmp_path / "l.txt"
    lst.write_text("a\nb\n", encoding="utf-8")
    monkeypatch.setattr(run, "SOURCES", {"a": src(exc=httpx.ConnectTimeout("t")), "b": src([{"id": "e"}])})
    assert scarica.main(["--list", str(lst), "--out", str(tmp_path / "o")]) == 0
    monkeypatch.setattr(run, "SOURCES", {"a": src(exc=httpx.ConnectTimeout("t")), "b": src(exc=httpx.ConnectTimeout("t"))})
    assert scarica.main(["--list", str(lst), "--out", str(tmp_path / "o2")]) == 1
    assert not list((tmp_path / "o2").glob("*.json"))  # niente da caricare: l'import usa l'artifact di ieri
    run.httpfetch.DEFAULT_GATE = None


def test_fonte_bloccata_oltre_il_tetto_va_in_errore_e_le_altre_proseguono(monkeypatch, tmp_path):
    import time

    def slow(clt, now, horizon):
        for _ in range(3):
            time.sleep(0.02)
            clt.get("https://www.comune.example.it/")
            yield {"id": "x"}

    monkeypatch.setattr(run, "SOURCES", {"lenta": SimpleNamespace(base="https://www.comune.example.it", regional=False, events=slow),
                                         "ok": src([{"id": "e"}])})
    res = scarica.download(["lenta", "ok"], tmp_path, client(), NOW, 60, budget=0.01)
    assert "saltata" in res["lenta"]["error"] and res["ok"] == {"events": 1, "error": None}
    assert json.loads((tmp_path / "lenta.json").read_text(encoding="utf-8"))["events"] == []


def test_tetto_per_fonte_del_mac_e_di_3_minuti():
    assert scarica.SOURCE_BUDGET == 180


def test_report_con_esiti_scadenza_e_solo_il_tipo_degli_errori_imprevisti(monkeypatch, tmp_path):
    lst, rep = tmp_path / "l.txt", tmp_path / "r.json"
    lst.write_text("a\nb\n", encoding="utf-8")
    monkeypatch.setattr(run, "SOURCES", {"a": src(exc=PermissionError("/Users/x/segreto")), "b": src([{"id": "e"}])})
    assert scarica.main(["--list", str(lst), "--out", str(tmp_path / "o"), "--report", str(rep)]) == 0
    doc = json.loads(rep.read_text(encoding="utf-8"))
    assert doc["names"] == ["a", "b"] and doc["done"] and doc["deadline"] is False
    assert doc["results"]["a"]["crash"] == "PermissionError" and doc["results"]["b"] == {"events": 1, "error": None}
    monkeypatch.setattr(scarica, "DEADLINE", 0)
    assert scarica.main(["--list", str(lst), "--out", str(tmp_path / "o2"), "--report", str(rep)]) == 1
    assert json.loads(rep.read_text(encoding="utf-8"))["deadline"] is True
    run.httpfetch.DEFAULT_GATE = None


def test_report_resta_parziale_se_il_giro_si_interrompe(monkeypatch, tmp_path):
    lst, rep = tmp_path / "l.txt", tmp_path / "r.json"
    lst.write_text("a\nb\n", encoding="utf-8")
    monkeypatch.setattr(run, "SOURCES", {"a": src([{"id": "e"}]), "b": src(exc=KeyboardInterrupt())})
    with pytest.raises(KeyboardInterrupt):
        scarica.main(["--list", str(lst), "--out", str(tmp_path / "o"), "--report", str(rep)])
    doc = json.loads(rep.read_text(encoding="utf-8"))
    assert list(doc["results"]) == ["a"] and doc["done"] is False
    run.httpfetch.DEFAULT_GATE = None


def test_report_non_scrivibile_non_ferma_il_download(monkeypatch, tmp_path):
    lst = tmp_path / "l.txt"
    lst.write_text("a\n", encoding="utf-8")
    monkeypatch.setattr(run, "SOURCES", {"a": src([{"id": "e"}])})
    assert scarica.main(["--list", str(lst), "--out", str(tmp_path / "o"), "--report", str(tmp_path / "no" / "r.json")]) == 0
    assert (tmp_path / "o" / "a.json").exists()
    run.httpfetch.DEFAULT_GATE = None


def _doc(urls, ok=True, end=NOW.timestamp() * 1000 + 86_400_000):
    return {"ok": ok, "events": [{"sourceUrl": u, "startTime": end - 3600_000, "endTime": end} for u in urls]}


def _write(d, name, doc):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps(doc), encoding="utf-8")


def test_candidati_solo_eventi_non_finiti_spariti_da_una_fonte_riuscita_oggi_e_ieri(tmp_path):
    out, state = tmp_path / "out", tmp_path / "state"
    now_ms = int(NOW.timestamp() * 1000)
    _write(state, "a", _doc(["https://a/1", "https://a/2"]))
    _write(out, "a", _doc(["https://a/1"]))  # a/2 è sparito
    _write(state, "finito", _doc(["https://f/1"], end=now_ms - 1000))
    _write(out, "finito", _doc([]))  # sparito ma già finito: non serve controllarlo
    _write(state, "ko", _doc(["https://k/1"]))
    _write(out, "ko", _doc([], ok=False))  # fonte fallita oggi: non si sa cosa sia sparito
    _write(out, "nuova", _doc(["https://n/1"]))  # nessun riferimento di ieri
    cands, today = scarica.gone_candidates(state, out, ["a", "finito", "ko", "nuova"], now_ms)
    assert cands == ["https://a/2"] and today == {"https://a/1", "https://n/1"}


def test_esiti_certi_in_liveness_json_e_stato_aggiornato_solo_per_le_fonti_riuscite(tmp_path):
    out, state = tmp_path / "out", tmp_path / "state"
    _write(state, "a", _doc(["https://a.it/vivo", "https://a.it/via", "https://a.it/boh"]))
    _write(out, "a", _doc([]))
    _write(state, "ko", _doc(["https://k/1"]))
    _write(out, "ko", _doc([], ok=False))

    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return {"/vivo": httpx.Response(200, text="ok"), "/via": httpx.Response(404)}.get(req.url.path, httpx.Response(403))
    c = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    res = scarica.check_gone(out, state, ["a", "ko"], c, NOW)
    assert res == {"https://a.it/vivo": "online", "https://a.it/via": "gone"}  # 403 = dubbio: non si scrive
    written = json.loads((out / "_liveness.json").read_text(encoding="utf-8"))
    assert written["results"] == res and written["checkedAt"] == NOW.isoformat()
    scarica.save_state(out, state, ["a", "ko"])
    assert json.loads((state / "a.json").read_text(encoding="utf-8"))["events"] == []
    assert len(json.loads((state / "ko.json").read_text(encoding="utf-8"))["events"]) == 1  # il riferimento di ieri resta


def _day(tmp_path, n):
    return tmp_path / f"out{n}", tmp_path / "state"


def _site(vivo=(), via=()):
    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path in vivo:
            return httpx.Response(200, text="ok")
        return httpx.Response(404) if req.url.path in via else httpx.Response(403)
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_primo_giro_senza_stato_log_e_nessun_candidato(tmp_path, caplog):
    """#70 (ipotesi a): il 17/11 lo stato era vuoto, 0 candidati senza dirlo. Ora il log lo spiega."""
    import logging
    out, state = _day(tmp_path, 1)
    _write(out, "a", _doc(["https://a.it/1"]))
    with caplog.at_level(logging.INFO, logger="importer"):
        assert scarica.check_gone(out, state, ["a"], _site(), NOW) == {}
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "primo giro" in text and "0 candidati" in text
    assert json.loads((out / "_liveness.json").read_text(encoding="utf-8"))["results"] == {}


def test_sparito_resta_pendente_e_ottiene_il_secondo_verdetto_il_giorno_dopo(tmp_path, caplog):
    """Il giorno 2 l'URL non è più nel file del giorno 1: senza stato dei pendenti il secondo giro non avrebbe verdetto."""
    import logging
    from datetime import timedelta
    state = tmp_path / "state"
    d1, d2, d3 = tmp_path / "d1", tmp_path / "d2", tmp_path / "d3"
    _write(state, "a", _doc(["https://a.it/uno", "https://a.it/due"]))
    _write(d1, "a", _doc(["https://a.it/due"]))  # giorno 1: uno è sparito dalla lista
    with caplog.at_level(logging.INFO, logger="importer"):
        r1 = scarica.check_gone(d1, state, ["a"], _site(via=["/uno"]), NOW)
    assert r1 == {"https://a.it/uno": "gone"}
    assert "a: 1 pagine controllate (online 0, gone 1, dubbi 0)" in "\n".join(r.getMessage() for r in caplog.records)
    scarica.save_state(d1, state, ["a"])
    _write(d2, "a", _doc(["https://a.it/due"]))  # giorno 2: stesso elenco, «uno» non è nemmeno nel file di ieri
    r2 = scarica.check_gone(d2, state, ["a"], _site(via=["/uno"]), NOW + timedelta(days=1))
    assert r2 == {"https://a.it/uno": "gone"}  # 2° verdetto: è ancora candidato grazie ai pendenti
    scarica.save_state(d2, state, ["a"])
    _write(d3, "a", _doc(["https://a.it/due"]))
    assert scarica.check_gone(d3, state, ["a"], _site(via=["/uno"]), NOW + timedelta(days=2)) == {}  # 2 gone: uscito dai pendenti


def test_pendente_esce_se_ricompare_finisce_o_scade_e_un_dubbio_non_conta(tmp_path):
    now_ms = int(NOW.timestamp() * 1000)
    day = 86_400_000
    old = {"https://a.it/torna": {"source": "a", "endTime": now_ms + day, "since": now_ms - day, "gone": 0},
           "https://a.it/finito": {"source": "a", "endTime": now_ms - 1, "since": now_ms - day, "gone": 0},
           "https://a.it/vecchio": {"source": "a", "endTime": now_ms + day, "since": now_ms - 15 * day, "gone": 0},
           "https://a.it/boh": {"source": "a", "endTime": now_ms + day, "since": now_ms - day, "gone": 1},
           "https://k.it/giu": {"source": "k", "endTime": now_ms + day, "since": now_ms - day, "gone": 1}}
    checked = [("https://a.it/boh", "a", now_ms + day), ("https://a.it/nuovo", "a", now_ms + day)]
    new = scarica.next_pending(old, checked, {"https://a.it/boh": "unknown", "https://a.it/nuovo": "online"}, ["a", "k"],
                               {"https://a.it/torna"}, now_ms)
    assert set(new) == {"https://a.it/boh", "https://a.it/nuovo", "https://k.it/giu"}  # k fallita oggi: il pendente resta
    assert new["https://a.it/boh"]["gone"] == 1  # dubbio: né +1 né azzerato


def test_fonte_fallita_oggi_non_ricontrolla_i_pendenti(tmp_path):
    state, out = tmp_path / "state", tmp_path / "out"
    now_ms = int(NOW.timestamp() * 1000)
    _write(state, "a", _doc([]))
    _write(out, "a", _doc([], ok=False))
    pend = {"https://a.it/x": {"source": "a", "endTime": now_ms + 1000, "since": now_ms, "gone": 0}}
    assert scarica.gone_candidates(state, out, ["a"], now_ms, pend) == ([], set())


def test_candidati_ordinati_dal_piu_vicino(tmp_path):
    state, out = tmp_path / "state", tmp_path / "out"
    now_ms = int(NOW.timestamp() * 1000)
    _write(state, "a", {"ok": True, "events": [{"sourceUrl": "https://a/lontano", "endTime": now_ms + 9 * 86_400_000},
                                               {"sourceUrl": "https://a/vicino", "endTime": now_ms + 86_400_000}]})
    _write(out, "a", _doc([]))
    assert scarica.gone_candidates(state, out, ["a"], now_ms)[0] == ["https://a/vicino", "https://a/lontano"]


def src_host(host, events=None, exc=None):
    s = src(events, exc)
    s.base = f"https://{host}"
    return s


def test_subnet_che_non_si_connette_nemmeno_dal_mac_non_si_tenta_oltre_la_soglia(monkeypatch, tmp_path):
    n = scarica.MAX_CONNECT_FAILS
    tentate = []

    def giu(client, now, horizon):
        tentate.append(1)
        raise httpx.ConnectTimeout("timeout")
        yield
    morte = {f"m{i}": src_host(f"m{i}.it") for i in range(n + 3)}
    for s in morte.values():
        s.events = giu
    altra = src_host("ok.it", [{"id": "e"}])
    monkeypatch.setattr(run, "SOURCES", morte | {"ok": altra})
    sub = lambda host: "10.0.0.0/24" if host.startswith("m") else "10.0.1.0/24"  # noqa: E731
    res = scarica.download(list(morte) + ["ok"], tmp_path, client(), NOW, 60, subnet_of=sub)
    assert len(tentate) == n  # le altre 3 non si tentano
    assert all("non tentata" in res[f"m{i}"]["error"] for i in range(n, n + 3)) and res["ok"]["error"] is None
    skipped = json.loads((tmp_path / f"m{n}.json").read_text(encoding="utf-8"))
    assert skipped["ok"] is False and skipped["events"] == []  # file in errore: la fonte è «muta», nessun evento nascosto


def test_un_successo_azzera_la_serie_e_un_errore_di_lettura_non_conta(monkeypatch, tmp_path):
    n = scarica.MAX_CONNECT_FAILS
    fonti = {}
    for i in range(n - 1):
        fonti[f"a{i}"] = src_host(f"a{i}.it", exc=httpx.ConnectTimeout("t"))
    fonti["ok"] = src_host("ok.it", [{"id": "e"}])
    for i in range(n):
        fonti[f"b{i}"] = src_host(f"b{i}.it", exc=httpx.ConnectTimeout("t"))
    monkeypatch.setattr(run, "SOURCES", fonti)
    res = scarica.download(list(fonti), tmp_path, client(), NOW, 60, subnet_of=lambda h: "10.0.0.0/24")
    assert all("non tentata" not in (r["error"] or "") for r in res.values())  # n-1 + successo + n: mai 6 di fila prima del successo
    letture = {f"c{i}": src_host(f"c{i}.it", exc=httpx.ReadTimeout("t")) for i in range(n + 2)}
    monkeypatch.setattr(run, "SOURCES", letture)
    res = scarica.download(list(letture), tmp_path, client(), NOW, 60, subnet_of=lambda h: "10.0.0.0/24")
    assert all("non tentata" not in r["error"] for r in res.values())  # il sito risponde: la subnet non è giù


def test_scadenza_a_meta_fonte_niente_nuove_richieste_e_un_file_per_ogni_fonte(monkeypatch, tmp_path):
    import time

    richieste = []

    def lenta(clt, now, horizon):
        for i in range(5):
            clt.get(f"https://www.comune.example.it/{i}")
            time.sleep(0.1)
            yield {"id": str(i)}

    def dopo(clt, now, horizon):
        clt.get("https://www.comune.example.it/dopo")
        yield {"id": "d"}

    monkeypatch.setattr(run, "SOURCES", {"ok": src([{"id": "e"}]),
                                         "lenta": SimpleNamespace(base="https://www.comune.example.it", regional=False, events=lenta),
                                         "dopo": SimpleNamespace(base="https://www.comune.example.it", regional=False, events=dopo)})
    c = httpx.Client(transport=httpx.MockTransport(lambda r: richieste.append(r.url.path) or httpx.Response(200)))
    res = scarica.download(["ok", "lenta", "dopo"], tmp_path, c, NOW, 60, budget=180, deadline=0.05)
    assert richieste == ["/0"]  # scaduta durante la fonte: la richiesta successiva non parte, né quelle delle fonti dopo
    assert res["ok"] == {"events": 1, "error": None}
    assert "a metà" in res["lenta"]["error"] and "non tentata" in res["dopo"]["error"]
    docs = {n: json.loads((tmp_path / f"{n}.json").read_text(encoding="utf-8")) for n in res}
    assert [docs[n]["ok"] for n in res] == [True, False, False] and docs["lenta"]["events"] == []


def test_con_state_la_memoria_dei_dettagli_passa_al_giro_dopo_anche_se_il_controllo_si_ferma(monkeypatch, tmp_path):
    url, seen = "https://www.comune.example.it/eventi/e1", []

    def events(client, now, horizon):
        memo = detailmemo.shared(run.httpfetch.CACHE_DIR)
        seen.append(memo.ended_ms(url))
        memo.record(url, 123, now.date())
        yield {"id": "e"}

    def stop(*args, **kwargs):
        raise KeyboardInterrupt  # come lo step che scade durante il controllo delle pagine sparite

    lst, state = tmp_path / "l.txt", tmp_path / "s"
    lst.write_text("a\n", encoding="utf-8")
    monkeypatch.setattr(run, "SOURCES", {"a": SimpleNamespace(base=url, regional=False, events=events)})
    monkeypatch.setattr(scarica, "check_gone", stop)
    for n in (1, 2):
        detailmemo.reset()  # processo nuovo e checkout pulito: resta solo lo stato
        monkeypatch.setattr(run.httpfetch, "CACHE_DIR", tmp_path / f"checkout{n}")
        with pytest.raises(KeyboardInterrupt):
            scarica.main(["--list", str(lst), "--out", str(tmp_path / f"o{n}"), "--state", str(state)])
    assert seen == [None, 123]
    assert (state / "memo" / detailmemo.NAME).exists() and not list(state.glob("*.json"))
    detailmemo.reset()
    run.httpfetch.DEFAULT_GATE = None


def test_il_mac_al_secondo_giro_non_rilegge_il_dettaglio_finito(monkeypatch, tmp_path):
    from adapters import design_comuni_html as dc
    from fetch import Fetcher

    today = datetime.now(run.ROME).date()
    old, new = today - timedelta(days=30), today + timedelta(days=10)
    base = "https://x.it/eventi/"
    ended = next(u for i in range(40) if not detailmemo.in_rotation(u := f"{base}finito{i}", today))
    future = base + "futuro"
    days = {ended: old, future: new}
    asked: list[str] = []

    def handler(req):
        url = str(req.url)
        asked.append(url)
        if url == base:
            return httpx.Response(200, text="".join(f'<article><a href="{u}">e</a></article>' for u in days))
        if url in days:
            return httpx.Response(200, text=url)
        return httpx.Response(404)

    monkeypatch.setattr(dc, "parse_detail", lambda page, url, day: {"url": url, "end": datetime(*days[url].timetuple()[:3], 12, tzinfo=run.ROME)})
    monkeypatch.setattr(dc.DesignComuniHtmlAdapter, "_event", lambda self, d, now, horizon: {"id": d["url"]} if d["end"] >= now else None)
    lst, state = tmp_path / "l.txt", tmp_path / "s"
    lst.write_text("x\n", encoding="utf-8")
    for n in (1, 2):
        detailmemo.reset()
        cache = tmp_path / f"checkout{n}"
        monkeypatch.setattr(run.httpfetch, "CACHE_DIR", cache)
        fetcher = Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), cache_dir=cache, min_interval=0, backoff=0)
        adapter = dc.DesignComuniHtmlAdapter("x", "https://x.it", "X", "MC", "Marche", None, base, fetcher=fetcher)
        monkeypatch.setattr(run, "SOURCES", {"x": adapter})
        monkeypatch.setattr(scarica, "check_gone", lambda *a, **k: None)
        asked.clear()
        assert scarica.main(["--list", str(lst), "--out", str(tmp_path / f"o{n}"), "--state", str(state)]) == 0
        assert (ended in asked) is (n == 1) and future in asked
        doc = json.loads((tmp_path / f"o{n}" / "x.json").read_text(encoding="utf-8"))
        assert [e["id"] for e in doc["events"]] == [future]
    detailmemo.reset()
    run.httpfetch.DEFAULT_GATE = None
