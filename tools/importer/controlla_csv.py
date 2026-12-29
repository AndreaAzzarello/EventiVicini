"""Controllo del commit di ricontrollo (job `pubblica` di recheck-sources.yml), solo libreria standard.

Nei CSV di sources/ si accettano solo cambi di `stato` e `note` su righe già presenti, da da_verificare o candidato a
da_verificare o attivo: sono quelli che fa activate.py.

Uso (dalla radice del repo):  python3 -I tools/importer/controlla_csv.py <base> <commit>
"""

from __future__ import annotations

import csv
import io
import subprocess
import sys

DA = {"da_verificare", "candidato"}
A = {"da_verificare", "attivo"}


def problemi(prima: str, dopo: str) -> list[str]:
    a, b = (list(csv.reader(io.StringIO(t, newline=""), delimiter=";")) for t in (prima, dopo))
    if not a or not b or a[0] != b[0]:
        return ["intestazione diversa"]
    if len(a) != len(b):
        return ["numero di righe diverso"]
    stato, note = a[0].index("stato"), a[0].index("note")
    fissi = lambda r: [v for i, v in enumerate(r) if i not in (stato, note)]  # noqa: E731
    out = []
    for n, (x, y) in enumerate(zip(a[1:], b[1:]), 2):
        if x == y:
            continue
        if not len(x) == len(y) == len(a[0]) or fissi(x) != fissi(y):
            out.append(f"riga {n}: cambiano colonne diverse da stato e note")
        elif x[stato] not in DA or y[stato] not in A:
            out.append(f"riga {n}: stato da {x[stato]!r} a {y[stato]!r}")
    return out


def git(*args: str) -> str:
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], check=True, capture_output=True).stdout.decode("utf-8")


def main(argv: list[str]) -> int:
    base, commit = argv
    files = git("diff", "--name-only", "--no-renames", base, commit, "--", "tools/importer/sources").splitlines()
    bad = [f"{f}: {p}" for f in files if f.endswith(".csv")
           for p in problemi(git("show", f"{base}:{f}"), git("show", f"{commit}:{f}"))]
    for line in bad:
        print(f"::error title=Ricontrollo::{line}: nessun push")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
