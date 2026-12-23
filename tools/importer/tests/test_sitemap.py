"""Sitemap dall'importer (#20, #51): pagine XML, paginazione, scritture solo se cambia l'hash, parità degli slug con la webapp."""

import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import bundles  # noqa: E402
import sitemap  # noqa: E402
from fake_firestore import FakeFirestore  # noqa: E402
from geo import slugify  # noqa: E402

NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
SLUGS = json.loads((Path(__file__).parents[3] / "docs" / "schema" / "sitemap-slugs.json").read_text(encoding="utf-8"))
NOW = 1_800_000_000_000
H = 3_600_000


def ev(i, title="Concerto", city="modena", end=NOW + H):
    return {"id": f"e{i:05d}", "title": title, "citySlug": city, "endTime": end}


def locs(xml):
    return [e.text for e in ET.fromstring(xml).findall(".//s:loc", NS)]


def test_slug_dei_titoli_come_la_webapp():
    # stesso file letto da web/src/lib/sitemap-slugs.test.ts: l'URL dell'evento deve essere quello che la webapp considera canonico
    for case in SLUGS:
        assert (slugify(case["title"]) or "evento") == (case["slug"] or "evento")


def test_part_rows_toglie_finiti_e_doppioni_e_ordina_per_id():
    rows = sitemap.part_rows([ev(2), ev(1), ev(2), ev(3, end=NOW - 1), {"title": "senza id"}], NOW)
    assert [r[0] for r in rows] == ["e00001", "e00002"]
    assert rows[0] == ["e00001", "concerto", "modena", NOW + H]
    assert sitemap.part_rows([ev(1, title="???")], NOW)[0][1] == "evento"


def test_build_indice_luoghi_e_pagine_eventi():
    parts = {"emilia-romagna": sitemap.part_rows([ev(i) for i in range(1, 2502)], NOW)}
    cov = [{"slug": "emilia-romagna", "name": "Emilia-Romagna", "comuni": [{"slug": "modena", "events": 3}, {"slug": "forli", "events": 0}]},
           {"slug": "vuota", "name": "Vuota", "comuni": []}]
    docs = sitemap.build(parts, cov, NOW)
    assert sorted(docs) == ["sm_eventi_1", "sm_eventi_2", "sm_eventi_3", "sm_index", "sm_luoghi"]
    assert locs(docs["sm_index"]) == ["{{BASE}}/sitemap-luoghi.xml", "{{BASE}}/sitemap-eventi-1.xml", "{{BASE}}/sitemap-eventi-2.xml", "{{BASE}}/sitemap-eventi-3.xml"]
    assert [len(locs(docs[f"sm_eventi_{n}"])) for n in (1, 2, 3)] == [1000, 1000, 501]
    assert locs(docs["sm_eventi_1"])[0] == "{{BASE}}/eventi/concerto-e00001"
    luoghi = locs(docs["sm_luoghi"])
    assert "{{BASE}}/" in luoghi and "{{BASE}}/regione/emilia-romagna" in luoghi and "{{BASE}}/regione/vuota" not in luoghi
    assert "{{BASE}}/citta/modena" in luoghi and "{{BASE}}/citta/forli" not in luoghi  # forli: nessun evento
    assert {"{{BASE}}/privacy", "{{BASE}}/cookie", "{{BASE}}/termini"} <= set(luoghi)
    assert all(len(locs(d)) <= 50_000 for d in docs.values())


def test_build_unisce_regioni_senza_doppioni_e_scarta_i_finiti():
    parts = {"a": sitemap.part_rows([ev(1), ev(2)], NOW), "b": [["e00002", "altro", "x", NOW + H], ["e00009", "vecchio", "x", NOW - H]]}
    docs = sitemap.build(parts, [], NOW)
    assert locs(docs["sm_eventi_1"]) == ["{{BASE}}/eventi/concerto-e00001", "{{BASE}}/eventi/concerto-e00002"]


def test_xml_valido_con_caratteri_speciali_nella_citta():
    docs = sitemap.build({"a": [["e1", "a-b", "cit&ta<x>", NOW + H]]}, [], NOW)
    ET.fromstring(docs["sm_luoghi"])  # non solleva
    assert "cit&amp;ta&lt;x&gt;" in docs["sm_luoghi"]


def test_build_e_deterministica_e_non_dipende_dall_ordine_delle_regioni():
    a = sitemap.build({"a": sitemap.part_rows([ev(1)], NOW), "b": sitemap.part_rows([ev(2, city="bologna")], NOW)}, [], NOW)
    b = sitemap.build({"b": sitemap.part_rows([ev(2, city="bologna")], NOW), "a": sitemap.part_rows([ev(1)], NOW)}, [], NOW)
    assert a == b


def test_parti_su_file_e_file_illeggibili(tmp_path):
    sitemap.write_part(tmp_path / "sitemap-lazio.json", "lazio", [["e1", "x", "roma", NOW + H]], NOW)
    (tmp_path / "sitemap-rotto.json").write_text("{non json", encoding="utf-8")
    assert sitemap.load_parts(tmp_path) == {"lazio": [["e1", "x", "roma", NOW + H]]}


