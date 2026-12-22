"""Rimozione degli eventi di una fonte (#167): selezione, sito condiviso, bundle, weekend, sitemap, documenti mancanti."""

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import bundles  # noqa: E402
import manifest  # noqa: E402
import rimuovi_fonte as rm  # noqa: E402
import run  # noqa: E402
import sitemap  # noqa: E402
import weekend  # noqa: E402
from fake_firestore import FakeFirestore  # noqa: E402
from registry import COLUMNS  # noqa: E402

NOW = 1_800_000_000_000
H = 3_600_000
LO = weekend.window(NOW)[0]
SITE = "https://www.comune.x.it"


def row(comune="Castro", istat="001", stato="sospeso", sito=SITE, **over):
    return {c: "" for c in COLUMNS} | {"comune": comune, "codice_istat": istat, "stato": stato, "sito": sito,
                                       "provincia": "BG", "regione": "Lombardia"} | over


def ev(i, url=None, source="scraper", **over):
    return {"id": i, "title": f"Evento {i}", "startTime": LO + H, "endTime": LO + 3 * H, "citySlug": "castro",
            "city": "Castro", "province": "BG", "geohash": "u0qa3xyz", "lat": 45.0, "lng": 10.0, "source": source,
            "importRegion": "lombardia", "sourceUrl": url or f"{SITE}/eventi/{i}"} | over


MINE = [ev("a1"), ev("a2", "http://comune.x.it/e/2")]
OTHERS = [ev("m1", source="manual"), ev("u1", source="user"), ev("z1", "https://www.comune.x.it.example/e"),
          ev("z2", "https://altro.it/e")]


@pytest.fixture(autouse=True)
def _senza_attese(monkeypatch):
    monkeypatch.setattr(bundles, "PAUSE", 0)  # un bundle a più parti non integro si rilegge una volta prima di arrendersi


def world(events=None):
    events = MINE + OTHERS if events is None else events
    db = FakeFirestore({f"events/{e['id']}": {k: v for k, v in e.items() if k != "id"} for e in events})
    bundles.write_events(db, events, [], NOW, 1000)
    bundles.write_coverage(db, {}, NOW - 1)
    weekend.write(db, [bundles.compact(e) for e in events], NOW)  # tutti: part_rows ne terrebbe 2 per città
    sitemap.write(db, sitemap.build({"lombardia": sitemap.part_rows(events, NOW)}, [], NOW), NOW)
    db.writes = 0
    return db


def ids(db, name):
    prev, _ = bundles.read(db, [name])
    return {r[0] for r in bundles.rows_of(prev.get(name))}


def remove(db):
    mine, *_ = rm.find(db, row(), {"comune.x.it"})
    return rm.remove(db, mine, NOW)


def test_omonimo_rifiutato_per_nome_anche_se_uno_solo_e_sospeso():
    rows = [row(), row(istat="002", stato="attivo", sito="https://altro.it")]
    with pytest.raises(ValueError, match="ambiguo"):
        rm.resolve(rows, "castro", True)
    assert rm.resolve(rows, "001", True)[1] == {"comune.x.it"}


@pytest.mark.parametrize("stato", ["attivo", "da_verificare", "candidato", "escluso", "manuale"])
def test_sito_condiviso_con_una_riga_non_sospesa_rifiutato(stato):
    with pytest.raises(ValueError, match="Vicino 002"):
        rm.resolve([row(), row("Vicino", "002", stato, "comune.x.it/it")], "001", False)


def test_sito_condiviso_con_righe_tutte_sospese_accettato():
    assert rm.resolve([row(), row("Vicino", "002")], "001", True)[0]["codice_istat"] == "001"


def test_apply_su_fonte_attiva_rifiutato_e_dry_run_senza_scritture(monkeypatch, capsys):
    db = world()
    monkeypatch.setattr(rm, "read_rows", lambda: [row(stato="attivo")])
    with pytest.raises(SystemExit):
        rm.main(["castro", "--apply"], db=db)
    assert rm.main(["castro"], db=db) == 0
    out = capsys.readouterr().out
    assert "Eventi da rimuovere: 2" in out and db.writes == 0


def test_selezione_per_sito_con_varianti_www_e_http():
    mine, kept, elsewhere, _ = rm.find(world(), row(), {"comune.x.it"})
    assert set(mine) == {"a1", "a2"} and set(kept) == {"m1", "u1"} and set(elsewhere) == {"z1", "z2"}


def test_rimozione_da_eventi_bundle_weekend_e_sitemap():
    db = world()
    assert remove(db) == []
    assert all(db.data[f"events/{i}"]["removedAt"] == NOW for i in ("a1", "a2"))
    assert all("removedAt" not in db.data[f"events/{e['id']}"] for e in OTHERS)
    rest = {e["id"] for e in OTHERS}
    for name in ("g_u0qa", "c_castro", "sitemap", "weekend"):
        assert ids(db, name) == rest, name
    xml = db.data["bundles/sm_eventi_1"]["json"]
    assert "-a1<" not in xml and "-a2<" not in xml and "-m1<" in xml and "-z2<" in xml
    assert db.data["bundles/coverage"]["version"] == NOW


def _drop_part(db, name):
    """La testa dichiara due parti e la seconda non c'è."""
    head = db.data[f"bundles/{name}"]
    head |= {"parts": 2, "hash": bundles.digest([head["json"], "[]x"])}


