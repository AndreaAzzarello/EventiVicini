"""Rimozione su richiesta del titolare degli eventi già pubblicati di una fonte (#167).

Prima si sospende la fonte (`activate.py --sospendi`) e si porta il registro su main: senza, il prossimo import ripubblica.
Gli eventi `scraper` il cui `sourceUrl` sta sul sito della fonte ricevono `removedAt` (cleanup.py li cancella dopo 30 giorni) ed
escono da bundle, «weekend» e sitemap. Gli eventi `manual` e `user` e quelli di altri siti si elencano soltanto.
Un documento non integro (parte mancante, illeggibile) non si riscrive né si cancella: lo script esce con 1 e dice quale.

Uso:  python rimuovi_fonte.py <comune|codice ISTAT>            # dry-run: elenca, non scrive
      python rimuovi_fonte.py <comune|codice ISTAT> --apply    # rimuove
Credenziali: come run.py (FIREBASE_SERVICE_ACCOUNT o GOOGLE_APPLICATION_CREDENTIALS). Anche il dry-run legge Firestore.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime

import bundles
import logsafe
import sitemap
import weekend
from activate import _riga
from geo import slugify
from mapping import ROME
from registry import base_url, host_key, read_rows
from run import MAX_WRITES, commit_in_batches

log = logging.getLogger("importer")
STATI = ("da_verificare", "candidato", "escluso", "attivo", "manuale", "sospeso")
FIELDS = ["source", "title", "startTime", "removedAt", "geohash", "citySlug", "province", "sourceUrl"]


def hosts_of(row: dict) -> set[str]:
    return {host_key(base_url(u)) for u in (row["sito"], row["url_eventi"]) if u.strip()}


def resolve(rows: list[dict], name: str, apply: bool) -> tuple[dict, set[str]]:
    """Riga del registro e host della fonte; ValueError se il nome è ambiguo, il sito è condiviso o (con apply) non è sospesa.

    Il nome si cerca in tutti gli stati: cercando solo tra le sospese, un omonimo passerebbe."""
    row, why = _riga(rows, name, STATI)
    if row is None:
        raise ValueError(why)
    hosts = hosts_of(row)
    if not hosts:
        raise ValueError(f"{name}: la riga non ha un sito")
    shared = [r for r in rows if r is not row and r["stato"] != "sospeso" and hosts & hosts_of(r)]
    if shared:
        others = ", ".join(sorted(f"{r['comune']} {r['codice_istat']} ({r['stato']})" for r in shared))
        raise ValueError(f"sito condiviso con righe non sospese, sospendile prima: {others}")
    if apply and row["stato"] != "sospeso":
        raise ValueError(f"{name}: la fonte è {row['stato']}, non sospeso. Prima activate.py --sospendi (e merge su main), "
                         "altrimenti l'import ripubblica gli eventi")
    return row, hosts


def find(db, row: dict, hosts: set[str]) -> tuple[dict[str, dict], dict[str, dict], dict[str, dict], int]:
    """(da rimuovere, manual e user della fonte, scraper dello stesso comune su altri siti, letture); ognuno id → campi."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    events = db.collection("events")
    reads = 0

    def stream(query):
        nonlocal reads
        docs = list(query.select(FIELDS).stream())
        reads += max(1, len(docs))  # una query vuota costa comunque una lettura
        return {d.id: (d.to_dict() or {}) | {"id": d.id} for d in docs}

    found: dict[str, dict] = {}
    for host in sorted(hosts):
        for prefix in (f"{s}://{w}{host}/" for s in ("https", "http") for w in ("", "www.")):
            found |= stream(events.where(filter=FieldFilter("sourceUrl", ">=", prefix))
                            .where(filter=FieldFilter("sourceUrl", "<", prefix[:-1] + "0")))  # "0" segue "/"
    mine = {i: d for i, d in found.items() if d.get("source") == "scraper" and host_key(d["sourceUrl"]) in hosts}
    kept = {i: d for i, d in found.items() if d.get("source") != "scraper"}
    city = stream(events.where(filter=FieldFilter("citySlug", "==", slugify(row["comune"]))))
    elsewhere = {i: d for i, d in city.items()
                 if d.get("source") == "scraper" and d.get("province") == row["provincia"] and i not in found}
    return mine, kept, elsewhere, reads


def clean_weekend(db, ids: set[str], now_ms: int) -> list[str]:
    """Toglie gli id da bundles/weekend; restituisce i documenti saltati."""
    prev, _ = bundles.read(db, [weekend.NAME])
    old = prev.get(weekend.NAME)
    if old is None or not bundles.intact(old):
        return [weekend.NAME]
    rows = bundles.rows_of(old)
    keep = [r for r in rows if r[0] not in ids]
    if len(keep) != len(rows):
        weekend.write(db, keep, now_ms)
    return []


def _readable_xml(bundle: dict | None) -> bool:
    if bundle is None or bundles.digest(bundle["json"]) != bundle["hash"]:
        return False
    try:
        ET.fromstring(bundle["json"][0].encode())
    except ET.ParseError:
        return False
    return True


