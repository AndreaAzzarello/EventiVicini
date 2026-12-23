"""Bundle delle liste: contenuto, unione col precedente, scritture solo se cambia l'hash, suddivisione."""

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import bundles  # noqa: E402
from fake_firestore import FakeFirestore  # noqa: E402

NOW = 1_800_000_000_000
DAY = 86_400_000


def ev(i, **over):
    return {"id": f"e{i}", "title": f"Evento {i}", "startTime": NOW + DAY, "endTime": NOW + 2 * DAY, "category": "music",
            "priceType": "free", "geohash": "u0qa3xyz", "city": "Modena", "citySlug": "modena", "lat": 44.6, "lng": 10.9,
            "tags": ["kids", "altro"], "shortDescription": "non va nel bundle"} | over


def stored(db, name):
    return json.loads(db.data[f"bundles/{name}"]["json"])


def test_campi_uguali_a_quelli_della_webapp():
    ts = (Path(__file__).parents[3] / "web/src/lib/server/bundles.ts").read_text(encoding="utf-8")
    fields = re.search(r"FIELDS = \[(.*?)\]", ts, re.S).group(1)
    assert re.findall(r"'(\w+)'", fields) == bundles.FIELDS


def test_celle_citta_sitemap_e_meta():
    db = FakeFirestore()
    out = bundles.write_events(db, [ev(1), ev(2, geohash="u0qb9abc", citySlug="formigine")], [], NOW, 100)
    assert set(k.split("/")[1] for k in db.data) == {"g_u0qa", "g_u0qb", "c_modena", "c_formigine", "sitemap"}
    row = stored(db, "g_u0qa")[0]
    assert row[0] == "e1" and row[bundles.FIELDS.index("tags")] == ["kids"] and "non va" not in json.dumps(row)
    assert out["writes"] == db.writes == 5


def test_secondo_giro_uguale_non_scrive():
    db = FakeFirestore()
    bundles.write_events(db, [ev(1)], [], NOW, 100)
    before = db.writes
    out = bundles.write_events(db, [ev(1)], [], NOW, 100)
    assert db.writes == before and out["writes"] == 0


def test_import_parziale_non_cancella_gli_altri_e_toglie_i_nascosti_e_i_finiti():
    db = FakeFirestore()
    bundles.write_events(db, [ev(1), ev(2), ev(3, endTime=NOW + 1)], [], NOW, 100)
    bundles.write_events(db, [ev(4)], [{"id": "e2", "geohash": "u0qa3xyz", "citySlug": "modena"}], NOW + 10, 100)
    assert [r[0] for r in stored(db, "g_u0qa")] == ["e1", "e4"]  # e2 nascosto, e3 finito, e1 dal giro prima


def test_dividi_in_piu_documenti_e_rileggi(monkeypatch):
    monkeypatch.setattr(bundles, "MAX_PART", 400)
    db = FakeFirestore()
    bundles.write_events(db, [ev(i) for i in range(10)], [], NOW, 100)
    assert db.data["bundles/g_u0qa"]["parts"] > 1 and "bundles/g_u0qa~1" in db.data
    prev, _ = bundles.read(db, ["g_u0qa"])
    assert len(bundles.rows_of(prev["g_u0qa"])) == 10
    bundles.write_events(db, [], [{"id": f"e{i}", "geohash": "u0qa3xyz"} for i in range(1, 10)], NOW, 100)
    assert "bundles/g_u0qa~1" not in db.data and len(stored(db, "g_u0qa")) == 1  # le parti in più spariscono


def test_budget_di_scritture():
    db = FakeFirestore()
    bundles.write_events(db, [ev(1), ev(2, citySlug="altra")], [], NOW, 2)
    assert db.writes <= 2  # sitemap e una cella
    assert "bundles/sitemap" in db.data


