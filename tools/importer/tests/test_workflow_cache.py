"""Ticket #16: il dry-run non deve salvare la cache con manifest e unreachable.json (testo del workflow, senza dipendenze YAML)."""

import re
from pathlib import Path

WORKFLOW = Path(__file__).parents[3] / ".github" / "workflows" / "import-events.yml"


def steps_with(text: str, needle: str) -> list[str]:
    blocks = re.split(r"(?m)^      - ", text.replace("\r\n", "\n"))
    return [b for b in blocks if needle in b and "uses: actions/cache" in b]


def jobs(text: str) -> dict[str, str]:
    parts = re.split(r"(?m)^  ([a-z-]+):\n", text.replace("\r\n", "\n").split("\njobs:\n", 1)[1])
    return dict(zip(parts[1::2], parts[2::2]))


def kinds_of(steps: list[str]) -> dict[str, str]:
    return {("restore" if "actions/cache/restore@" in b else "save"): b for b in steps}


def test_cache_dell_import_il_dry_run_non_salva():
    steps = steps_with(WORKFLOW.read_text(encoding="utf-8"), "tools/importer/unreachable.json")
    kinds = kinds_of(steps)
    assert len(steps) == 2 and set(kinds) == {"restore", "save"}
    assert "actions/cache/save@" in kinds["save"] and "if: ${{ !inputs.dry_run &&" in kinds["save"]
    for b in steps:  # stessa chiave e stessi percorsi: si ripristina ciò che l'import vero ha salvato
        assert "tools/importer/manifests" in b and "key: importer-${{ matrix.region }}-${{ github.run_id }}" in b
    assert "restore-keys: importer-${{ matrix.region }}-" in kinds["restore"]


def test_i_job_con_segreti_non_ripristinano_cache():
    """Il ripristino sta nei job `stato*`, senza segreti; chi ha segreti riceve i dati come artifact e al più salva."""
    all_jobs = jobs(WORKFLOW.read_text(encoding="utf-8"))
    secret = {n: body for n, body in all_jobs.items() if "secrets." in body}
    assert set(secret) == {"import", "cleanup"}
    for name, body in secret.items():
        for needle in ("actions/cache/restore@", "actions/cache@", "cache: pip"):
            assert needle not in body, f"{name}: {needle}"
    for name in ("stato", "stato-pulizia"):
        assert "actions/cache/restore@" in all_jobs[name] and "actions/upload-artifact@" in all_jobs[name]
    for job, name in (("import", "stato-${{ matrix.region }}"), ("cleanup", "stato-pulizia")):
        body = all_jobs[job]
        assert f"name: {name}\n          path: ${{{{ runner.temp }}}}/stato\n" in body  # mai scaricato dentro il codice
        assert 'cp -r "$RUNNER_TEMP/stato/$p" .' in body


def test_il_comando_dell_importer_non_interpola_gli_output_di_plan():
    body = jobs(WORKFLOW.read_text(encoding="utf-8"))["import"]
    run = body.split("      - name: Importer\n", 1)[1].split("        run: >\n", 1)[1].split("      - uses:", 1)[0]
    assert "matrix.region" not in run and "matrix.reads" not in run and "matrix.writes" not in run and "needs.plan" not in run
    assert '--regione "$REGION"' in run and '--max-reads "$READS" --max-writes "$WRITES"' in run


def test_input_ip_interval_arriva_a_run_py_dall_ambiente_e_non_dentro_il_comando():
    """L'input è testo libero: si passa per variabile d'ambiente (nessuna iniezione di shell); vuoto = valore dell'importer."""
    text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert re.search(r"(?m)^      ip_interval:\n        description: .+\n        type: string\n        default: \"\"$", text)
    assert "IP_INTERVAL: ${{ inputs.ip_interval }}" in text
    assert '${IP_INTERVAL:+--ip-interval "$IP_INTERVAL"}' in text
    assert text.count("inputs.ip_interval") == 1, "l'input compare solo nell'assegnazione dell'ambiente"


# Percorsi della cache dell'import com'erano quando main ha salvato le cache esistenti (importer-<regione>-<run>).
CACHE_ORIGINALE = ["tools/importer/geocache.json", "tools/importer/.httpcache", "tools/importer/unreachable.json",
                   "tools/importer/manifests"]


def paths_of(block: str) -> list[str]:
    after = block.split("path:", 1)[1]
    lines = after.split("\n")
    if lines[0].strip() and lines[0].strip() != "|":
        return [lines[0].strip()]
    out = []
    for line in lines[1:]:
        if not line.startswith("            ") or not line.strip():
            break
        out.append(line.strip())
    return out


