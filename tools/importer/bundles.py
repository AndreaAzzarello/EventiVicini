"""Bundle: liste di eventi precalcolate, lette dalla webapp al posto delle query sulla collezione events.

Una lettura per documento invece di una per evento. Collezione `bundles` (lettura pubblica, scrittura solo da qui):
  g_<geohash4>   eventi attivi e futuri di una cella di ~39×20 km        (home, mappa, /api/events)
  c_<citySlug>   eventi di una città                                     (/citta)
  sitemap        i 500 eventi che finiscono prima                        (sitemap.xml)
  coverage       copertura di tutte le regioni                           (ricerca luoghi, home senza luogo)
               la webapp usa le liste solo se esiste (finché manca, ripiega sulle query)
Ogni bundle è {json, hash, parts, n}: `json` è una lista di righe con i campi di FIELDS, nell'ordine; sopra MAX_PART
byte continua in `<nome>~1`, `<nome>~2`... Si riscrive solo se l'hash cambia; coverage porta anche `version`, aggiornata a ogni giro e scritta per ultima. FIELDS deve coincidere con
web/src/lib/server/bundles.ts (lo controlla tests/test_bundles.py).

Si parte dal bundle già scritto: un import parziale (--regione) non cancella gli eventi delle altre regioni nelle
celle di confine, e una fonte che oggi non risponde non svuota le sue celle.
Più job scrivono gli stessi bundle (coverage, sitemap, celle di confine, ogni cella o città con un evento manuale): la testa si
scrive solo se non è cambiata dalla lettura, altrimenti si rilegge e si riunisce, fino a TRIES volte (#170).
shortcut: gli eventi creati o approvati dall'admin entrano al prossimo import (sono letti qui ogni volta);
un evento che cambia cella resta anche in quella vecchia fino alla fine (la webapp deduplica per id).
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import time
from collections import defaultdict

from google.api_core.exceptions import Conflict, FailedPrecondition, NotFound

log = logging.getLogger("importer")

COLL = "bundles"
FIELDS = ["id", "title", "startTime", "endTime", "category", "priceType", "venueName", "address", "locality", "city",
          "citySlug", "cityAlt", "province", "region", "lat", "lng", "imageUrl", "tags", "longRunning", "approxLocation",
          "imageMiniUrl", "imagePreviewUrl", "infoUrl", "source", "sourceUrl", "ticketUrl"]  # i campi nuovi vanno in coda: le righe dei bundle già scritti sono più corte e il web le legge lo stesso
NUMBERS = {"startTime", "endTime", "lat", "lng"}
FLAGS = {"longRunning", "approxLocation"}
WEB_TAGS = {"kids", "family", "offsale", "mostra"}  # i tag che la webapp usa; offsale: niente «Acquista» (#169); mostra: badge «Mostra»
LONG_RUNNING_MS = 14 * 86_400_000
CELL = 4
MAX_PART = 700_000  # byte di JSON per documento (limite Firestore 1 MiB)
MAX_COVERAGE = 900_000
SITEMAP_MAX = 500
GET_ALL_CHUNK = 300
BATCH = 400
TRIES = 5  # letture e scritture di un bundle che un altro job sta cambiando
PAUSE = 0.5  # secondi: attesa casuale fino a PAUSE × tentativo
CHANGED = (Conflict, FailedPrecondition, NotFound)  # la testa non è più quella letta (quota e rete si propagano)


def compact(ev: dict) -> list:
    row = []
    for f in FIELDS:
        v = ev.get(f)
        if f == "tags":
            v = [t for t in (v or []) if t in WEB_TAGS]
        elif f == "longRunning":
            v = bool(v) or (ev.get("endTime") or 0) - (ev.get("startTime") or 0) > LONG_RUNNING_MS
        elif f in FLAGS:
            v = bool(v)
        elif f in NUMBERS:
            v = v or 0
        else:
            v = v or ""
        row.append(v)
    return row


def buckets_of(ev: dict) -> list[str]:
    out = []
    if ev.get("geohash"):
        out.append(f"g_{ev['geohash'][:CELL]}")
    if ev.get("citySlug"):
        out.append(f"c_{ev['citySlug']}")
    return out


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def pack(rows: list[list]) -> list[str]:
    """Righe → uno o più JSON da al massimo MAX_PART byte, ordinate per id (hash stabile)."""
    parts: list[list[list]] = [[]]
    size = 2
    for r in sorted(rows, key=lambda r: r[0]):
        n = len(dumps(r).encode()) + 1
        if parts[-1] and size + n > MAX_PART:
            parts.append([])
            size = 2
        parts[-1].append(r)
        size += n
    return [dumps(p) for p in parts]


def digest(parts: list[str]) -> str:
    return hashlib.sha1("\n".join(parts).encode()).hexdigest()[:16]


def read(db, names: list[str]) -> tuple[dict[str, dict], int]:
    """name → {"json": [parti], "hash", "parts", "updateTime"} per i bundle esistenti; più le letture fatte."""
    out: dict[str, dict] = {}
    reads = 0
    docs = [db.collection(COLL).document(n) for n in sorted(set(names))]
    for i in range(0, len(docs), GET_ALL_CHUNK):
        for d in db.get_all(docs[i:i + GET_ALL_CHUNK]):
            reads += 1
            if d.exists:
                x = d.to_dict() or {}
                out[d.id] = {"json": [x.get("json", "[]")], "hash": x.get("hash"), "parts": x.get("parts", 1),
                             "updateTime": d.update_time}
    more = [(n, db.collection(COLL).document(f"{n}~{k}")) for n, b in out.items() for k in range(1, b["parts"])]
    for i in range(0, len(more), GET_ALL_CHUNK):
        chunk = more[i:i + GET_ALL_CHUNK]
        for (n, _), d in zip(chunk, db.get_all([r for _, r in chunk])):
            reads += 1
            out[n]["json"].append((d.to_dict() or {}).get("json", "[]") if d.exists else "[]")
    return out, reads


def rows_of(bundle: dict | None) -> list[list]:
    return [r for p in (bundle["json"] if bundle else []) for r in json.loads(p)]


def intact(bundle: dict) -> bool:
    """False se manca una parte `~k` (read la dà come vuota), il contenuto non corrisponde all'hash della testa o non è JSON."""
    if digest(bundle["json"]) != bundle["hash"]:
        return False
    try:
        return all(isinstance(r, list) and len(r) > 3 for r in rows_of(bundle))
    except (ValueError, TypeError):
        return False