def test_sitemap_tiene_i_500_piu_vicini():
    db = FakeFirestore()
    bundles.write_events(db, [ev(i, endTime=NOW + DAY + i) for i in range(520)], [], NOW, 1000)
    rows = stored(db, "sitemap")
    assert len(rows) == 500 and "e519" not in {r[0] for r in rows}


def test_coverage_unisce_le_regioni():
    db = FakeFirestore()
    bundles.write_coverage(db, {"lazio": {"name": "Lazio", "comuni": [{"slug": "roma"}]}}, NOW)
    bundles.write_coverage(db, {"puglia": {"name": "Puglia", "comuni": []}}, NOW)
    assert [r["slug"] for r in stored(db, "coverage")] == ["lazio", "puglia"]


def test_import_scrive_i_bundle_con_manuali_e_nasconde_gli_spariti():
    from datetime import datetime, timezone

    from mapping import content_hash
    from run import write

    now = datetime.fromtimestamp(NOW / 1000, timezone.utc)
    mk = lambda i, **o: (lambda e: e | {"contentHash": content_hash(e)})(  # noqa: E731
        ev(i) | {"source": "scraper", "sourceUrl": f"https://www.comune.test.it/{i}", "importRegion": "emilia-romagna"} | o)
    manual = {"events/m1": {"source": "manual", "title": "A mano", "startTime": NOW + DAY, "endTime": NOW + 2 * DAY,
                            "geohash": "u0qa3xyz", "citySlug": "modena", "importRegion": ""}}
    db = FakeFirestore(manual)
    cities = {}
    write([mk(1), mk(2)], now, {"www.comune.test.it"}, db=db, with_bundles=True, cities=cities)
    assert {r[0] for r in cities["modena"]} >= {"m1"}  # alla sitemap arrivano anche i manuali del bundle città
    assert {r[0] for r in stored(db, "g_u0qa")} == {"e1", "e2", "m1"}
    # e2 sparisce dalla fonte due volte di fila → nascosto anche dai bundle
    for _ in range(2):
        write([mk(1)], now, {"www.comune.test.it"}, db=db, with_bundles=True)
    assert {r[0] for r in stored(db, "g_u0qa")} == {"e1", "m1"}


class Tracer(FakeFirestore):
    """Registra l'ordine dei documenti scritti e in quale commit."""

    def __init__(self):
        super().__init__()
        self.log: list[tuple[int, str]] = []

    def batch(self):
        b = super().batch()
        real, n = b.commit, self.commits
        b.commit = lambda: ([self.log.append((n, o[1].split("/")[1])) for o in b.ops], real())[1]
        return b


def test_un_bundle_non_si_spezza_tra_due_batch(monkeypatch):
    monkeypatch.setattr(bundles, "MAX_PART", 400)
    monkeypatch.setattr(bundles, "BATCH", 6)
    db = Tracer()
    # un bundle di 3 parti riempie quasi il lotto: quello dopo non può cominciare nello stesso commit se non ci sta intero
    bundles.write_events(db, [ev(i) for i in range(4)] + [ev(9, geohash="u0qb9abc", citySlug="altra")], [], NOW, 100)
    by_bundle: dict[str, set[int]] = {}
    for commit_no, doc in db.log:
        by_bundle.setdefault(doc.split("~")[0], set()).add(commit_no)
    multi = [n for n in by_bundle if f"{n}~1" in {d for _, d in db.log}]
    assert multi and all(len(by_bundle[n]) == 1 for n in multi)


def test_bundle_piu_grande_del_lotto_scrive_prima_le_parti_e_per_ultima_la_testa(monkeypatch):
    monkeypatch.setattr(bundles, "MAX_PART", 120)
    monkeypatch.setattr(bundles, "BATCH", 3)
    db = Tracer()
    bundles.write_events(db, [ev(i) for i in range(12)], [], NOW, 1000)
    parts = db.data["bundles/g_u0qa"]["parts"]
    assert parts > 3  # supera da solo il lotto
    seq = [d for _, d in db.log if d.split("~")[0] == "g_u0qa"]
    assert seq[-1] == "g_u0qa" and seq.count("g_u0qa") == 1  # la testa è l'ultima scritta
    assert {f"g_u0qa~{k}" for k in range(1, parts)} <= set(seq[:-1])


