"""recheck-sources.yml: quali job vedono il PAT e cosa accetta `pubblica` (testo del workflow, senza dipendenze YAML)."""

import re
from pathlib import Path

WF = (Path(__file__).parents[3] / ".github" / "workflows" / "recheck-sources.yml").read_text(encoding="utf-8").replace("\r\n", "\n")


def jobs() -> dict[str, str]:
    parts = re.split(r"(?m)^  ([a-z]+):\n", WF.split("\njobs:\n", 1)[1])
    return dict(zip(parts[1::2], parts[2::2]))


def test_il_pat_sta_solo_in_verifica_e_pubblica():
    assert [n for n, body in jobs().items() if "secrets.RECHECK_PAT" in body] == ["verifica", "pubblica"]


def test_verifica_non_fa_checkout_ne_usa_azioni():
    verifica = jobs()["verifica"]
    assert "uses:" not in verifica and "permissions: {}" in verifica
    assert "if: ${{ !inputs.dry_run }}" in verifica.split("steps:", 1)[1]  # in dry_run il job riesce senza fare nulla


def test_mac_e_recheck_aspettano_la_verifica():
    assert "needs: verifica\n" in jobs()["mac"]
    recheck = jobs()["recheck"]
    assert "needs: [verifica, mac]" in recheck and "needs.verifica.result == 'success'" in recheck


def test_pubblica_confronta_con_main_senza_rinomini_e_solo_modifiche():
    pubblica = jobs()["pubblica"]
    assert 'diff --raw --no-renames "origin/main...${SHA}"' in pubblica
    assert '"$old" = ":100644" ] && [ "$new" = "100644" ] && [ "$st" = "M" ]' in pubblica


def test_un_diff_fallito_o_vuoto_ferma_la_pubblicazione():
    pubblica = jobs()["pubblica"]
    assert 'diff=$(git -c core.quotepath=off diff --raw --no-renames' in pubblica and '[ -z "$diff" ]' in pubblica
    assert "< <(git" not in pubblica  # in una sostituzione di processo l'errore di git non si vede
    assert pubblica.index('done <<< "$diff"') < pubblica.index('git checkout "$BRANCH"')


def test_pubblica_controlla_i_csv_con_lo_script_di_main():
    pubblica = jobs()["pubblica"]
    call = 'python3 -I tools/importer/controlla_csv.py "$(git merge-base origin/main "$SHA")" "$SHA"'
    assert pubblica.index(call) < pubblica.index('git checkout "$BRANCH"')  # prima del checkout: lo script è quello di main