def write_bucket(db, ops: list, name: str, parts: list[str], prev: dict | None, now_ms: int, extra: dict | None = None,
                 guard: bool = False) -> int:
    """Accoda il gruppo di scritture di un bundle se è cambiato; restituisce quante operazioni.

    Ordine nel gruppo: prima le parti `~k`, poi la testa (parts=N), per ultime le cancellazioni delle parti in più: chi legge
    la testa trova sempre le sue parti. `extra`: campi in più nella testa (es. version di coverage).
    guard: la testa si scrive solo se è ancora quella di `prev` (o ancora assente), altrimenti il commit solleva CHANGED; parti e
    testa stanno nello stesso commit, quindi basta la condizione sulla testa.
    """
    h = digest(parts)
    if prev and prev["hash"] == h:
        return 0
    ref = lambda n: db.collection(COLL).document(n)  # noqa: E731
    head = {"json": parts[0], "hash": h, "parts": len(parts), "n": len(json.loads(parts[0])), "updatedAt": now_ms} | (extra or {})
    group = [lambda b, r=ref(f"{name}~{k}"), d={"json": p}: b.set(r, d) for k, p in enumerate(parts) if k]
    if not guard:
        group.append(lambda b, r=ref(name), d=head: b.set(r, d))
    elif prev:
        group.append(lambda b, r=ref(name), d=head: b.update(r, d, option=db.write_option(last_update_time=prev["updateTime"])))
    else:
        group.append(lambda b, r=ref(name), d=head: b.create(r, d))
    group += [lambda b, r=ref(f"{name}~{k}"): b.delete(r) for k in range(len(parts), prev["parts"] if prev else 1)]
    ops.append(group)
    return len(group)


def commit(db, groups: list) -> None:
    """Un gruppo (un bundle) non si spezza tra due batch: se ci sta, entra intero in uno; se da solo supera BATCH, si scrive
    a pezzi nell'ordine del gruppo (parti, poi testa), quindi la testa è sempre l'ultima a diventare visibile."""
    pending: list = []

    def flush():
        if pending:
            b = db.batch()
            for op in pending:
                op(b)
            b.commit()
            pending.clear()

    for group in groups:
        if callable(group):  # operazione singola (sitemap.py)
            group = [group]
        if len(group) > BATCH:
            flush()
            for i in range(0, len(group), BATCH):
                pending.extend(group[i:i + BATCH])
                flush()
            continue
        if len(pending) + len(group) > BATCH:
            flush()
        pending.extend(group)
    flush()