def test_riduzione_parti_cancella_le_in_piu_dopo_la_testa(monkeypatch):
    monkeypatch.setattr(bundles, "MAX_PART", 400)
    db = Tracer()
    bundles.write_events(db, [ev(i) for i in range(10)], [], NOW, 100)
    db.log.clear()
    bundles.write_events(db, [], [{"id": f"e{i}", "geohash": "u0qa3xyz"} for i in range(1, 10)], NOW, 100)
    seq = [d for _, d in db.log if d.startswith("g_u0qa")]
    assert seq[0] == "g_u0qa" and all("~" in d for d in seq[1:])


def test_coverage_scrive_sempre_la_version_anche_a_copertura_invariata():
    db = FakeFirestore()
    docs = {"lazio": {"name": "Lazio", "comuni": [{"slug": "roma"}]}}
    bundles.write_coverage(db, docs, NOW)
    assert db.data["bundles/coverage"]["version"] == NOW
    out = bundles.write_coverage(db, docs, NOW + 5)  # stesso contenuto, hash uguale
    assert db.data["bundles/coverage"]["version"] == NOW + 5 and out["writes"] == 1
    assert [r["slug"] for r in stored(db, "coverage")] == ["lazio"]  # il contenuto non è stato toccato


def test_bump_version_aggiorna_solo_la_version_senza_toccare_la_copertura():
    # import parziale (--source): i bundle delle liste cambiano, la copertura no, ma la webapp deve vedere una version nuova (#cache /citta)
    db = FakeFirestore()
    bundles.write_coverage(db, {"lazio": {"name": "Lazio", "comuni": [{"slug": "roma"}]}}, NOW)
    before = dict(db.data["bundles/coverage"])
    writes = db.writes
    assert bundles.bump_version(db, NOW + 9) == 1 and db.writes == writes + 1
    after = db.data["bundles/coverage"]
    assert after["version"] == NOW + 9
    assert {k: v for k, v in after.items() if k != "version"} == {k: v for k, v in before.items() if k != "version"}
    assert bundles.bump_version(FakeFirestore(), NOW) == 1  # anche senza bundle di copertura


def test_le_scale_piccole_sono_in_coda_ai_campi_e_le_righe_vecchie_restano_valide():
    # #95: FIELDS cresce in coda, quindi un bundle scritto prima (20 campi) si legge ancora e non sposta nessun indice
    assert bundles.FIELDS[20:22] == ["imageMiniUrl", "imagePreviewUrl"]
    assert bundles.FIELDS.index("approxLocation") == 19
    row = bundles.compact({**ev(1), "imageMiniUrl": "https://x.it/image-200-aa.jpeg", "imagePreviewUrl": "https://x.it/image-400-bb.jpeg"})
    assert row[20:22] == ["https://x.it/image-200-aa.jpeg", "https://x.it/image-400-bb.jpeg"]
    assert bundles.compact(ev(1))[20:22] == ["", ""]  # fonti senza scale: stringhe vuote
    old = bundles.compact(ev(2))[:20]  # riga di un bundle vecchio
    assert bundles.pack([old]) and bundles.rows_of({"json": bundles.pack([old])})[0] == old


def test_info_url_e_in_coda_ai_campi_e_le_righe_vecchie_restano_valide():
    # #74: il sito dell'organizzatore serve alla scheda sovrapposta, che riceve l'evento dalla riga del bundle
    assert bundles.FIELDS.index("infoUrl") == 22 and bundles.FIELDS.index("imagePreviewUrl") == 21
    assert bundles.compact({**ev(1), "infoUrl": "https://www.example.org/org"})[22] == "https://www.example.org/org"
    assert bundles.compact(ev(1))[22] == ""  # eventi senza sito: stringa vuota
    old = bundles.compact(ev(2))[:22]  # riga scritta dopo #95 e prima di #74
    assert bundles.rows_of({"json": bundles.pack([old])})[0] == old