def test_cache_dell_import_resta_compatibile_con_quelle_di_main_e_health_ha_la_sua():
    """La versione di una cache dipende dall'elenco dei percorsi: se cambia, le cache già salvate (anche quelle di main)
    non si ripristinano più e il run riparte senza geocache né .httpcache. Quindi l'elenco resta identico a quello di
    prima e health.json sta in una cache a parte, con un'altra chiave (che non può confondersi col prefisso importer-<regione>-)."""
    text = WORKFLOW.read_text(encoding="utf-8")
    principali = steps_with(text, "tools/importer/geocache.json")
    assert len(principali) == 2
    for b in principali:
        assert paths_of(b) == CACHE_ORIGINALE, "non aggiungere percorsi: la versione della cache cambierebbe"
        assert "key: importer-${{ matrix.region }}-${{ github.run_id }}" in b
    salute = steps_with(text, "key: importer-health-${{ matrix.region }}-${{ github.run_id }}")
    assert len(salute) == 2 and all(paths_of(b) == ["tools/importer/health.json"] for b in salute)
    kinds = kinds_of(salute)
    assert set(kinds) == {"restore", "save"}
    assert "restore-keys: importer-health-${{ matrix.region }}-" in kinds["restore"]
    assert "if: ${{ !inputs.dry_run &&" in kinds["save"]
    assert not any("health.json" in b for b in principali)


def test_dry_run_limita_il_geocoding():
    text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert "GEOCODE: ${{ inputs.dry_run && 20 || needs.plan.outputs.geocode }}" in text and '--max-geocode "$GEOCODE"' in text


def test_avviso_calo_cache_a_parte_ultimo_passo_e_job_che_fallisce():
    """#89: lo storico del calo ha una cache sua (sizes.json e le altre invariate); il passo di controllo non fallisce e
    viene dopo sitemap e pulizia; il fallimento è di un job a parte che parte solo se c'è un calo."""
    text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
    calo = steps_with(text, "tools/importer/calo.json")
    assert len(calo) == 2 and all(paths_of(b) == ["tools/importer/calo.json"] for b in calo)
    assert all("key: importer-calo-${{ github.run_id }}" in b for b in calo)
    assert "restore-keys: importer-calo-" in kinds_of(calo)["restore"]
    assert not any("calo.json" in b for b in steps_with(text, "tools/importer/sizes.json"))
    cleanup = text.split("\n  cleanup:\n", 1)[1].split("\n  avviso-calo:\n", 1)[0]
    assert cleanup.index("sitemap.py build") < cleanup.index("check-drop") and "continue-on-error" not in cleanup.split("id: calo", 1)[1]
    assert "drop: ${{ steps.calo.outputs.drop }}" in cleanup and "report: ${{ steps.calo.outputs.report }}" in cleanup
    job = text.split("\n  avviso-calo:\n", 1)[1]
    assert "needs: cleanup" in job and "needs.cleanup.outputs.drop == 'true'" in job and "exit 1" in job
    assert "working-directory: ." in job, "il job non fa checkout: il working-directory globale non esiste"
    assert "REPORT: ${{ needs.cleanup.outputs.report }}" in job and "${{ needs.cleanup.outputs.report }}" not in job.split("run: |", 1)[1]
    marker = chr(10) + "  cleanup:" + chr(10)
    assert "!inputs.dry_run" in text.split(marker, 1)[1].split("steps:", 1)[0]  # il dry-run salta cleanup, quindi anche il calo


def test_importer_passa_per_il_ritento_e_gli_input_di_prova_valgono_solo_nel_dry_run():
    """Ritento nello stesso job: il comando di run.py è dentro `ci_report.py retry`; l'errore forzato arriva dall'ambiente."""
    text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
    importer = text.split("      - name: Importer\n", 1)[1].split("      - uses: actions/upload-artifact@v6", 1)[0]
    assert "run: >\n          python ci_report.py retry\n          python run.py --regione \"$REGION\"" in importer
    for env in ("REGION: ${{ matrix.region }}", "DRY_RUN: ${{ inputs.dry_run }}", "FORZA_ERRORE: ${{ inputs.forza_errore }}",
                "FORZA_SEMPRE: ${{ inputs.forza_sempre }}", "FORZA_ZERO: ${{ inputs.forza_zero }}"):
        assert env in importer
    assert all(text.count(f"inputs.{i}") == 1 for i in ("forza_errore", "forza_sempre", "forza_zero")), "gli input passano solo per l'ambiente"
    assert re.search(r"(?m)^      forza_errore:\n        description: .+\n        type: string\n        default: \"\"$", text)


def test_senza_stato_scaricato_l_import_gira_ma_non_salva():
    """Il segnaposto rende l'artifact presente anche senza cache: un download fallito vuol dire stato non preparato."""
    all_jobs = jobs(WORKFLOW.read_text(encoding="utf-8"))
    for name in ("stato", "stato-pulizia"):
        body = all_jobs[name]
        assert "mkdir -p tools/importer && touch tools/importer/segnaposto" in body and "working-directory: ." in body
        assert "            tools/importer/segnaposto\n" in body.split("actions/upload-artifact@", 1)[1]
    ok = "steps.stato.outcome == 'success'"
    for name, saves in (("import", 2), ("cleanup", 3)):
        steps = all_jobs[name].split("\n      - ")
        download = next(b for b in steps if "path: ${{ runner.temp }}/stato" in b)
        assert "id: stato\n" in download and "continue-on-error: true" in download
        gated = [b for b in steps if "cache/save@" in b or b.startswith("name: Sitemap\n")]
        assert len(gated) == saves + (name == "cleanup") and all(ok in b for b in gated)
        assert ok not in next(b for b in steps if "python run.py" in b or "cleanup.py" in b)  # si gira anche a freddo
