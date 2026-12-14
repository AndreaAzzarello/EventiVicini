"""Controllo anti-doppio-avvio dell'import giornaliero: riconosce gli import completi senza guardare il titolo del run."""

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from ci_report import WORKER_UTC, guard_decision, import_done_today, is_full_import, window_start  # noqa: E402

TODAY = "2026-10-31"


def utc(day, hm="08:17:03"):
    return datetime.fromisoformat(f"{day}T{hm}+00:00")


def run(id, event="workflow_dispatch", day=TODAY, conclusion=None, at="08:17:03", created=None):
    # il titolo è volutamente quello vecchio: non deve contare; created_at può precedere l'avvio (concurrency)
    return {"id": id, "event": event, "display_title": ".github/workflows/import-events.yml",
            "created_at": f"{created or day}T{at}Z", "run_started_at": f"{day}T{at}Z", "conclusion": conclusion}


def job(name, conclusion="success"):
    return {"name": name, "conclusion": conclusion}


def full(dry="false", regione="", plan="success", cleanup="success"):
    return [job(f"guard (dry_run={dry}, regione={regione})"), job("plan", plan), job("import (lombardia, 100, false)"),
            job("import (veneto, 100, false)"), job("cleanup", cleanup)]


def done(runs, jobs, current=99):
    return import_done_today(runs, utc(TODAY, "08:17:00"), current, lambda rid: jobs[rid])


def test_nessun_run_oggi_si_parte():
    assert not done([], {})
    assert not done([run(1, day="2026-10-30", conclusion="success")], {1: full()})  # ieri


def test_import_completo_di_oggi_blocca_in_ogni_stato():
    assert done([run(1)], {1: full(plan=None, cleanup=None)})  # in corso
    assert done([run(1, conclusion="success")], {1: full()})
    assert done([run(1, conclusion="failure")], {1: full()})  # fallito: niente rilettura completa a ripetizione
    assert done([run(1, "schedule")], {1: full()})


def test_il_run_corrente_non_conta():
    assert not done([run(99)], {99: full()})


def test_dry_run_e_regione_singola_non_contano():
    assert not done([run(1)], {1: full(dry="true")})
    assert not done([run(1)], {1: full(regione="lombardia")})


def test_altri_eventi_cancellati_e_saltati_non_contano():
    assert not done([run(1, "push")], {1: full()})
    assert not done([run(1, conclusion="cancelled")], {1: full()})
    assert not done([run(1, conclusion="success")], {1: full(plan="skipped", cleanup="skipped")})  # saltato dal guard


def test_run_vecchi_senza_nome_del_guard_si_deducono_dai_job():
    legacy = [job("plan"), job("import (marche, 649, false)"), job("import (veneto, 4080, false)"), job("cleanup")]
    assert is_full_import(run(1, conclusion="success"), legacy)  # come il run 41043640454 del 30/10
    assert not is_full_import(run(1), [job("plan"), job("import (veneto, 4080, false)"), job("cleanup")])  # una regione sola
    assert not is_full_import(run(1), [job("plan"), *legacy[1:3], job("cleanup", "skipped")])  # dry-run


# --- giorno d'import dalle 08:17 UTC (fix/import-riserva-dopo-mac) ---
YESTERDAY = "2026-10-30"


def decide(event, now, runs, jobs, auto=True):
    return guard_decision(auto, event, now, runs, 99, lambda rid: jobs[rid])


def test_la_finestra_inizia_alle_0817_utc():
    assert window_start(utc(TODAY, "08:16:59")) == utc(YESTERDAY, "08:17:00")
    assert window_start(utc(TODAY, "08:17:00")) == utc(TODAY, "08:17:00")
    assert window_start(utc(TODAY, "23:59:59")) == utc(TODAY, "08:17:00")


def test_riserva_notturna_con_l_import_di_ieri_salta_con_messaggio_chiaro():
    go, msg, warn = decide("schedule", utc(TODAY, "01:54:00"), [run(1, day=YESTERDAY)], {1: full()})
    assert not go and not warn
    assert msg == "Riserva partita prima dell'orario del Worker: salto, l'import parte alle 08:17 UTC dopo il Mac."


def test_riserva_notturna_senza_import_di_ieri_parte_con_avviso_il_worker_non_e_partito():
    go, msg, warn = decide("schedule", utc(TODAY, "01:54:00"), [], {})
    assert go and "il Worker non è partito alle 08:17 UTC di ieri" in warn
    go, _, warn = decide("schedule", utc(TODAY, "01:54:00"), [run(1, day=YESTERDAY, at="07:00:00")], {1: full()})  # ieri prima delle 08:17: giorno ancora prima
    assert go and warn


def test_riserva_dopo_le_0817_parte_senza_import_nella_finestra_e_salta_con():
    assert decide("schedule", utc(TODAY, "10:17:00"), [], {})[:1] == (True,)
    assert decide("schedule", utc(TODAY, "10:17:00"), [], {})[2] == ""
    go, msg, _ = decide("schedule", utc(TODAY, "10:17:00"), [run(1, "workflow_dispatch", at="08:17:20")], {1: full()})
    assert not go and msg == "Import completo di oggi già avviato: salto."


def test_la_riserva_notturna_non_e_l_import_di_oggi_per_il_worker():
    """01:54 con import completo (Worker rotto ieri): all'08:17 il Worker parte lo stesso."""
    night = run(1, "schedule", at="01:54:00")
    assert decide("workflow_dispatch", utc(TODAY, "08:17:10"), [night], {1: full()})[0] is True
    assert decide("workflow_dispatch", utc(TODAY, "08:17:10"), [night], {1: full()})[1] == "Nessun import completo oggi: parto."