def test_fonte_e_in_coda_ai_campi_e_le_righe_vecchie_restano_valide():
    # la scheda sovrapposta mostra fonte e licenza dalla riga del bundle
    assert bundles.FIELDS[23:25] == ["source", "sourceUrl"]
    url = "https://www.comune.test.it/e/1"
    assert bundles.compact({**ev(1), "source": "scraper", "sourceUrl": url})[23:25] == ["scraper", url]
    old = bundles.compact(ev(2))[:23]  # riga scritta dopo #74 e prima della fonte
    assert bundles.rows_of({"json": bundles.pack([old])})[0] == old


PRIVATI = {"ownerId", "submittedBy", "email", "uid", "userId", "authorEmail", "ip", "token", "reporter", "reportedBy",
           "shortDescription", "contentHash"}  # sourceUrl no: è pubblico (pagina dell'evento) e serve alla fonte nel pannello


def test_il_link_dei_biglietti_e_in_coda_con_il_tag_offsale():
    # #169: il pulsante della scheda sovrapposta; senza "offsale" direbbe "Acquista" per biglietti non in vendita
    assert bundles.FIELDS[-1] == "ticketUrl" and bundles.FIELDS.index("ticketUrl") == 25
    url = "https://www.ticketmaster.it/event/1"
    row = bundles.compact({**ev(1), "ticketUrl": url, "tags": ["offsale", "live", "kids"]})
    assert row[-1] == url and row[bundles.FIELDS.index("tags")] == ["offsale", "kids"]
    assert bundles.compact(ev(1))[-1] == ""
    old = bundles.compact(ev(2))[:25]  # riga scritta prima di #169
    assert bundles.rows_of({"json": bundles.pack([old])})[0] == old


def test_il_tag_mostra_resta_nelle_righe():
    # senza, nelle liste una mostra lunga senza «mostra» nel titolo dice «In corso fino al…» (runningLabel)
    row = bundles.compact({**ev(1), "tags": ["mostra", "live"]})
    assert row[bundles.FIELDS.index("tags")] == ["mostra"]


def test_i_bundle_non_portano_campi_privati_ne_testi_lunghi():
    """I bundle sono letti da chiunque dal sito: campi di card, mappa e scheda sovrapposta (niente autori né descrizioni)."""
    assert PRIVATI.isdisjoint(bundles.FIELDS)
    assert len(bundles.FIELDS) == len(set(bundles.FIELDS))


# Job paralleli sugli stessi bundle (#170): B scrive tra la lettura e la scrittura di A.

class Race(FakeFirestore):
    """`other()` scrive subito dopo la lettura numero `at` del job A; con times > 1 anche dopo le successive."""

    def __init__(self, data=None):
        super().__init__(data)
        self.arm(None, times=0)

    def arm(self, other, at=1, times=1):
        self.other, self.at, self.times_left, self.busy = other, at, times, False

    def get_all(self, refs, field_paths=None):
        out = super().get_all(refs, field_paths)
        if self.other and not self.busy and self.times_left:
            self.at -= 1
            if self.at <= 0:
                self.times_left -= 1
                self.busy = True
                self.other()
                self.busy = False
        return out


@pytest.fixture(autouse=True)
def _senza_attese(monkeypatch):
    monkeypatch.setattr(bundles, "PAUSE", 0, raising=False)


def ids(db, name):
    prev, _ = bundles.read(db, [name])
    return {r[0] for r in bundles.rows_of(prev.get(name))}


GONE = [{"id": "e1", "geohash": "u0qa3xyz", "citySlug": "modena"}]


