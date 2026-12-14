"""#54, blocco 3: download dei dati del Mac nel job import. Mai un errore dell'import; permessi e segreti nel posto giusto."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import ci_report  # noqa: E402

WORKFLOW = Path(__file__).parents[3] / ".github" / "workflows" / "import-events.yml"


def art(run_id, created="2026-12-14T07:05:24Z", expired=False, branch="main", head_repo=1, repo=1):
    return {"id": run_id * 10, "expired": expired, "created_at": created,
            "workflow_run": {"id": run_id, "head_branch": branch, "head_repository_id": head_repo, "repository_id": repo}}


class FakeGh:
    def __init__(self, artifacts=None, fail=None, files=("a.json", "b.json"), fail_download=None):
        self.artifacts, self.fail, self.files, self.fail_download, self.calls = artifacts, fail, files, fail_download, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        assert cmd[0] == "gh"
        if cmd[1] == "api":
            if self.fail:
                raise subprocess.CalledProcessError(1, cmd, stderr=self.fail)
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"artifacts": self.artifacts}), stderr="")
        if self.fail_download:
            raise subprocess.CalledProcessError(1, cmd, stderr=self.fail_download)
        dest = Path(cmd[cmd.index("-D") + 1])
        dest.mkdir(parents=True, exist_ok=True)
        for f in self.files:
            (dest / f).write_text("{}", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


@pytest.fixture
def out(tmp_path, monkeypatch):
    f = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(f))
    monkeypatch.setenv("GITHUB_REPOSITORY", "AndreaAzzarello/EventiVicini")
    return f


def no_output(out):
    return not out.exists() or out.read_text(encoding="utf-8") == ""


def test_scarica_l_artifact_piu_recente_non_scaduto_di_main_e_scrive_dir(tmp_path, monkeypatch, out, capsys):
    # 14/12: l'ultimo run riuscito (la riserva) non ha artifact; quelli dei run precedenti sì
    gh = FakeGh(artifacts=[art(10, "2026-12-12T07:03:30Z"), art(30, "2026-12-14T07:05:24Z"), art(20, "2026-12-13T15:33:36Z")])
    monkeypatch.setattr(ci_report.subprocess, "run", gh)
    dest = tmp_path / "fonti-mac"
    assert ci_report.mac_artifact(dest) is True
    assert "actions/artifacts?name=fonti-mac" in gh.calls[0][2] and "workflows/" not in gh.calls[0][2]
    assert gh.calls[1][:3] == ["gh", "run", "download"] and "30" in gh.calls[1] and "fonti-mac" in gh.calls[1]
    assert out.read_text(encoding="utf-8") == f"dir={dest}\n"
    assert "Dati del Mac: run 30 del 2026-12-14T07:05:24Z, 2 file di fonti" in capsys.readouterr().out


def test_artifact_scaduto_di_altro_branch_o_di_fork_si_ignora_e_vale_il_valido_piu_vecchio(tmp_path, monkeypatch, out):
    gh = FakeGh(artifacts=[art(50, "2026-12-14T09:00:00Z", expired=True), art(40, "2026-12-14T08:00:00Z", branch="altro"),
                           art(45, "2026-12-14T07:30:00Z", branch="main", head_repo=2, repo=1), art(10, "2026-12-12T07:00:00Z")])
    monkeypatch.setattr(ci_report.subprocess, "run", gh)
    assert ci_report.mac_artifact(tmp_path / "x") is True
    assert "10" in gh.calls[1]


@pytest.mark.parametrize("artifacts,cause", [
    ([], "nessun artifact fonti-mac pubblicato"),
    ([art(1, expired=True, created="2026-12-10T07:00:00Z")], "scaduti (l'ultimo del 2026-12-10"),
    ([art(1, branch="feature"), art(2, head_repo=9)], "solo da branch diversi da main o da fork"),
])
def test_nessun_artifact_valido_dice_la_causa_e_non_scrive_dir(tmp_path, monkeypatch, out, capsys, artifacts, cause):
    gh = FakeGh(artifacts=artifacts)
    monkeypatch.setattr(ci_report.subprocess, "run", gh)
    assert ci_report.mac_artifact(tmp_path / "x") is False
    text = capsys.readouterr().out
    assert text.startswith("::warning::Dati del Mac non scaricati (") and cause in text and "restano saltate" in text
    assert len(gh.calls) == 1 and no_output(out)  # nessun download


def test_errore_di_rete_riporta_la_causa_su_una_riga(tmp_path, monkeypatch, out, capsys):
    monkeypatch.setattr(ci_report.subprocess, "run", FakeGh(fail="gh: HTTP 502: Bad Gateway\nseconda riga ::error::x"))
    assert ci_report.mac_artifact(tmp_path / "x") is False
    text = capsys.readouterr().out
    assert "API GitHub: gh: HTTP 502: Bad Gateway" in text and "seconda riga" not in text and text.count("\n") == 1
    assert no_output(out)


def test_download_fallito_riporta_run_e_causa(tmp_path, monkeypatch, out, capsys):
    monkeypatch.setattr(ci_report.subprocess, "run", FakeGh(artifacts=[art(7)], fail_download="artifact expired"))
    assert ci_report.mac_artifact(tmp_path / "x") is False
    assert "download dal run 7 non riuscito: artifact expired" in capsys.readouterr().out
    assert no_output(out)


def test_risposta_strana_non_ferma_l_import(tmp_path, monkeypatch, out, capsys):
    for body in ("non json", "[1]", '{"artifacts": "x"}', '{"artifacts": [1]}'):
        monkeypatch.setattr(ci_report.subprocess, "run", lambda cmd, b=body, **kw: subprocess.CompletedProcess(cmd, 0, stdout=b, stderr=""))
        assert ci_report.mac_artifact(tmp_path / "x") is False
        text = capsys.readouterr().out
        assert "::warning::" in text and "risposta di GitHub non valida" in text and "scaduti" not in text


def test_senza_id_del_repo_l_artifact_non_vale():
    a = {"expired": False, "created_at": "2026-12-14T07:00:00Z", "workflow_run": {"id": 1, "head_branch": "main"}}
    assert ci_report.pick_mac_artifact([a])[0] is None


def test_solo_scarica_fonti_pubblica_fonti_mac():
    """Il filtro è sul nome dell'artifact: chi altro lo pubblicasse verrebbe scaricato dall'import."""
    producers = [f.name for f in WORKFLOW.parent.glob("*.yml") if re.search(r"(?m)^\s+name: fonti-mac\s*$", f.read_text(encoding="utf-8"))
                 and "upload-artifact" in f.read_text(encoding="utf-8")]
    assert producers == ["scarica-fonti.yml"]


def test_il_comando_esce_sempre_con_0(tmp_path, monkeypatch, out):
    monkeypatch.setattr(ci_report.subprocess, "run", FakeGh(fail="boom"))
    assert ci_report.main(["mac-artifact", str(tmp_path / "x")]) == 0


def steps(job: str) -> list[str]:
    text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
    body = re.split(rf"(?m)^  {job}:\n", text)[1]
    body = re.split(r"(?m)^  [a-z]+:\n", body)[0]
    return re.split(r"(?m)^      - ", body)


def test_actions_read_solo_nel_job_import_e_senza_segreti_nel_passo_di_download():
    text = WORKFLOW.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert len(re.findall(r"(?m)^\s+actions: read$", text)) == 2  # guard (già c'era) e import
    top = text.split("\njobs:")[0]
    assert "contents: read" in top and "actions: read" not in top
    job_import = re.split(r"(?m)^  import:\n", text)[1].split("\n  cleanup:")[0]
    assert "permissions:\n      contents: read\n      actions: read" in job_import
    mac = next(s for s in steps("import") if "Dati del Mac mini" in s)
    assert "FIREBASE_SERVICE_ACCOUNT" not in mac and "TICKETMASTER" not in mac and "continue-on-error: true" in mac
    assert "python ci_report.py mac-artifact fonti-mac" in mac and "id: mac" in mac
    importer = next(s for s in steps("import") if "name: Importer" in s)
    assert 'MAC_DIR: ${{ steps.mac.outputs.dir }}' in importer and '${MAC_DIR:+--fonti-mac "$MAC_DIR"}' in importer


def test_il_passo_del_mac_viene_prima_dell_importer_e_la_cache_non_cambia():
    names = [re.search(r"name: (.+)", s).group(1) for s in steps("import") if "name:" in s.split("\n")[0] + "\n" + s and re.search(r"name: (.+)", s)]
    assert names.index("Dati del Mac mini") < names.index("Importer")
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "fonti-mac" not in text.split("- name: Dati del Mac mini")[0]  # nessun percorso nuovo nelle cache


def test_riepilogo_distingue_file_di_fonti_e_liveness(tmp_path, monkeypatch, out, capsys):
    """#70: il 17/11 «31 file» non diceva che _liveness.json era vuoto."""
    (tmp_path / "x").mkdir()
    files = [f"f{i}.json" for i in range(3)]

    def fake(cmd, **kw):
        r = FakeGh(artifacts=[art(7, "2026-11-17T06:45:45Z")], files=files)(cmd, **kw)
        if cmd[1] != "api":
            (Path(cmd[cmd.index("-D") + 1]) / "_liveness.json").write_text(
                json.dumps({"version": 1, "checkedAt": "2026-11-17T06:46:07+00:00", "results": {"u": "gone", "v": "online"}}), encoding="utf-8")
        return r
    monkeypatch.setattr(ci_report.subprocess, "run", fake)
    assert ci_report.mac_artifact(tmp_path / "x" / "m") is True
    assert "3 file di fonti + _liveness.json (2 verdetti, generato alle 06:46 UTC)" in capsys.readouterr().out


def test_riepilogo_liveness_assente_o_illeggibile(tmp_path):
    for n in ("a", "b"):
        (tmp_path / f"{n}.json").write_text("{}", encoding="utf-8")
    assert ci_report.describe_mac_dir(tmp_path) == "2 file di fonti, _liveness.json assente"
    (tmp_path / "_liveness.json").write_text("{", encoding="utf-8")
    assert ci_report.describe_mac_dir(tmp_path) == "2 file di fonti, _liveness.json illeggibile"
    (tmp_path / "_liveness.json").write_text(json.dumps({"checkedAt": "2026-11-17T06:46:07+00:00", "results": {}}), encoding="utf-8")
    assert ci_report.describe_mac_dir(tmp_path) == "2 file di fonti + _liveness.json (0 verdetti, generato alle 06:46 UTC)"
