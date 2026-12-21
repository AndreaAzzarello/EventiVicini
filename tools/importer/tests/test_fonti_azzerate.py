"""run.zeroed_groups (#137): fonti attive della stessa rete a zero senza errore nello stesso giorno (caso Macerata, 21/12/2026)."""

import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[1]))
import run  # noqa: E402

OGGI = date(2026, 12, 21)


def prova(monkeypatch, fonti: dict[str, tuple[int, str | None, str | None]], rete_di=lambda n: "net-a"):
    """fonti: nome → (eventi oggi, errore, lastEventsAt); la rete la decide rete_di."""
    monkeypatch.setattr(run, "SOURCES", {n: SimpleNamespace(city=n.title(), region="Marche") for n in fonti})
    monkeypatch.setattr(run, "is_regional", lambda a: False)
    collected = {n: {"events": e, "error": err} for n, (e, err, _) in fonti.items()}
    health = {"sources": {n: {"lastEventsAt": last} for n, (_, _, last) in fonti.items() if last}}
    return run.zeroed_groups(collected, health, OGGI, rete_di)


def test_sei_fonti_piccole_della_stessa_rete_a_zero_formano_un_gruppo(monkeypatch):
    fonti = {f"c{i}": (0, None, "2026-12-19") for i in range(6)} | {"ok": (4, None, "2026-12-21")}
    (g,) = prova(monkeypatch, fonti)
    assert g["region"] == "marche" and g["net"] == "net-a" and g["active"] == 7 and g["zeroed"] == [f"C{i}" for i in range(6)]


def test_reti_diverse_danno_gruppi_separati_e_piccoli(monkeypatch):
    fonti = {f"c{i}": (0, None, "2026-12-19") for i in range(6)}
    gruppi = prova(monkeypatch, fonti, rete_di=lambda n: f"net-{n}")
    assert [(g["active"], len(g["zeroed"])) for g in gruppi] == [(1, 1)] * 6  # ognuno sotto ZERO_GROUP_MIN: nessun avviso in check_drop


def test_fonte_in_errore_o_non_attiva_o_senza_rete_non_conta(monkeypatch):
    fonti = {"errore": (0, "timeout", "2026-12-19"), "vecchia": (0, None, "2026-12-01"), "mai": (0, None, None),
             "senzarete": (0, None, "2026-12-19"), "a": (0, None, "2026-12-19")}
    (g,) = prova(monkeypatch, fonti, rete_di=lambda n: None if n == "senzarete" else "net-a")
    assert g["zeroed"] == ["A"] and g["active"] == 1


def test_senza_health_o_con_nessun_zero_il_risultato_e_vuoto(monkeypatch):
    monkeypatch.setattr(run, "SOURCES", {"a": SimpleNamespace(city="A", region="Marche")})
    monkeypatch.setattr(run, "is_regional", lambda a: False)
    assert run.zeroed_groups({"a": {"events": 0, "error": None}}, None, OGGI, lambda n: "net-a") == []
    assert run.zeroed_groups({"a": {"events": 0, "error": None}}, {"sources": {}}, OGGI, lambda n: "net-a") == []
    assert prova(monkeypatch, {"a": (3, None, "2026-12-21")}) == []


def test_fonte_a_zero_con_eventi_tre_giorni_fa_conta_attiva_ma_non_azzerata(monkeypatch):
    fonti = {"recente": (0, None, "2026-12-19"), "tre_giorni": (0, None, "2026-12-18"), "sette": (0, None, "2026-12-14")}
    (g,) = prova(monkeypatch, fonti)
    assert g["zeroed"] == ["Recente"] and g["active"] == 3
    assert prova(monkeypatch, {"tre_giorni": (0, None, "2026-12-18")}) == []