def test_due_job_sulla_copertura_restano_entrambe_le_regioni():
    db = Race()
    bundles.write_coverage(db, {"umbria": {"name": "Umbria", "comuni": []}}, NOW)
    db.arm(lambda: bundles.write_coverage(db, {"puglia": {"name": "Puglia", "comuni": [{"slug": "bari"}]}}, NOW + 1))
    bundles.write_coverage(db, {"lazio": {"name": "Lazio", "comuni": []}}, NOW + 2)
    assert [r["slug"] for r in stored(db, "coverage")] == ["lazio", "puglia", "umbria"]


@pytest.mark.parametrize("before", [[], [ev(0)]], ids=["bundle assente", "bundle esistente"])
def test_due_job_sulla_stessa_cella_restano_gli_eventi_di_entrambi(before):
    db = Race()
    bundles.write_events(db, before, [], NOW, 100)
    db.arm(lambda: bundles.write_events(db, [ev(2, citySlug="b")], [], NOW, 100))
    bundles.write_events(db, [ev(3, citySlug="a")], [], NOW, 100)
    for name in ("g_u0qa", "sitemap"):
        assert ids(db, name) == {e["id"] for e in before} | {"e2", "e3"}, name


def test_una_rimozione_di_un_altro_job_non_ritorna():
    # la città ha un evento manuale (m), quindi la scrivono tutti i job; quello scaduto (e9) cambia l'hash anche per A
    db = Race()
    manual = ev("m")
    bundles.write_events(db, [manual, ev(1), ev(9, endTime=NOW + 1)], [], NOW, 100)
    db.arm(lambda: bundles.write_events(db, [manual], GONE, NOW + 5, 100))
    bundles.write_events(db, [manual, ev(4)], [], NOW + 5, 100)
    for name in ("c_modena", "g_u0qa", "sitemap"):
        assert ids(db, name) == {"em", "e4"}, name


@pytest.mark.parametrize("at", [1, 2], ids=["tra testa e parti", "dopo le parti"])
def test_bundle_a_piu_parti_l_altro_job_scrive_durante_la_lettura(monkeypatch, at):
    monkeypatch.setattr(bundles, "MAX_PART", 400)
    db = Race()
    bundles.write_events(db, [ev(i) for i in range(10, 20)], [], NOW, 100)
    parts = db.data["bundles/g_u0qa"]["parts"]
    assert parts > 1
    # B aggiunge righe in testa: quelle vecchie slittano da una parte all'altra
    db.arm(lambda: bundles.write_events(db, [ev(i) for i in range(5)], [], NOW, 100), at=at)
    bundles.write_events(db, [ev(50)], [], NOW, 100)
    want = {f"e{i}" for i in [*range(5), *range(10, 20), 50]}
    for name in ("g_u0qa", "c_modena", "sitemap"):
        prev, _ = bundles.read(db, [name])
        assert ids(db, name) == want and bundles.intact(prev[name]), name
    assert db.data["bundles/g_u0qa"]["parts"] > parts


def test_strict_con_conflitto_rimuove_e_tiene_le_righe_dell_altro_job():
    db = Race()
    bundles.write_events(db, [ev(1), ev(2)], [], NOW, 100)
    db.arm(lambda: bundles.write_events(db, [ev(3)], [], NOW, 100))
    out = bundles.write_events(db, [], GONE, NOW, 100, strict=True)
    assert out["skipped"] == [] and ids(db, "c_modena") == ids(db, "g_u0qa") == {"e2", "e3"}


def test_strict_piu_parti_lette_a_meta_di_una_scrittura_si_rileggono(monkeypatch):
    # testa vecchia e parti nuove non tornano con l'hash: è un altro job, non un bundle rotto
    monkeypatch.setattr(bundles, "MAX_PART", 400)
    db = Race()
    bundles.write_events(db, [ev(i) for i in range(10, 20)], [], NOW, 100)
    db.arm(lambda: bundles.write_events(db, [ev(i) for i in range(5)], [], NOW, 100))
    out = bundles.write_events(db, [], [{"id": "e10", "geohash": "u0qa3xyz", "citySlug": "modena"}], NOW, 100, strict=True)
    assert out["skipped"] == []
    for name in ("g_u0qa", "c_modena", "sitemap"):
        prev, _ = bundles.read(db, [name])
        assert ids(db, name) == {f"e{i}" for i in [*range(5), *range(11, 20)]} and bundles.intact(prev[name]), name