def clean_sitemap(db, ids: set[str], now_ms: int) -> list[str]:
    """Toglie gli id dalle pagine bundles/sm_*. Tutto o niente: se ne manca una o non si legge, nessuna si scrive o si
    cancella (sitemap.write elimina le pagine che non riceve). Restituisce i documenti saltati."""
    index, _ = bundles.read(db, ["sm_index"])
    if not _readable_xml(index.get("sm_index")):
        return ["sm_index"]
    count = index["sm_index"]["json"][0].count("sitemap-eventi-")
    names = ["sm_luoghi"] + [f"sm_eventi_{n}" for n in range(1, count + 1)]
    pages, _ = bundles.read(db, names)
    if bad := [n for n in names if not _readable_xml(pages.get(n))]:
        return bad
    docs = {"sm_index": index["sm_index"]["json"][0], "sm_luoghi": pages["sm_luoghi"]["json"][0]}
    ends = tuple(f"-{i}</loc></url>" for i in ids)
    for n in names[1:]:
        lines = pages[n]["json"][0].split("\n")
        docs[n] = "\n".join(x for x in lines if not ("/eventi/" in x and x.endswith(ends)))
    sitemap.write(db, docs, now_ms)
    return []


def remove(db, mine: dict[str, dict], now_ms: int, max_writes: int = MAX_WRITES) -> list[str]:
    """removedAt, bundle, weekend, sitemap e per ultima la versione. Restituisce i documenti (o passi) non aggiornati.

    Si passano ai bundle anche gli eventi già nascosti: un rilancio ripara un giro interrotto."""
    todo = [i for i, d in mine.items() if not d.get("removedAt")]
    if len(todo) > max_writes:
        raise ValueError(f"{len(todo)} eventi da nascondere, oltre il tetto di {max_writes} scritture: non scrivo")
    events = db.collection("events")
    commit_in_batches(db, [lambda b, r=events.document(i): b.update(r, {"removedAt": now_ms}) for i in todo])
    ids = set(mine)
    failed: list[str] = []
    for label, step in (
            ("bundle", lambda: bundles.write_events(db, [], list(mine.values()), now_ms, max_writes - len(todo),
                                                    strict=True)["skipped"]),
            (weekend.NAME, lambda: clean_weekend(db, ids, now_ms)),
            ("sitemap XML", lambda: clean_sitemap(db, ids, now_ms)),
            ("version", lambda: bundles.bump_version(db, now_ms) and [])):  # sempre: quanto rimosso deve vedersi
        try:
            failed += step()
        except Exception as e:  # un passo non riuscito (quota, rete) non ferma gli altri
            log.error("%s: %s: %s", label, type(e).__name__, e)
            failed.append(label)
    return failed


def show(title: str, docs: dict[str, dict]) -> None:
    print(f"\n{title}: {len(docs)}")
    for d in sorted(docs.values(), key=lambda d: (d.get("startTime") or 0, d["id"])):
        start = datetime.fromtimestamp((d.get("startTime") or 0) / 1000, ROME)
        hidden = " [già nascosto]" if d.get("removedAt") else ""
        print(f"  {start:%d/%m/%Y}  {d['id']}  {(d.get('title') or '')[:70]}{hidden}")


def main(argv: list[str] | None = None, db=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("fonte", help="comune (slug) o codice ISTAT, come activate.py --sospendi")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="elenca senza scrivere (è il comportamento normale)")
    mode.add_argument("--apply", action="store_true", help="rimuove davvero")
    args = p.parse_args(argv)
    logsafe.setup()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        row, hosts = resolve(read_rows(), args.fonte, args.apply)
    except ValueError as e:
        p.error(f"niente di fatto. {e}")
    if db is None:
        from db import client

        db = client()
    mine, kept, elsewhere, reads = find(db, row, hosts)
    print(f"{row['comune']} ({row['provincia']}, {row['codice_istat']}), stato {row['stato']}, siti: {', '.join(sorted(hosts))}")
    show("Eventi da rimuovere", mine)
    show("Eventi manuali o degli utenti dallo stesso sito (non toccati, si gestiscono in /admin)", kept)
    show("Eventi dello stesso comune da altri siti (non toccati)", elsewhere)
    print(f"\nLetture: {reads}")
    if not args.apply:
        print("Dry-run: nessuna scrittura." + ("" if row["stato"] == "sospeso" else " La fonte non è sospesa: --apply rifiuta."))
        return 0
    if not mine:
        return 0
    try:
        failed = remove(db, mine, int(time.time() * 1000))
    except ValueError as e:
        log.error("%s", e)
        return 1
    if failed:
        log.error("NON aggiornati: %s. Gli eventi hanno già removedAt. Rilancia: python rimuovi_fonte.py %s --apply. Se l'errore "
                  "resta, lancia da Actions «Import eventi» per tutte le regioni (ricostruisce i documenti mancanti), poi "
                  "rilancia. Un g_, c_ o sitemap illeggibile va prima eliminato dalla console Firebase: l'import non lo rilegge.",
                  ", ".join(failed), args.fonte)
        return 1
    print(f"Rimossi {len(mine)} eventi. Ora lancia l'import della regione da Actions (copertura e parti della sitemap).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