def test_percorso_reale_source_net_con_gate_e_health_finti(monkeypatch):
    """zeroed_groups + source_net veri: stessa rete per due host, rete diversa per il terzo, cache DNS usata una volta per host."""
    from netcluster import NetGate, Network

    dns = {"a.example": "217.73.228.2", "b.example": "217.73.228.9", "c.example": "195.231.24.148"}
    calls = []
    gate = NetGate(Network(lambda h: calls.append(h) or dns.get(h)), ip_interval=0)
    fonti = {n: SimpleNamespace(city=n.upper(), region="Marche", base=f"https://{n}.example") for n in "abc"}
    monkeypatch.setattr(run, "SOURCES", fonti)
    gate.net.prefetch(["a.example", "b.example", "c.example"])  # come process(): una risoluzione per host
    health = {"sources": {n: {"lastEventsAt": "2026-12-20"} for n in "abc"}}
    collected = {n: {"events": 0, "error": None} for n in "abc"}
    gruppi = run.zeroed_groups(collected, health, OGGI, lambda n: run.source_net(n, gate))
    assert sorted((g["net"], g["zeroed"], g["active"]) for g in gruppi) == [
        ("195.231.24.0/24", ["C"], 1), ("217.73.228.0/24", ["A", "B"], 2)]
    assert sorted(calls) == ["a.example", "b.example", "c.example"]  # nessuna risoluzione dopo il prefetch
    assert run.source_net("a", None) is None


def test_senza_health_non_chiama_key_of(monkeypatch):
    """Pura: nessun DNS (key_of) quando non c'è nessuna fonte attiva da conoscere."""
    monkeypatch.setattr(run, "SOURCES", {"a": SimpleNamespace(city="A", region="Marche")})
    monkeypatch.setattr(run, "is_regional", lambda a: False)

    def boom(n):
        raise AssertionError("key_of chiamata")

    assert run.zeroed_groups({"a": {"events": 0, "error": None}}, None, OGGI, boom) == []
    assert run.zeroed_groups({"a": {"events": 0, "error": None}}, {"sources": {"a": {"lastEventsAt": "2026-01-01"}}}, OGGI, boom) == []


def test_idle_sources_percorso_reale_update_e_filtri(monkeypatch):
    """sourcehealth.update + idle + run.idle_sources veri (solo SOURCES sostituito): firstSeenAt nato 29 giorni fa, filtro su
    `collected`, fonte regionale esclusa, fonte viva e fonte non di questo import fuori."""
    import sourcehealth

    fonti = {"muta": SimpleNamespace(city="Muta", region="Marche"), "viva": SimpleNamespace(city="Viva", region="Marche"),
             "altra": SimpleNamespace(city="Altra", region="Umbria"),
             "tm": SimpleNamespace(city="TM", region="Marche", regional=True)}
    monkeypatch.setattr(run, "SOURCES", fonti)
    health = {"sources": {}, "outages": []}
    prima = {n: {"events": 0, "error": None} for n in fonti} | {"viva": {"events": 2, "error": None}}
    sourcehealth.update(health, prima, date(2026, 11, 22))  # firstSeenAt = 29 giorni prima di OGGI
    sourcehealth.update(health, {n: {"events": 0, "error": None} for n in fonti} | {"viva": {"events": 2, "error": None}}, OGGI)
    collected = {n: {"events": 0, "error": None} for n in ("muta", "viva", "tm")}  # «altra» è di un altro import
    assert run.idle_sources(collected, health, OGGI) == [
        {"region": "marche", "city": "Muta", "name": "muta", "lastEventsAt": ""}]
    assert run.idle_sources(collected, None, OGGI) == []


def test_fonte_regionale_resta_fuori(monkeypatch):
    monkeypatch.setattr(run, "SOURCES", {"r": SimpleNamespace(city="R", region="Marche")})
    monkeypatch.setattr(run, "is_regional", lambda a: True)
    health = {"sources": {"r": {"lastEventsAt": "2026-12-20"}}}
    assert run.zeroed_groups({"r": {"events": 0, "error": None}}, health, OGGI, lambda n: "net-a") == []