def test_strict_bundle_non_piu_integro_alla_rilettura_non_si_tocca():
    db = Race()
    bundles.write_events(db, [ev(1), ev(2)], [], NOW, 100)

    def rompi():
        b = db.batch()
        b.set(db.collection("bundles").document("c_modena"), {"json": "[]", "hash": "x", "parts": 1})
        b.commit()

    db.arm(rompi)
    out = bundles.write_events(db, [], GONE, NOW, 100, strict=True)
    assert out["skipped"] == ["c_modena"] and db.data["bundles/c_modena"]["hash"] == "x"
    assert ids(db, "g_u0qa") == {"e2"}


def _sempre_in_conflitto(db):
    """L'altro job cambia la cella dopo ogni lettura."""
    n = iter(range(100, 200))
    db.arm(lambda: bundles.write_events(db, [ev(next(n), citySlug="b")], [], NOW, 100), times=99)


def test_tentativi_esauriti_con_rimozioni_errore_e_avviso_col_nome(caplog, capsys):
    db = Race()
    bundles.write_events(db, [ev(1), ev(2)], [], NOW, 100)
    _sempre_in_conflitto(db)
    out = bundles.write_events(db, [], GONE, NOW, 100, strict=True)  # nessuna eccezione
    db.arm(None)
    assert sorted(out["skipped"]) == ["g_u0qa", "sitemap"] and ids(db, "c_modena") == {"e2"}
    assert {"e1", "e2", "e100"} <= ids(db, "g_u0qa")  # i dati dell'altro job restano
    errors = " ".join(r.getMessage() for r in caplog.records if r.levelname == "ERROR")
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("::warning")]
    assert len(lines) == 2
    for name in ("g_u0qa", "sitemap"):
        assert name in errors and any(name in x for x in lines)


def test_tentativi_esauriti_senza_rimozioni_solo_log(caplog, capsys):
    db = Race()
    _sempre_in_conflitto(db)
    out = bundles.write_events(db, [ev(1)], [], NOW, 100)
    db.arm(None)
    assert out["writes"] == 1 and ids(db, "c_modena") == {"e1"} and "e1" not in ids(db, "g_u0qa")
    assert "g_u0qa" in caplog.text and not any(r.levelname == "ERROR" for r in caplog.records)
    assert "::warning" not in capsys.readouterr().out


def test_copertura_tentativi_esauriti_resta_quella_dell_altro_job_con_version_nuova():
    db = Race()
    n = iter(range(100))
    db.arm(lambda: bundles.write_coverage(db, {"puglia": {"name": "Puglia", "comuni": [{"slug": f"x{next(n)}"}]}}, NOW), times=99)
    out = bundles.write_coverage(db, {"lazio": {"name": "Lazio", "comuni": []}}, NOW + 9)
    db.arm(None)
    assert out["writes"] == 1 and [r["slug"] for r in stored(db, "coverage")] == ["puglia"]
    assert db.data["bundles/coverage"]["version"] == NOW + 9


def test_copertura_oltre_il_limite_aggiorna_solo_la_version(monkeypatch):  # #173
    db = FakeFirestore()
    bundles.write_coverage(db, {"lazio": {"name": "Lazio", "comuni": [{"slug": "roma"}]}}, NOW)
    before = dict(db.data["bundles/coverage"])
    monkeypatch.setattr(bundles, "MAX_COVERAGE", 10)
    out = bundles.write_coverage(db, {"puglia": {"name": "Puglia", "comuni": []}}, NOW + 5)
    after = db.data["bundles/coverage"]
    assert out["writes"] == 1 and after["version"] == NOW + 5
    assert {k: v for k, v in after.items() if k != "version"} == {k: v for k, v in before.items() if k != "version"}


