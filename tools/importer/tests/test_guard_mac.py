"""Guard di scarica-fonti.yml: finestra 06:45-06:45 UTC, conta solo un run in cui `scarica` è stato eseguito."""

import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import ci_report  # noqa: E402
from ci_report import MAC_UTC, mac_guard_decision, window_start  # noqa: E402

ROOT = Path(__file__).parents[3]
TODAY, YESTERDAY = "2026-12-15", "2026-12-14"
WARN = "Worker del Mac non partito alle 06:45 di ieri: la riserva scarica ora"


def utc(day, hm):
    return datetime.fromisoformat(f"{day}T{hm}+00:00")


def run(id, event="workflow_dispatch", day=TODAY, at="06:45:10", conclusion="success"):
    return {"id": id, "event": event, "created_at": f"{day}T{at}Z", "run_started_at": f"{day}T{at}Z", "conclusion": conclusion}


def jobs(scarica="success", started=None):
    guard = {"name": "guard", "conclusion": "success", "started_at": started}  # il job guard di scarica-fonti non ha `name:`
    return [guard, {"name": "scarica", "conclusion": scarica}]


def decide(event, now, runs, by_id, current=99):
    return mac_guard_decision(event, now, runs, current, lambda rid: by_id[rid])


def test_riserva_notturna_con_il_giro_di_ieri_salta():
    go, msg, warn = decide("schedule", utc(TODAY, "03:53:00"), [run(1, day=YESTERDAY)], {1: jobs()})
    assert not go and not warn and "salto" in msg


def test_riserva_notturna_senza_giro_di_ieri_parte_con_avviso():
    go, _, warn = decide("schedule", utc(TODAY, "03:53:00"), [], {})
    assert go and warn == WARN
    go, _, warn = decide("schedule", utc(TODAY, "03:53:00"), [run(1, day=YESTERDAY, at="06:30:00")], {1: jobs()})  # prima delle 06:45: finestra ancora prima
    assert go and warn == WARN


def test_run_49458670494_del_15_12_con_il_worker_del_14_12_saltava():
    """Schedule creato alle 03:53 del 15/12: l'artifact del Worker del 14/12 (06:45) c'era, il giro doppio non andava fatto."""
    go, _, warn = decide("schedule", utc(TODAY, "03:53:00"), [run(49458670494, "schedule", at="03:53:00"), run(7, day=YESTERDAY)],
                         {49458670494: jobs(), 7: jobs()}, current=49458670494)
    assert not go and not warn


def test_riserva_dopo_le_0645():
    assert not decide("schedule", utc(TODAY, "07:30:00"), [run(1)], {1: jobs()})[0]
    go, _, warn = decide("schedule", utc(TODAY, "07:30:00"), [], {})
    assert go and warn == ""
    go, _, warn = decide("schedule", utc(TODAY, "07:30:00"), [run(1, day=YESTERDAY)], {1: jobs()})  # il giro di ieri non vale per oggi
    assert go and warn == ""


def test_worker_e_lanci_manuali_partono_sempre():
    for hm in ("06:00:00", "06:45:00", "09:00:00"):
        assert decide("workflow_dispatch", utc(TODAY, hm), [run(1)], {1: jobs()})[0]


def test_un_run_che_ha_saltato_scarica_non_conta():
    skipped = {1: jobs(scarica="skipped")}
    assert decide("schedule", utc(TODAY, "07:30:00"), [run(1)], skipped)[0]  # success ma senza artifact
    assert decide("schedule", utc(TODAY, "03:53:00"), [run(1, day=YESTERDAY)], skipped)[2] == WARN


def test_scarica_fallito_e_run_cancellato_non_contano_la_riserva_riprova():
    assert decide("schedule", utc(TODAY, "07:30:00"), [run(1, conclusion="failure")], {1: jobs(scarica="failure")})[0]
    assert decide("schedule", utc(TODAY, "07:30:00"), [run(1, conclusion="cancelled")], {1: jobs(scarica="cancelled")})[0]


def test_worker_in_corso_la_riserva_salta():
    running = {1: jobs(scarica=None)}
    assert not decide("schedule", utc(TODAY, "07:30:00"), [run(1, conclusion=None)], running)[0]


def test_il_run_corrente_non_conta():
    assert decide("schedule", utc(TODAY, "07:30:00"), [run(99, "schedule")], {99: jobs()}, current=99)[0]


def test_confini_0644_59_e_0645_00():
    assert window_start(utc(TODAY, "06:44:59"), MAC_UTC) == utc(YESTERDAY, "06:45:00")
    assert window_start(utc(TODAY, "06:45:00"), MAC_UTC) == utc(TODAY, "06:45:00")
    ieri = [run(1, day=YESTERDAY, at="07:00:00")]
    assert not decide("schedule", utc(TODAY, "06:44:59"), ieri, {1: jobs()})[0]  # finestra di ieri: il giro c'è
    assert decide("schedule", utc(TODAY, "06:45:00"), ieri, {1: jobs()})[0]  # finestra di oggi: manca
    # avvio alle 06:44:59 = finestra di ieri, alle 06:45:00 = oggi
    assert decide("schedule", utc(TODAY, "07:30:00"), [run(1, at="06:44:59")], {1: jobs()})[0]
    assert not decide("schedule", utc(TODAY, "07:30:00"), [run(1, at="06:45:00")], {1: jobs()})[0]


def test_un_rerun_di_ieri_non_conta_come_giro_di_oggi():
    """run_started_at sposta in avanti con un re-run; il job guard conserva l'avvio originale."""
    rerun = run(1, at="15:00:00")
    assert decide("schedule", utc(TODAY, "16:00:00"), [rerun], {1: jobs(started=f"{YESTERDAY}T06:45:30Z")})[0]
    assert not decide("schedule", utc(TODAY, "16:00:00"), [rerun], {1: jobs(started=f"{TODAY}T06:45:30Z")})[0]


def test_ora_del_worker_e_workflow_allineati():
    toml = (ROOT / "scheduler" / "wrangler.toml").read_text(encoding="utf-8")
    assert f'"{MAC_UTC[1]} {MAC_UTC[0]} * * *"' in toml
    assert "python ci_report.py mac-guard" in (ROOT / ".github" / "workflows" / "scarica-fonti.yml").read_text(encoding="utf-8")


def test_se_github_non_risponde_il_mac_parte_sia_dal_worker_sia_dalla_riserva(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(ci_report.subprocess, "run", boom)
    for event in ("workflow_dispatch", "schedule"):
        out = tmp_path / event
        monkeypatch.setenv("EVENT", event)
        monkeypatch.setenv("GITHUB_OUTPUT", str(out))
        assert ci_report.guard("scarica-fonti.yml", "Mac", MAC_UTC, mac_guard_decision)
        assert out.read_text() == "go=true\n"