@pytest.mark.parametrize("name", ["g_u0qa", "c_castro", "sitemap", "weekend"])
def test_parte_mancante_il_bundle_non_si_tocca(name):
    db = world()
    _drop_part(db, name)
    before = dict(db.data[f"bundles/{name}"])
    assert remove(db) == [name]
    assert db.data[f"bundles/{name}"] == before
    other = "c_castro" if name != "c_castro" else "g_u0qa"
    assert "a1" not in ids(db, other) and db.data["events/a1"]["removedAt"] == NOW


@pytest.mark.parametrize("name,doc", [("sm_eventi_1", None), ("sm_luoghi", None), ("sm_index", None),
                                      ("sm_eventi_1", "<urlset><url>"), ("weekend", None), ("sitemap", None),
                                      ("c_castro", "non json")])
def test_documento_assente_o_illeggibile_errore_e_nessuna_riscrittura(name, doc):
    db = world()
    if doc is None:
        del db.data[f"bundles/{name}"]
    else:
        db.data[f"bundles/{name}"] |= {"json": doc, "hash": bundles.digest([doc])}
    before = {k: dict(v) for k, v in db.data.items() if k.startswith("bundles/sm_") or k == f"bundles/{name}"}
    failed = remove(db)
    # c_ e g_ assenti sono normali (cella senza eventi), gli altri documenti assenti sono un errore
    assert failed == [name]
    for key, value in before.items():
        if key == f"bundles/{name}" or name.startswith("sm_"):
            assert db.data[key] == value
    if doc is None:
        assert f"bundles/{name}" not in db.data
    assert "a1" not in ids(db, "g_u0qa")


def test_errore_da_riga_di_comando(monkeypatch, capsys):
    db = world()
    del db.data["bundles/sm_eventi_1"]
    monkeypatch.setattr(rm, "read_rows", lambda: [row()])
    assert rm.main(["castro", "--apply"], db=db) == 1
    err = capsys.readouterr().err  # logsafe scrive su stderr e toglie il gestore di caplog
    assert "sm_eventi_1" in err and "python rimuovi_fonte.py castro --apply" in err


def test_rilancio_ripara_un_giro_interrotto():
    db = world()
    db.data["events/a1"]["removedAt"] = 5
    assert remove(db) == []
    assert db.data["events/a1"]["removedAt"] == 5 and "a1" not in ids(db, "c_castro")


def test_un_import_successivo_non_li_ripubblica():
    db = world()
    assert remove(db) == []
    run.write([], datetime.fromtimestamp(NOW / 1000 + 60, timezone.utc), ok_hosts=set(), regions={"lombardia"}, db=db,
              with_bundles=True)
    assert db.data["events/a1"]["removedAt"] == NOW and ids(db, "c_castro") == {"m1", "u1", "z1", "z2"}


def _chunks(db):
    return {k: dict(v) for k, v in db.data.items() if k.startswith("bundles/c_castro")}


def test_bundle_a_piu_parti_integro_si_aggiorna(monkeypatch):
    monkeypatch.setattr(bundles, "MAX_PART", 400)
    db = world()
    assert db.data["bundles/c_castro"]["parts"] > 1
    assert remove(db) == []
    assert ids(db, "c_castro") == {e["id"] for e in OTHERS}


def test_bundle_con_parte_cancellata_resta_identico(monkeypatch):
    monkeypatch.setattr(bundles, "MAX_PART", 400)
    db = world()
    del db.data["bundles/c_castro~1"]
    before = _chunks(db)
    assert "c_castro" in remove(db)
    assert _chunks(db) == before and db.data["events/a1"]["removedAt"] == NOW


def _pages(db):
    return {k: v["json"] for k, v in db.data.items() if k.startswith("bundles/sm_")}


def test_sitemap_a_piu_pagine_restano_tutte(monkeypatch):
    monkeypatch.setattr(sitemap, "PAGE_URLS", 2)
    db = world()
    before = _pages(db)
    assert "bundles/sm_eventi_3" in before and remove(db) == []
    after = _pages(db)
    assert set(after) == set(before)
    urls = "".join(after.values())
    assert "-a1<" not in urls and "-a2<" not in urls and all(f"-{e['id']}<" in urls for e in OTHERS)


def test_pagina_sitemap_mancante_nessuna_pagina_toccata(monkeypatch):
    monkeypatch.setattr(sitemap, "PAGE_URLS", 2)
    db = world()
    del db.data["bundles/sm_eventi_2"]
    before = _pages(db)
    assert remove(db) == ["sm_eventi_2"]
    assert _pages(db) == before


def test_un_import_con_manifest_vecchio_non_li_ripubblica(tmp_path):
    db = world()
    now = datetime.fromtimestamp(NOW / 1000 + 60, timezone.utc)
    docs = {e["id"]: {k: e[k] for k in run.PROJECTION if k in e} for e in MINE}  # prima della rimozione: senza removedAt
    manifest.save(tmp_path, "lombardia", {"token": "t", "savedAt": NOW, "reconciledAt": NOW, "docs": docs})
    db.data["importState/lombardia"] = {"token": "t", "savedAt": NOW}
    assert remove(db) == []
    stats = run.write([], now, ok_hosts=set(), regions={"lombardia"}, db=db, manifest_dir=tmp_path, with_bundles=True)
    assert stats["compare"] == "manifest"
    assert db.data["events/a1"]["removedAt"] == NOW and "a1" not in ids(db, "c_castro")