def pause(attempt: int) -> None:
    time.sleep(random.uniform(0, PAUSE * attempt))


def write_events(db, upserts: list[dict], removed: list[dict], now_ms: int, budget: int,
                 strict: bool = False, max_reads: int | None = None, cities: dict | None = None) -> dict:
    """Aggiorna i bundle delle celle, delle città e della sitemap.

    upserts: eventi (campi del documento + id) da inserire o aggiornare; removed: eventi nascosti (id e, se noti,
    geohash/citySlug). Restituisce le letture e le scritture fatte.
    budget: scritture al massimo. max_reads: letture al massimo (None = senza tetto); i bundle oltre il tetto non si leggono
    né si scrivono. Nessuna eccezione: a questo punto gli eventi sono già scritti.
    shortcut: le parti `~k` si contano ma non si troncano (lo sforamento è al più il loro numero); se i bundle a più parti
    diventano tanti, il tetto va calcolato sul campo `parts` delle teste.
    cities (uscita, per la sitemap): slug → righe di ogni c_<slug> scritto o invariato; quelli saltati non compaiono.
    strict (rimuovi_fonte.py, solo rimozioni): un bundle non integro non si scrive né si cancella e finisce in `skipped`,
    come quelli fuori budget o con i tentativi esauriti; uno assente non si crea (ma `sitemap` assente è in `skipped`).
    """
    up: dict[str, dict[str, list]] = defaultdict(dict)  # bucket → id → riga
    gone: dict[str, set[str]] = defaultdict(set)
    for ev in upserts:
        if (ev.get("endTime") or 0) < now_ms:
            continue
        row = compact(ev)
        for b in buckets_of(ev) + ["sitemap"]:
            up[b][ev["id"]] = row
    for ev in removed:
        for b in buckets_of(ev) + ["sitemap"]:
            gone[b].add(ev["id"])
    # priorità se manca un budget: chi ha rimozioni (il prossimo import non le ripete), poi sitemap, celle, città
    order = lambda n: (not gone.get(n), n != "sitemap", n.startswith("c_"), n)  # noqa: E731
    names = list(set(up) | set(gone))
    missed: dict[str, str] = {}  # name → perché non si scrive
    reads = writes = updated = 0
    skipped: list[str] = []
    seen: dict = {}  # strict: updateTime dei bundle a più parti letti non integri
    for attempt in range(1, TRIES + 1):
        names.sort(key=order)
        if max_reads is not None:  # prima di leggere: un bundle non letto sembrerebbe assente
            keep = max(0, max_reads - reads)
            missed |= dict.fromkeys(names[keep:], "budget di letture esaurito")
            names = names[:keep]
        prev, r = read(db, names)
        reads += r
        lost: list[str] = []
        if strict:
            broken = [n for n in names if n in prev and not intact(prev[n])]
            # con più parti può essere un altro job a metà scrittura: rotto davvero se la testa resta la stessa
            lost = [n for n in broken if prev[n]["parts"] > 1 and seen.get(n) != prev[n]["updateTime"]]
            seen |= {n: prev[n]["updateTime"] for n in lost}
            bad = [n for n in broken if n not in lost] + [n for n in names if n == "sitemap" and n not in prev]
            skipped += bad
            names = [n for n in names if n in prev and n not in broken]
        planned: list[tuple[str, list[str], dict | None]] = []
        for name in names:
            rows = {r[0]: r for r in rows_of(prev.get(name)) if r[3] >= now_ms and r[0] not in gone[name]}
            rows |= up[name]
            merged = list(rows.values())
            if name == "sitemap":
                merged = sorted(merged, key=lambda r: (r[3], r[0]))[:SITEMAP_MAX]
            planned.append((name, pack(merged), prev.get(name)))
        updated = updated or len(planned)
        reserved = writes  # comprende i bundle persi: il loro nuovo tentativo ha la precedenza su quelli dopo
        for name, parts, old in planned:
            group: list = []
            cost = write_bucket(db, group, name, parts, old, now_ms, guard=True)
            if reserved + cost > budget:
                missed[name] = "budget di scritture esaurito"
                continue
            reserved += cost
            try:
                commit(db, group)  # un bundle per commit: un conflitto riguarda un solo nome
                writes += cost
            except CHANGED:
                lost.append(name)
                continue
            if cities is not None and name.startswith("c_"):
                cities[name[2:]] = rows_of({"json": parts})
        names = lost
        if not names:
            break
        if attempt < TRIES:
            pause(attempt)
    missed |= dict.fromkeys(names, f"cambiato da un altro job a ogni tentativo ({TRIES})")
    quiet: dict[str, list[str]] = defaultdict(list)  # senza rimozioni: una riga per motivo
    for name, why in missed.items():
        skipped.append(name)
        if gone.get(name):  # il prossimo import non ripete le rimozioni: la riga resterebbe fino a endTime
            log.error("Bundle %s non scritto: %s. Aveva rimozioni: gli eventi tolti possono restare nelle liste fino alla "
                      "loro fine", name, why)
            print(f"::warning title=Bundle non aggiornato::{name}: {why}, rimozioni non applicate", flush=True)
        else:
            quiet[why].append(name)
    for why, ns in quiet.items():
        line = f"{len(ns)} bundle non scritti ({why}): {', '.join(ns[:10])}{'…' if len(ns) > 10 else ''}"
        log.warning("%s", line)
        if why == "budget di scritture esaurito":  # il tetto del job è stretto: si deve vedere in Actions (#172)
            print(f"::warning title=Bundle non aggiornato::{line}", flush=True)
    log.info("Bundle: %d da aggiornare, %d scritture, %d letture", updated, writes, reads)
    return {"reads": reads, "writes": writes} | ({"skipped": skipped} if strict else {})


