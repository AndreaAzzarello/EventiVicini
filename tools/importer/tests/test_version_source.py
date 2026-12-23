"""Import parziali (--source, --solo-ticketmaster): dopo i bundle si scrive solo `version` su bundles/coverage (merge, 1 scrittura),
mai la copertura; il dry-run non apre Firestore (#104, #105, PR #107). run.main completo con Firestore finto: niente rete."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
import bundles  # noqa: E402
import db as dbmod  # noqa: E402
import run  # noqa: E402
from fake_firestore import FakeFirestore  # noqa: E402
from test_regione_a_zero import Sequenza  # noqa: E402

COVERAGE = "bundles/coverage"
REAL_COVERAGE = run.write_coverage
PRIMA = {"json": ['[{"slug":"molise"}]'], "hash": "h-copertura", "version": 1}


def evento(n: int) -> dict:
    return {"id": f"ev{n}", "title": "Concerto in piazza", "startTime": 1_900_000_000_000, "endTime": 1_900_003_600_000, "category": "music",
            "priceType": "free", "importRegion": "molise", "city": "Montelongo", "citySlug": "montelongo", "province": "CB", "geohash": "srz0000", "sourceUrl": f"https://www.comune.montelongo.cb.it/e/{n}"}


@pytest.fixture
def importer(monkeypatch, tmp_path):
    """Fonti finte, collect e write finti (hanno i loro test), Firestore finto con un bundle coverage già scritto."""
    monkeypatch.setattr(run, "HERE", tmp_path)
    fonti = {"montelongo": Sequenza([]), "ticketmaster-molise": Sequenza([], base="https://www.ticketmaster.it")}
    monkeypatch.setattr(run, "SOURCES", fonti)
    monkeypatch.setattr(run.time, "sleep", lambda s: None)

    def fake_collect(client, geocoder, names, now, horizon, stats, *a, **k):
        for n in names:
            stats[n] = {"error": None, "events": 1, "skipped": 0}
        return [evento(i) for i, _ in enumerate(names)]

    monkeypatch.setattr(run, "collect", fake_collect)
    monkeypatch.setattr(run, "write", lambda events, *a, **k: {"writes": len(events), "reads": 0})
    fs = FakeFirestore({COVERAGE: dict(PRIMA)})
    opened: list[int] = []
    monkeypatch.setattr(dbmod, "client", lambda: opened.append(1) or fs)
    coverage_calls: list[int] = []
    monkeypatch.setattr(run, "write_coverage", lambda *a, **k: coverage_calls.append(1) or (0, 0, 0))
    bumps: list[int] = []
    real_bump = bundles.bump_version
    monkeypatch.setattr(bundles, "bump_version", lambda db, now_ms: bumps.append(now_ms) or real_bump(db, now_ms))

    def main(*extra):
        stats_out = tmp_path / "stats.json"
        code = run.main(["--stats-out", str(stats_out), "--retry-wait", "-1", "--reread-wait", "-1", "--no-liveness", "--max-geocode", "0", *extra])
        stats = json.loads(stats_out.read_text(encoding="utf-8")) if stats_out.exists() else None
        return code, stats

    return {"main": main, "fs": fs, "opened": opened, "coverage": coverage_calls, "bumps": bumps}


def test_source_aggiorna_solo_la_version_con_una_scrittura(importer):
    code, stats = importer["main"]("--source", "montelongo")
    fs = importer["fs"]
    assert code == 0
    assert importer["coverage"] == [], "con --source la copertura sarebbe parziale: non si scrive"
    assert len(importer["bumps"]) == 1
    doc = fs.data[COVERAGE]
    assert doc["version"] == importer["bumps"][0] and doc["version"] > PRIMA["version"]
    assert {k: v for k, v in doc.items() if k != "version"} == {k: v for k, v in PRIMA.items() if k != "version"}, "merge: il resto resta"
    assert fs.writes == 1 and fs.commits == 1  # write è finto: l'unica scrittura reale è la version
    assert stats["writes"] == 1 + 1  # 1 evento (write finto) + 1 version: il costo resta fisso, una scrittura


def test_solo_ticketmaster_come_source(importer):
    code, _ = importer["main"]("--solo-ticketmaster")
    assert code == 0 and importer["coverage"] == [] and len(importer["bumps"]) == 1
    assert importer["fs"].writes == 1


def test_import_completo_scrive_la_copertura_non_solo_la_version(importer):
    code, _ = importer["main"]("--regione", "molise")
    assert code == 0 and importer["coverage"] == [1] and importer["bumps"] == []


def test_le_letture_della_copertura_sono_contate(importer, monkeypatch):
    monkeypatch.setattr(run, "write_coverage", REAL_COVERAGE)
    monkeypatch.setattr(run, "write_month_stats", lambda *a, **k: (0, 0))
    importer["fs"].data[COVERAGE] = {"json": "[]", "hash": "h", "version": 1}  # come i bundle veri: json è una stringa
    code, stats = importer["main"]("--regione", "molise")
    assert code == 0 and stats["reads"] == importer["fs"].reads > 0


@pytest.mark.parametrize("extra", [("--source", "montelongo"), ("--solo-ticketmaster",)])
def test_dry_run_non_apre_firestore_e_non_scrive(importer, extra):
    code, _ = importer["main"]("--dry-run", *extra)
    assert code == 0
    assert importer["opened"] == [] and importer["bumps"] == [] and importer["coverage"] == []
    assert importer["fs"].writes == 0 and importer["fs"].data[COVERAGE] == PRIMA