def test_copertura_restituisce_i_byte_anche_quando_non_scrive(monkeypatch):
    docs = {"lazio": {"name": "Lazio", "comuni": [{"name": "Forlì è già così", "slug": "x"}]}}
    size = len(bundles.dumps([{"slug": "lazio", "name": "Lazio", "comuni": docs["lazio"]["comuni"]}]).encode())
    assert bundles.write_coverage(FakeFirestore(), docs, NOW)["bytes"] == size
    monkeypatch.setattr(bundles, "MAX_COVERAGE", 10)
    assert bundles.write_coverage(FakeFirestore(), docs, NOW)["bytes"] == size


def test_copertura_oltre_il_limite_senza_bundle_poi_rientra(monkeypatch):
    db = FakeFirestore()
    docs = {"lazio": {"name": "Lazio", "comuni": []}}
    with monkeypatch.context() as m:
        m.setattr(bundles, "MAX_COVERAGE", 10)
        bundles.write_coverage(db, docs, NOW)
    assert db.data["bundles/coverage"] == {"version": NOW}  # senza json il web usa i documenti per regione
    bundles.write_coverage(db, docs, NOW + 1)
    assert [r["slug"] for r in stored(db, "coverage")] == ["lazio"]


def test_quota_esaurita_si_propaga_senza_nuovi_tentativi(monkeypatch):
    from google.api_core.exceptions import ResourceExhausted

    db = FakeFirestore()
    calls = []

    def batch():
        b = FakeFirestore.batch(db)

        def commit():
            calls.append(1)
            raise ResourceExhausted("quota")

        b.commit = commit
        return b

    monkeypatch.setattr(db, "batch", batch)
    with pytest.raises(ResourceExhausted):
        bundles.write_events(db, [ev(1)], [], NOW, 100)
    assert len(calls) == 1


def test_letture_e_scritture_contate_e_budget_anche_nei_nuovi_tentativi():
    db = Race()
    out = bundles.write_events(db, [ev(1)], [], NOW, 100)
    assert (out["reads"], out["writes"]) == (3, 3) == (db.reads, db.writes)  # senza conflitti: come prima
    spent = []

    def other():
        r, w = db.reads, db.writes
        bundles.write_events(db, [ev(2, citySlug="b")], [], NOW, 100)
        spent.append((db.reads - r, db.writes - w))

    db.reads = db.writes = 0
    db.arm(other)
    out = bundles.write_events(db, [ev(3)], [], NOW, 3)
    assert out["writes"] == db.writes - spent[0][1] == 3  # budget rispettato: i commit falliti non contano
    assert out["reads"] == db.reads - spent[0][0] == 5  # 3 + le 2 riletture (cella e sitemap)


def test_letture_esaurite_nessuna_rilettura_dopo_un_conflitto(caplog):
    db = Race()
    _sempre_in_conflitto(db)
    out = bundles.write_events(db, [ev(1)], [], NOW, 100, max_reads=3)
    db.arm(None)
    assert out["reads"] == 3
    assert "budget di letture" in caplog.text and "tentativo" not in caplog.text


def test_scritture_esaurite_con_rimozioni_avviso_col_nome(capsys):
    db = FakeFirestore()
    bundles.write_events(db, [ev(1), ev(2)], [], NOW, 100)
    bundles.write_events(db, [], GONE, NOW, 0)
    out = capsys.readouterr().out
    assert all(f"::warning title=Bundle non aggiornato::{n}:" in out for n in ("g_u0qa", "c_modena", "sitemap"))


def test_scritture_esaurite_senza_rimozioni_un_solo_avviso(capsys):
    bundles.write_events(FakeFirestore(), [ev(1)], [], NOW, 0)
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("::warning title=Bundle non aggiornato::")]
    assert len(lines) == 1 and "budget di scritture esaurito" in lines[0] and "sitemap" in lines[0]
