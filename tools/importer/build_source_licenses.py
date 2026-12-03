"""Genera web/src/lib/data/fonti-licenze.ts: licenza dei contenuti per host delle fonti attive (#40).

Uso (da tools/importer):  python build_source_licenses.py
Il dettaglio dell'evento nomina la licenza (obbligo CC-BY) leggendo l'host del sourceUrl in questa tabella, senza un campo
nuovo nell'evento. Legge sources/*.csv (non li modifica); include solo le fonti con `stato` = attivo e licenza CC-BY-4.0 o
CC-BY-3.0. Le altre (CC0 di Open Data Hub, già gestito nel web; "non trovata", "non-chiara") restano fuori: dove la
licenza non è nota il sito non scrive nulla. Dopo ogni cambio di `stato` o `licenza` nei CSV rilancia lo script:
test_source_licenses.py e fonti-licenze.test.ts falliscono se il file è rimasto indietro.
È un modulo TypeScript e non un JSON perché i test e2e di Playwright caricano event.ts con Node, che rifiuta un import
JSON senza attributo. Formato: un solo oggetto {"CC-BY-4.0": [host…], "CC-BY-3.0": [host…]} (sintassi JSON valida) tra
`= ` e `;`, host in minuscolo senza "www.", ordinati: lo estrae read_table().
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from urllib.parse import urlparse

SOURCES = Path(__file__).parent / "sources"
OUT = Path(__file__).parents[2] / "web" / "src" / "lib" / "data" / "fonti-licenze.ts"
LICENSES = ("CC-BY-4.0", "CC-BY-3.0")
HEADER = (
    "// Generato da tools/importer/build_source_licenses.py (#40): non modificare a mano, rilancia lo script.\n"
    "// Host delle fonti attive per licenza dei contenuti; lo legge eventSource() in event.ts.\n"
    "export const fontiLicenze: Record<'CC-BY-4.0' | 'CC-BY-3.0', string[]> = "
)


def host_of(url: str) -> str:
    host = (urlparse(url.strip()).hostname or "").lower()
    return host.removeprefix("www.")


def licenses_by_host(sources: Path = SOURCES) -> dict[str, list[str]]:
    """{licenza: [host…]} dalle fonti attive. Sia `sito` sia `url_eventi`: in alcune fonti i due host differiscono."""
    found: dict[str, set[str]] = {lic: set() for lic in LICENSES}
    for path in sorted(sources.glob("*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row["stato"] != "attivo" or row["licenza"] not in found:
                    continue
                for col in ("sito", "url_eventi"):
                    if host := host_of(row[col]):
                        found[row["licenza"]].add(host)
    return {lic: sorted(hosts) for lic, hosts in found.items()}


def read_table(path: Path = OUT) -> dict[str, list[str]]:
    """La tabella scritta nel modulo TypeScript: l'oggetto tra `= ` e il `;` finale è JSON valido."""
    text = path.read_text(encoding="utf-8")
    start = text.index("= {") + 2
    end = text.rindex("};") + 1
    return json.loads(text[start:end])


def main() -> None:
    table = licenses_by_host()
    clash = set(table["CC-BY-4.0"]) & set(table["CC-BY-3.0"])
    if clash:  # un host non può avere due licenze: meglio fermarsi che scegliere
        raise SystemExit(f"host con due licenze diverse: {sorted(clash)}")
    OUT.write_text(HEADER + json.dumps(table, ensure_ascii=False, indent=0) + ";\n", encoding="utf-8", newline="\n")
    print(f"{OUT}: " + ", ".join(f"{lic} {len(h)} host" for lic, h in table.items()))


if __name__ == "__main__":
    main()