def write_coverage(db, docs: dict[str, dict], now_ms: int) -> dict:
    """docs: slug regione → documento coverage/{slug}. Unisce con quelli già nel bundle (import parziali).

    `bytes`: dimensione calcolata, anche se oltre MAX_COVERAGE e quindi non scritta (ci_report la mostra nel riepilogo)."""
    reads = 0
    for attempt in range(1, TRIES + 1):
        prev, r = read(db, ["coverage"])
        reads += r
        old = json.loads(prev["coverage"]["json"][0]) if "coverage" in prev else []
        regions = {r["slug"]: r for r in old}
        for slug, d in docs.items():
            regions[slug] = {"slug": slug, "name": d["name"], "comuni": d["comuni"]}
        s = dumps(sorted(regions.values(), key=lambda r: r["name"]))
        size = len(s.encode())
        if size > MAX_COVERAGE:  # resta la copertura di prima, ma con `version` nuova le liste si rileggono (#173)
            log.error("Bundle coverage troppo grande (%d byte, limite %d): resta la copertura precedente, aggiorno solo version",
                      size, MAX_COVERAGE)
            break
        ops: list = []
        # `version` cambia a ogni giro (anche a copertura invariata) ed è l'ultima cosa che il job scrive: la webapp la mette
        # nelle chiavi di cache, quindi una versione nuova è visibile solo a bundle completi.
        writes = write_bucket(db, ops, "coverage", [s], prev.get("coverage"), now_ms, {"version": now_ms}, guard=True)
        if not writes:
            break
        try:
            commit(db, ops)
            return {"reads": reads, "writes": writes, "bytes": size}
        except CHANGED:
            if attempt < TRIES:
                pause(attempt)
    else:
        log.warning("Bundle coverage non scritto: cambiato da un altro job a ogni tentativo (%d)", TRIES)
    return {"reads": reads, "writes": bump_version(db, now_ms), "bytes": size}


def bump_version(db, now_ms: int) -> int:
    """Scrive solo `version` in bundles/coverage (merge, 1 scrittura). Serve agli import parziali (--source): riscrivono i
    bundle delle liste ma non la copertura, e senza una `version` nuova la webapp servirebbe la lista vecchia (chiavi di cache
    `near:`/`city:`) fino a 3 ore. Da chiamare dopo la scrittura dei bundle."""
    commit(db, [[lambda b, r=db.collection(COLL).document("coverage"): b.set(r, {"version": now_ms}, merge=True)]])
    return 1
