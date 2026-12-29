"""#54: avvio di scarica-fonti.yml dal Worker; la riserva di GitHub non deve raddoppiare l'esecuzione."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[3]
WF = (ROOT / ".github" / "workflows" / "scarica-fonti.yml").read_text(encoding="utf-8").replace("\r\n", "\n")


def test_la_riserva_di_github_parte_dopo_il_worker_e_prima_dell_import():
    m = re.search(r'cron: "(\d+) (\d+) \* \* \*"', WF)
    assert m and int(m.group(2)) * 60 + int(m.group(1)) > 6 * 60 + 45  # dopo le 06:45 del Worker
    assert int(m.group(2)) * 60 + int(m.group(1)) <= 7 * 60 + 45  # lascia 30 min prima dell'import (08:17)
    assert "workflow_dispatch:" in WF


def test_il_guard_salta_la_riserva_e_lo_scarica_dipende_da_lui():
    guard = WF.split("  guard:\n")[1].split("\n  scarica:\n")[0]
    assert "runs-on: ubuntu-latest" in guard and "actions: read" in guard and "contents: read" in guard
    assert "python ci_report.py mac-guard" in guard and "EVENT: ${{ github.event_name }}" in guard  # regole in test_guard_mac.py
    assert "persist-credentials: false" in guard and "working-directory: ." not in guard  # checkout senza credenziali, gira in tools/importer
    scarica = WF.split("\n  scarica:\n")[1]
    assert "needs: guard" in scarica and "needs.guard.outputs.go == 'true'" in scarica
    assert "runs-on: [self-hosted, macOS, ARM64, mac-eventi]" in scarica
    assert "secrets." not in WF  # il Mac non riceve segreti


def test_resta_la_concurrency_senza_cancellare_il_run_in_corso():
    assert "group: scarica-fonti" in WF and "cancel-in-progress: false" in WF



def test_il_mac_ricorda_il_download_precedente_in_casa_sua_senza_segreti():
    """#70: lo stato sta sul Mac (non nell'artifact e senza token in più): se manca, vale «nel dubbio visibile»."""
    scarica = WF.split("\n  scarica:\n")[1]
    assert '--state "$HOME/.cache/scarica-fonti"' in scarica
    assert "actions: read" not in scarica


def test_l_artifact_parte_anche_se_scarica_scade():
    """#145: la scadenza nel codice sta sotto il timeout dello step, che sta sotto quello del job; l'upload gira comunque."""
    import sys
    sys.path.insert(0, str(ROOT / "tools/importer"))
    import scarica
    job = WF.split("\n  scarica:\n")[1]
    job_min = int(re.search(r"^    timeout-minutes: (\d+)", job, re.M)[1])
    step_min = int(re.search(r"- name: Scarica\n        id: scarica\n        timeout-minutes: (\d+)", job)[1])
    assert scarica.DEADLINE / 60 < step_min < job_min
    assert re.search(r"upload-artifact@\S+ # \S+\r?\n        if: \$\{\{ !cancelled\(\) && steps\.scarica\.outcome != 'skipped' \}\}", job)  # mai la cartella di un giro prima


def test_il_riepilogo_viene_dopo_l_upload_e_non_fa_fallire_il_run():
    job = WF.split("\n  scarica:\n")[1]
    step = job.split("- name: Riepilogo\n")[1]
    assert job.index("upload-artifact@") < job.index("- name: Riepilogo")
    assert "if: ${{ !cancelled() && steps.scarica.outcome != 'skipped' }}" in step and "continue-on-error: true" in step
    assert "--report riepilogo-mac.json" in job and "mac-summary riepilogo-mac.json" in step
