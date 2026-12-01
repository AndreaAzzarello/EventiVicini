"""Giro finale per le fonti che non si sono connesse (import #100 del 30/11: 23 fonti su una sola subnet, ConnectError/ConnectTimeout/reset).

Il secondo giro esclude le fonti «connect» (ritentare subito non serve) e il parcheggio le ferma per un giorno: il giro finale le riprova
una volta, dopo un'attesa più lunga, con limiti di fonti e di tempo e senza far avanzare la scala degli host due volte."""

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import run  # noqa: E402
from mapping import ROME  # noqa: E402
from netcluster import Network  # noqa: E402

NOW = datetime(2026, 11, 30, 9, tzinfo=ROME)


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept: list[float] = []

    def sleep(self, s):
        self.slept.append(s)
        self.t += s

    def monotonic(self):
        return self.t


class Giu:
    """Fonte comunale che fallisce la connessione `fail_times` volte, poi risponde (senza eventi). Ogni chiamata fa passare `cost` secondi."""
    region, province = "Veneto", "VE"

    def __init__(self, name, fail_times=1, clock=None, cost=0, exc=httpx.ConnectTimeout):
        self.city, self.base = name.title(), f"https://www.comune.{name}.it"
        self.left, self.calls, self.clock, self.cost, self.exc = fail_times, 0, clock, cost, exc

    def events(self, client, now, horizon):
        self.calls += 1
        if self.clock:
            self.clock.t += self.cost
        if self.left > 0:
            self.left -= 1
            raise self.exc("15 s")
        return []


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(run, "time", SimpleNamespace(sleep=c.sleep, monotonic=c.monotonic, time=lambda: c.t))
    return c


def go(monkeypatch, sources, state=None, late_wait=600, gate=None, **kw):
    monkeypatch.setattr(run, "SOURCES", sources)
    monkeypatch.setattr(run.httpfetch, "DEFAULT_GATE", gate)
    stats: dict = {}
    state = {} if state is None else state
    run.collect(httpx.Client(), SimpleNamespace(), list(sources), NOW, 60, stats, None, kw.get("retry_wait"), state, None, None, None,
                None, None, None, late_wait)
    return stats, state


def test_fonte_senza_connessione_recuperata_al_giro_finale(monkeypatch, clock):
    a = Giu("meolo")
    stats, state = go(monkeypatch, {"meolo": a})
    assert a.calls == 2 and clock.slept == [600]
    st = stats["meolo"]
    assert st["error"] is None and st["late"] == "ok" and st["first_error"] == "15 s" and not st.get("connect")
    assert state == {}  # il successo azzera il parcheggio messo dal primo giro


def test_fonte_ancora_giu_un_solo_fallimento_nello_stato(monkeypatch, clock):
    a = Giu("meolo", fail_times=9)
    stats, state = go(monkeypatch, {"meolo": a})
    assert a.calls == 2 and stats["meolo"]["error"] and stats["meolo"]["late"] == "fallito" and stats["meolo"]["connect"]
    assert state["www.comune.meolo.it"]["fails"] == 1  # la scala non avanza due volte nello stesso giorno


def test_host_gia_parcheggiato_non_entra(monkeypatch, clock):
    a = Giu("meolo")
    parked = {"www.comune.meolo.it": {"fails": 1, "last": "2026-11-30", "reason": "ConnectError"}}
    stats, state = go(monkeypatch, {"meolo": a}, state=parked)
    assert a.calls == 0 and stats["meolo"]["parked"] and "late" not in stats["meolo"] and clock.slept == []


def test_senza_late_wait_nessun_giro_finale(monkeypatch, clock):
    a = Giu("meolo")
    stats, _ = go(monkeypatch, {"meolo": a}, late_wait=None)
    assert a.calls == 1 and "late" not in stats["meolo"] and clock.slept == []


def test_errore_non_di_connessione_non_va_al_giro_finale(monkeypatch, clock):
    a = Giu("meolo", exc=httpx.ReadTimeout)
    stats, _ = go(monkeypatch, {"meolo": a}, retry_wait=300)
    assert a.calls == 2 and stats["meolo"]["retry"] == "ok" and "late" not in stats["meolo"]  # lo riprova il secondo giro, non il finale


def test_attesa_conta_dal_fallimento_non_dall_inizio_del_giro(monkeypatch, clock):
    # il secondo giro dorme 300 s dopo il fallimento di connessione di "meolo": al giro finale ne restano 300 su 600
    monkeypatch.setattr(run, "SOURCES", {})
    sources = {"meolo": Giu("meolo", fail_times=9), "lazio": Giu("badia", exc=httpx.ReadTimeout)}
    go(monkeypatch, sources, retry_wait=300)
    assert clock.slept == [300, 300]