class FakeDb:
    """Firestore finto minimo: bundles/<nome> con get_all, set, delete e batch."""

    def __init__(self, docs=None):
        self.docs = dict(docs or {})
        self.writes = []

    def collection(self, name):
        return self

    def document(self, n):
        return ("ref", n)

    def get_all(self, refs):
        for _, n in refs:
            d = self.docs.get(n)
            yield type("D", (), {"id": n, "exists": d is not None, "update_time": 0, "to_dict": lambda self, d=d: d})()

    def batch(self):
        db = self

        class B:
            def set(self, ref, data):
                db.writes.append(("set", ref[1]))
                db.docs[ref[1]] = data

            def delete(self, ref):
                db.writes.append(("delete", ref[1]))
                db.docs.pop(ref[1], None)

            def commit(self):
                pass

        return B()


def test_write_solo_i_documenti_cambiati_e_pulizia_delle_pagine_in_piu():
    db = FakeDb()
    docs = sitemap.build({"a": sitemap.part_rows([ev(i) for i in range(1, 2002)], NOW)}, [], NOW)
    out = sitemap.write(db, docs, NOW)
    assert out["writes"] == 5 and {w[1] for w in db.writes} == set(docs)
    db.writes.clear()
    assert sitemap.write(db, docs, NOW)["writes"] == 0 and db.writes == []  # identico: nessuna scrittura
    # un solo evento in meno alla fine: cambia solo l'ultima pagina
    docs2 = sitemap.build({"a": sitemap.part_rows([ev(i) for i in range(1, 2001)], NOW)}, [], NOW)
    out2 = sitemap.write(db, docs2, NOW)
    assert {w[1] for w in db.writes if w[0] == "set"} == {"sm_index"}  # le pagine 1 e 2 non cambiano
    assert ("delete", "sm_eventi_3") in db.writes and out2["writes"] == 2
    assert "sm_eventi_3" not in db.docs


# --- pagine taglio (#21)

PARITY = json.loads((Path(__file__).parents[3] / "docs" / "schema" / "parity.json").read_text(encoding="utf-8"))
ms = lambda iso: int(datetime.fromisoformat(iso).timestamp() * 1000)  # noqa: E731


def bundle_rows(groups):
    out = []
    for g in groups:
        g = dict(g)
        start = ms(g.pop("start"))
        end = ms(g.pop("end")) if "end" in g else start + H
        for _ in range(g.pop("count")):
            i = f"e{len(out) + 1:04d}"
            out.append(bundles.compact({"id": i, "title": f"Evento {i}", "city": "Modena", "citySlug": "modena", "priceType": "premium",
                                        "category": "music", "tags": [], "startTime": start, "endTime": end} | g))
    return out


@pytest.mark.parametrize("case", PARITY["tagliCases"], ids=lambda c: c["name"])
def test_tagli_coincidono_con_il_file_condiviso(case, tmp_path):
    now = ms(case["now"])
    cities = sitemap.city_rows({"modena": bundle_rows(case["events"])}, [{"citySlug": "modena"}])
    sitemap.write_part(tmp_path / "sitemap-er.json", "er", [["e1", "x", "modena", now + H]], now, cities=cities)
    docs = sitemap.build(sitemap.load_parts(tmp_path), [], now, sitemap.load_cities(tmp_path))
    assert [u.split("/citta/modena/")[1] for u in locs(docs["sm_luoghi"]) if "/citta/modena/" in u] == case["expect"]


FREE = [{"count": 3, "start": "2027-01-12T10:00:00+01:00", "priceType": "free"}, {"count": 3, "start": "2027-01-12T10:00:00+01:00"}]
T = ms("2026-12-23T10:00:00+01:00")


def test_citta_senza_eventi_nel_giro_escluse():
    assert sitemap.city_rows({"modena": bundle_rows(FREE)}, [{"citySlug": "roma"}]) == {}


def test_citta_omonime_unite_per_id_e_parti_vecchie_senza_campo(tmp_path):
    rows = sitemap.city_rows({"castro": bundle_rows(FREE)}, [{"citySlug": "castro"}])["castro"]
    sitemap.write_part(tmp_path / "sitemap-a.json", "a", [], T, cities={"castro": rows[:4]})
    sitemap.write_part(tmp_path / "sitemap-b.json", "b", [], T, cities={"castro": rows[2:]})
    sitemap.write_part(tmp_path / "sitemap-c.json", "c", [], T)  # scritta prima dei tagli
    assert sorted(sitemap.load_cities(tmp_path)["castro"]) == sorted(rows)


def test_sm_luoghi_troppo_grande_esce_senza_tagli(monkeypatch, capsys):
    cities = sitemap.city_rows({"modena": bundle_rows(FREE)}, [{"citySlug": "modena"}])
    parts = {"a": [["e1", "x", "modena", T + H]]}
    assert "/citta/modena/gratis" in sitemap.build(parts, [], T, cities)["sm_luoghi"]
    monkeypatch.setattr(sitemap, "MAX_PLACES", 10)
    xml = sitemap.build(parts, [], T, cities)["sm_luoghi"]
    assert "/citta/modena<" in xml and "/citta/modena/" not in xml
    assert "::warning" in capsys.readouterr().out


def test_bundle_citta_scritti_invariati_e_saltati():
    events = [{"id": f"e{i}", "title": "x", "citySlug": "modena", "startTime": T, "endTime": T + H} for i in range(3)]
    db = FakeFirestore()
    written, same, skipped = {}, {}, {}
    first = bundles.write_events(db, events, [], T, 100, cities=written)
    again = bundles.write_events(db, events, [], T, 100, cities=same)
    assert [r[0] for r in written["modena"]] == ["e0", "e1", "e2"] and same == written
    assert again["reads"] == first["reads"] and again["writes"] == 0  # la cattura non legge né scrive
    bundles.write_events(FakeFirestore(), events, [], T, 0, cities=skipped)
    assert skipped == {}