def test_worker_dopo_import_gia_fatto_nella_finestra_salta():
    go, msg, _ = decide("workflow_dispatch", utc(TODAY, "09:30:00"), [run(1, at="08:17:20")], {1: full()})
    assert not go and "già avviato" in msg


def test_auto_con_dispatch_prima_delle_0817_salta_se_l_import_di_ieri_c_e_e_lo_dice():
    """Unica differenza per il Worker rispetto al giorno UTC: prima delle 08:17 il giorno d'import è ancora quello di ieri."""
    ieri = [run(1, day=YESTERDAY)]
    go, msg, warn = decide("workflow_dispatch", utc(TODAY, "06:00:00"), ieri, {1: full()})
    assert not go and not warn and "Avvio automatico prima delle 08:17 UTC" in msg and "già partito ieri" in msg and "lancio manuale senza auto" in msg
    go, _, warn = decide("workflow_dispatch", utc(TODAY, "06:00:00"), [], {})
    assert go and warn == ""  # senza import di ieri parte, e non è una riserva: nessun avviso
    assert decide("workflow_dispatch", utc(TODAY, "06:00:00"), ieri, {1: full()}, auto=False)[0] is True  # manuale: invariato


def test_un_rerun_di_ieri_non_conta_come_import_di_oggi():
    """13/12: run avviato alle 01:59, re-run alle 15:15 (run_attempt 2): run_started_at si sposta, il job guard no."""
    rerun = run(1, "schedule", day=TODAY, at="15:15:36", created=TODAY)
    jobs = full()
    jobs[0] = {**jobs[0], "started_at": f"{YESTERDAY}T01:59:59Z"}
    assert decide("workflow_dispatch", utc(TODAY, "16:00:00"), [rerun], {1: jobs})[0] is True
    jobs[0] = {**jobs[0], "started_at": f"{TODAY}T09:00:00Z"}  # avviato davvero oggi: conta
    assert decide("workflow_dispatch", utc(TODAY, "16:00:00"), [rerun], {1: jobs})[0] is False


def test_lancio_manuale_senza_auto_parte_sempre():
    go, msg, warn = decide("workflow_dispatch", utc(TODAY, "09:00:00"), [run(1, at="08:17:20")], {1: full()}, auto=False)
    assert go and not warn


def test_run_notturno_saltato_dal_guard_non_conta_come_import_di_oggi():
    skipped = full(plan="skipped", cleanup="skipped")
    night = run(1, "schedule", at="01:54:00", conclusion="success")
    assert not done([night], {1: skipped})
    assert decide("workflow_dispatch", utc(TODAY, "08:17:10"), [night], {1: skipped})[0] is True


def test_conta_l_avvio_e_non_la_creazione():
    """13/12: creato alle 01:59, avviato alle 15:15."""
    late = run(1, "schedule", day=TODAY, at="15:15:00", created=YESTERDAY)
    assert decide("workflow_dispatch", utc(TODAY, "16:00:00"), [late], {1: full()})[0] is False
    early = run(2, "schedule", day=TODAY, at="01:59:00", created=YESTERDAY)  # avviato di notte: finestra di ieri
    assert decide("workflow_dispatch", utc(TODAY, "08:17:10"), [early], {2: full()})[0] is True


def test_confine_0816_59_e_0817_00():
    r = run(1, at="08:17:00")
    assert not decide("workflow_dispatch", utc(TODAY, "08:20:00"), [r], {1: full()})[0]  # avviato alle 08:17:00: dentro
    r = run(1, day=TODAY, at="08:16:59")
    assert decide("workflow_dispatch", utc(TODAY, "08:20:00"), [r], {1: full()})[0]  # alle 08:16:59: finestra di ieri
    # la riserva che parte alle 08:16:59 vede la finestra di ieri (salta se c'è l'import di ieri), alle 08:17:00 quella di oggi
    ieri = [run(2, day=YESTERDAY, at="08:30:00")]
    assert not decide("schedule", utc(TODAY, "08:16:59"), ieri, {2: full()})[0]
    assert decide("schedule", utc(TODAY, "08:17:00"), ieri, {2: full()})[0]


def test_riserva_dopo_le_0817_con_il_worker_ancora_in_corso_non_fa_un_secondo_import():
    """Worker partito alle 08:17:20 e ancora in corso (conclusion e plan senza esito): la riserva delle 10:17 salta."""
    running = run(1, at="08:17:20", conclusion=None)
    jobs = {1: [job("guard (dry_run=false, regione=)", "success"), job("plan", None), job("import (lombardia, 100, false)", None)]}
    go, msg, _ = decide("schedule", utc(TODAY, "10:17:00"), [running], jobs)
    assert not go and "già avviato" in msg


def test_l_ora_del_worker_e_quella_del_cron_di_scheduler():
    toml = (Path(__file__).parents[3] / "scheduler" / "wrangler.toml").read_text(encoding="utf-8")
    assert f'"{WORKER_UTC[1]} {WORKER_UTC[0]} * * *"' in toml
    assert re.search(r"(?m)^\s*EVENT: \$\{\{ github.event_name \}\}", (Path(__file__).parents[3] / ".github" / "workflows" / "import-events.yml").read_text(encoding="utf-8"))