def test_limite_di_fonti(monkeypatch, clock):
    monkeypatch.setattr(run, "LATE_MAX", 2)
    sources = {n: Giu(n, fail_times=9) for n in ("aa", "bb", "cc", "dd", "ee")}
    stats, _ = go(monkeypatch, sources)
    assert sum(1 for st in stats.values() if st.get("late") == "fallito") == 2
    assert sum(s.calls for s in sources.values()) == 5 + 2  # primo giro per tutte, finale per due
    assert sum(1 for st in stats.values() if "late" not in st) == 3


def test_budget_di_tempo_ferma_i_blocchi_successivi(monkeypatch, clock):
    monkeypatch.setattr(run, "LATE_CHUNK", 1)
    monkeypatch.setattr(run, "LATE_BUDGET", 150)
    sources = {n: Giu(n, fail_times=1, clock=clock, cost=100) for n in ("aa", "bb", "cc", "dd")}
    stats, _ = go(monkeypatch, sources, late_wait=0)
    tried = [n for n, st in stats.items() if st.get("late") == "ok"]
    # ogni chiamata costa 100 s: dopo il secondo blocco il tempo (200 s) supera i 150 s e le altre restano non tentate
    assert len(tried) == 2 and sum(1 for st in stats.values() if st.get("late") == "non tentata") == 2


def test_subnet_ancora_giu_il_resto_non_si_tenta(monkeypatch, clock):
    monkeypatch.setattr(run, "LATE_CHUNK", 2)
    gate = SimpleNamespace(net=Network(resolver=lambda host: "93.56.55.249"))  # stessa subnet; sotto le 5 fonti niente sentinelle
    sources = {n: Giu(n, fail_times=9) for n in ("aa", "bb", "cc", "dd")}
    stats, _ = go(monkeypatch, sources, gate=gate)
    assert sum(1 for st in stats.values() if st.get("late") == "fallito") == 2
    assert sum(1 for st in stats.values() if st.get("late") == "non tentata") == 2
    assert sum(s.calls for s in sources.values()) == 4 + 2


def test_subnet_che_risponde_prosegue_con_le_altre(monkeypatch, clock):
    monkeypatch.setattr(run, "LATE_CHUNK", 2)
    gate = SimpleNamespace(net=Network(resolver=lambda host: "93.56.55.249"))
    sources = {n: Giu(n, fail_times=1) for n in ("aa", "bb", "cc", "dd")}  # tornano tutte al secondo colpo
    stats, state = go(monkeypatch, sources, gate=gate)
    assert all(st["late"] == "ok" for st in stats.values()) and state == {}


def test_regionale_e_senza_stato_host_restano_fuori(monkeypatch, clock):
    reg = Giu("regione", fail_times=9)
    reg.regional = True
    stats, _ = go(monkeypatch, {"regione": reg})
    assert reg.calls == 1 and "late" not in stats["regione"]
    a = Giu("meolo")
    monkeypatch.setattr(run, "SOURCES", {"meolo": a})
    stats = {}
    run.collect(httpx.Client(), SimpleNamespace(), ["meolo"], NOW, 60, stats, late_wait=600)  # senza stato degli host
    assert a.calls == 1 and "late" not in stats["meolo"]


def test_riepilogo_e_recuperate_includono_il_giro_finale(monkeypatch, clock):
    a = Giu("meolo")
    stats, _ = go(monkeypatch, {"meolo": a})
    assert "riuscita al giro finale" in run.summary(stats, run.SOURCES)
    stats["meolo"].update(error="x", late="fallito")
    assert "(anche al giro finale)" in run.summary(stats, run.SOURCES)


def test_riepilogo_fonti_regionali_fuori_dai_comuni_a_zero_e_singolare(capsys):
    reg = Giu("ticketmaster", fail_times=0)
    reg.regional = True
    reg.city = "Ticketmaster"
    sources = {"ticketmaster": reg, "meolo": Giu("meolo")}
    stats = {n: {"events": 0, "skipped": 0, "error": None} for n in sources}
    text = run.summary(stats, sources)
    assert "Comuni a zero (1): Meolo" in text and "Ticketmaster" not in text.split("Comuni a zero")[1].splitlines()[0]
    assert [run.fonti(n) for n in (0, 1, 2)] == ["0 fonti", "1 fonte", "2 fonti"]
