"""Importer degli eventi pubblici dai siti dei Comuni (fonti in adapters/).

Uso:  python run.py --dry-run            # stampa senza scrivere
      python run.py                      # upsert su Firestore + pulizia scaduti
      python run.py --source modena      # una sola fonte
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from collections.abc import Callable
from typing import NamedTuple
from urllib.parse import urlsplit

import httpx
from concurrent.futures import ThreadPoolExecutor

import bundles
import clusters
import detailmemo
import logsafe
import sourcehealth
import unreachable
import manifest
from adapters import SOURCES, Adapter, fallback_place, has_sessions, is_from_file, is_regional, with_file_sources
from geo import PROVINCES, enrich, in_viewbox, slugify
import fetch as httpfetch  # `fetch` è anche una funzione locale di collect()
from fetch import CONNECT_FAILED
from geocode import Geocoder
from liveness import LiveChecker, read_mac_results
from netcluster import NetGate, interleave
from meter import BudgetExceeded, SourceMeter
from mapping import IMAGE_FIELDS, ROME, clean_images, content_hash, dedupe_key, html_to_text, is_long_running, one_line
from registry import USER_AGENT, host_key, read_authorizations, read_rows
from relevance import exclusion_reason

HERE = Path(__file__).parent
WORKERS = 4  # fonti scaricate in parallelo
#: fonti la cui autorizzazione scritta non comprende le immagini (autorizzazioni.csv)
NO_IMAGES = {slugify(a["comune"]) for a in read_authorizations().values() if a["immagini"] != "si"}
METER = SourceMeter()
# 5 s tagliava host che col vecchio timeout di 30 s funzionavano (dry-run del 3/11: Veroli, Casorate Sempione...); i morti ora costano 15 s, una volta
CONNECT_TIMEOUT = 15
IP_INTERVAL = 1.0  # secondi tra due richieste allo stesso IP (host diversi sullo stesso hosting contano insieme)
SUBNET_CONCURRENCY = 2  # richieste in volo nella stessa subnet (/24): i 4 worker non si concentrano su un fornitore
SOURCE_BUDGET = 600  # secondi per fonte: una fonte sana ha impiegato da 41 a 223 s (Albiano d'Ivrea, prova del 3/11); da tarare sul riepilogo "Fonti più lente"
log = logging.getLogger("importer")


class Got(NamedTuple):
    """Esito del download di una fonte; kind: "" | "connect" (host che non risponde) | "parked" (saltata, attesa in corso) | "budget" (tempo esaurito)."""
    found: list[dict]
    error: str | None
    seconds: float
    requests: int
    kind: str = ""


def hold_zero_regions(names: list[str], events: dict, stats: dict[str, dict], process: Callable, today: date, health: dict,
                      reread_wait: float | None, yesterday_of: Callable[[str], int | None] | None,
                      held_out: dict[str, dict] | None) -> None:
    """Regioni a zero eventi in totale: rilettura senza cache, poi «tenute» o no (vedi collect). Aggiorna anche il registro per regione."""
    by_region: dict[str, list[str]] = {}
    for n in names:
        by_region.setdefault(slugify(SOURCES[n].region), []).append(n)
    ieri: dict[str, int | None] = {}

    def before(slug: str) -> int | None:
        if slug not in ieri:
            ieri[slug] = yesterday_of(slug) if yesterday_of else None
        return ieri[slug]

    def totals() -> Counter:
        return Counter(e["importRegion"] for e in events.values())

    # senza yesterday_of (chi chiama collect() a mano) non si sa se ieri c'erano eventi: nessuna rilettura e nessuna regione tenuta
    zero = [r for r in by_region if yesterday_of and not totals()[r] and (before(r) is None or before(r) > 0)]
    answered = [n for r in zero for n in by_region[r] if stats[n]["error"] is None]
    if answered and reread_wait is not None:
        log.warning("Regioni a zero eventi (%s): rileggo %d fonti senza cache tra %d s", ", ".join(zero), len(answered), reread_wait)
        time.sleep(reread_wait)
        httpfetch.FRESH = True
        try:
            process(answered, probe=False, rereading=True)
        finally:
            httpfetch.FRESH = False
        now_total = totals()
        for r in zero:
            for n in by_region[r]:
                if n in answered:
                    stats[n]["reread"] = "recuperata" if now_total[r] else "vuota"
            log.info("%s: rilettura %s", r, "recuperata" if now_total[r] else "ancora a zero eventi")
    now_total = totals()
    for r in zero:
        if now_total[r]:
            continue
        days = sourcehealth.region_zero_days(health, r, today)
        if days >= HOLD_DAYS:
            log.error("%s: a zero eventi da %d giorni (soglia %d): non tengo più quelli di ieri", r, days, HOLD_DAYS)
            continue
        for n in by_region[r]:
            stats[n]["held"] = True
            if stats[n]["error"] is None:
                stats[n]["error"] = HELD_ERROR
        if held_out is not None:
            held_out[r] = {"before": before(r) or 0, "days": days, "left": HOLD_DAYS - 1 - days}
        log.warning("%s: a zero eventi (giorno %d di %d), ieri %s: tengo gli eventi di ieri, le fonti contano come saltate",
                    r, days, HOLD_DAYS, "sconosciuto" if before(r) is None else before(r))
    sourcehealth.update_regions(health, {r: now_total[r] for r in by_region}, today)


def zero_reason(health: dict | None, slug: str, today: date) -> str:
    """Perché una regione a zero eventi non si «tiene»: da quanti giorni è a zero, o che non risulta mai avuta (registro e Firestore)."""
    if ((health or {}).get("regions") or {}).get(slug, {}).get("zeroSince") and sourcehealth.region_last_events(health, slug):
        return f"a zero da {sourcehealth.region_zero_days(health, slug, today)} giorni (soglia {HOLD_DAYS})"
    return "mai avuto eventi, o nessun dato su ieri"


def zero_outcome(regions: list[str], names: list[str], stats: dict[str, dict], health: dict | None, today: date) -> tuple[int, list[str]]:
    """Esito di un import senza nemmeno un evento (regioni non «tenute»): (codice di uscita, righe). Le righe che iniziano con «::»
    sono annotazioni del workflow (stdout), le altre errori di log.

    Codice 1 (come sempre: arriva prima di ogni scrittura, il job lo ritenta) se almeno una fonte di quelle regioni ha un errore: rete,
    HTTP, adapter, robots non raggiungibile, host parcheggiato o subnet giù, tempo esaurito, dati del Mac assenti o non freschi.
    Codice 0 con un solo avviso se tutte hanno risposto e semplicemente non hanno eventi futuri (Molise: Montelongo e Provvidenti).
    Nessuna scrittura in entrambi i casi; la conservazione degli eventi (HOLD_DAYS) è già decisa prima, in hold_zero_regions."""
    why = ", ".join(f"{r}: {zero_reason(health, r, today)}" for r in regions)
    # una fonte senza stato non ha dimostrato di rispondere: conta come errore, mai come «ok senza eventi»
    failing = sorted(n for n in names if slugify(SOURCES[n].region) in regions and (n not in stats or stats[n].get("error")))
    if failing:
        detail = "; ".join(f"{n} ({str(stats.get(n, {}).get('error') or 'nessun esito')[:80]})" for n in failing[:5]) + ("…" if len(failing) > 5 else "")
        return 1, [f"Nessun evento raccolto: controlla le fonti ({why}); {fonti(len(failing))} in errore: {detail}"]
    answered = sum(1 for n in names if slugify(SOURCES[n].region) in regions)
    one = "ha risposto" if answered == 1 else "hanno risposto"
    msg = (f"{', '.join(regions)}: 0 eventi, {'la fonte' if answered == 1 else f'tutte le {answered} fonti'} {one} senza errori e senza "
           f"eventi futuri ({why if len(regions) > 1 else zero_reason(health, regions[0], today)}). Nessuna scrittura, nessun ritento.")
    return 0, [f"::warning title=Import: regione a zero eventi::{msg}"]


def fonti(n: int) -> str:
    """«1 fonte», «5 fonti»: per i messaggi in cui il numero può essere uno."""
    return f"{n} fonte" if n == 1 else f"{n} fonti"


def parkable_host(source: Adapter) -> str | None:
    """Host da ricordare nello stato degli host irraggiungibili: solo i siti dei Comuni. Le fonti regionali sono API uniche e quelle
    lette da file (Mac) non fanno richieste: non si parcheggiano."""
    return None if is_regional(source) or is_from_file(source) else urlsplit(source.base).netloc


def fetch_source(name: str, client: httpx.Client, now: datetime, horizon_days: int, source_budget: float | None) -> Got:
    """Scarica una fonte (solo rete) e ne classifica l'esito: "connect" se l'host non risponde, "budget" se il tempo è finito; qualunque
    altra eccezione diventa un errore della sola fonte. Le fonti regionali (API uniche) non hanno il budget di tempo. Scrive la riga di
    log subito: lo stdout del job si legge mentre gira. Può girare in parallelo (un host per fonte, 1 richiesta/s ciascuno)."""
    source = SOURCES[name]
    METER.start(None if is_regional(source) else source_budget)
    kind = ""
    try:
        found, error = list(source.events(client, now, horizon_days)), None
    except httpx.HTTPError as e:
        found, error = [], logsafe.redact(str(e)) or type(e).__name__
        kind = "connect" if isinstance(e, CONNECT_FAILED) else ""
    except BudgetExceeded as e:
        found, error, kind = [], f"saltata: {e}", "budget"
    except Exception as e:  # un bug o una pagina anomala in una fonte non deve fermare le altre
        log.exception("%s: errore imprevisto", name)
        found, error = [], logsafe.redact(f"{type(e).__name__}: {e}")
    seconds, requests = METER.stop()
    log.info("%s: %s s, %d richieste, %s", name, f"{seconds:.1f}".replace(".", ","), requests,
             f"errore ({error[:120]})" if error else f"ok, {len(found)} eventi grezzi")
    return Got(found, error, seconds, requests, kind)


def update_host(state: dict[str, dict], host: str, got: Got, today: date, late: bool) -> None:
    """Aggiorna lo stato degli host con l'esito della fonte (nel thread principale). Una fonte saltata senza rete ("parked") o per
    subnet giù ("cluster") non cambia nulla; una risposta azzera la scala; solo una connessione fallita la fa avanzare, e non nel giro
    finale (late), che non la fa avanzare una seconda volta nello stesso giorno."""
    if got.kind in ("parked", "cluster"):
        return
    if got.error is None:
        unreachable.ok(state, host)
    elif got.kind == "connect" and not late:
        unreachable.fail(state, host, today, got.error)


REREAD_WAIT = 60  # attesa prima della rilettura di una regione a zero eventi
LATE_WAIT = 600  # secondi, dall'ultimo fallimento di connessione, prima del giro finale (si attende solo il residuo)
LATE_MAX = 40  # fonti al massimo nel giro finale
LATE_BUDGET = 900  # secondi massimi del giro finale (dopo l'attesa): scaduti, non si avviano altre fonti
LATE_CHUNK = 4  # fonti per blocco: se un blocco fallisce tutto nella stessa subnet, il resto di quella subnet non si tenta
HOLD_DAYS = 3  # giorni consecutivi a zero eventi, oggi compreso, oltre i quali una regione che ieri ne aveva non si «tiene» più: exit 1
HELD_ERROR = "nessun evento anche alla rilettura: tengo quelli di ieri"


def collect(client: httpx.Client, geocoder: Geocoder, names: list[str], now: datetime,
            horizon_days: int, stats: dict[str, dict] | None = None, excluded: list[dict] | None = None,
            retry_wait: float | None = None, unreachable_state: dict[str, dict] | None = None,
            source_budget: float | None = None, health: dict | None = None, reread_wait: float | None = None,
            yesterday_of: Callable[[str], int | None] | None = None, held_out: dict[str, dict] | None = None,
            force_zero: tuple[str, bool] | None = None, late_wait: float | None = None) -> list[dict]:
    """stats (opzionale): per fonte {"events", "skipped", "excluded", "error"}; "error" None = la fonte ha risposto.
    excluded (opzionale): riceve le pagine scartate dal filtro anti-avvisi, {"id", "title", "reason", "source", "region"}.
    retry_wait (opzionale): a fine giro le fonti che non hanno risposto si riprovano una volta dopo tanti secondi; in stats
    compaiono "retry" ("ok" o "fallito") e "first_error".
    unreachable_state (opzionale, vedi unreachable.py): gli host che non rispondono si saltano finché non scade l'attesa
    (stats "parked") e si aggiornano con l'esito di oggi; chi fallisce la connessione ("connect") non va al secondo giro.
    source_budget (opzionale): secondi concessi a ciascuna fonte dei Comuni; oltre, la fonte è saltata ("budget"), con gli eventi
    letti fin lì scartati: la copertura di ieri resta valida e non si riprova nello stesso giro.
    health (opzionale, vedi sourcehealth.py): si aggiorna con l'esito di ogni fonte, con le interruzioni di rete risolte e con gli
    eventi per regione.
    Regione a zero eventi in totale (e ieri ne aveva, o non si sa): reread_wait (opzionale) rilegge una volta, dopo tanti secondi e senza
    cache (fetch.FRESH), le sue fonti che avevano risposto; se resta a zero la regione si «tiene»: le sue fonti hanno stats "error" e
    "held", quindi valgono come fonti saltate (gli eventi di ieri restano, copertura mantenuta, nessun removedAt). Si tiene per
    meno di HOLD_DAYS giorni consecutivi; held_out riceve {regione: {before, days, left}}. yesterday_of(slug) → eventi di ieri
    (None = sconosciuto, vale «ne aveva»; 0 = mai avuti: la regione non si tiene). Senza `health` (prove con --source) niente di tutto questo.
    force_zero = (regione, sempre): solo prova in dry-run, scarta gli eventi della regione al primo giro (anche alla rilettura con sempre).
    late_wait (opzionale, serve unreachable_state): giro finale per le fonti dei Comuni che hanno fallito la connessione («connect»:
    ConnectError, ConnectTimeout, reset in handshake) e che il secondo giro non riprova. Si aspetta fino a late_wait secondi dall'ultimo
    fallimento, poi si riprovano al massimo LATE_MAX fonti, a blocchi di LATE_CHUNK e per non più di LATE_BUDGET secondi, con gli stessi
    limiti per IP e subnet e robots.txt riletto (ogni events() crea il suo Fetcher). Un blocco che fallisce tutto nella stessa subnet
    esclude il resto di quella subnet. Anche le subnet dichiarate giù in questo giro (cluster) hanno il loro giro finale: dopo l'attesa si
    riprovano le due sentinelle; se una risponde la subnet è di nuovo in gioco e il resto del gruppo si tenta come le altre (stessi
    limiti di tempo e di blocco, senza LATE_MAX); se nessuna risponde le fonti restano «cluster» fino al prossimo import.
    Succede prima di ogni scrittura su Firestore. Lo stato degli host non avanza due volte nello
    stesso giorno: il fallimento del primo giro vale anche per il giro finale, un successo lo azzera. In stats: "late" ("ok",
    "fallito", "non tentata") e "first_error".
    """
    events: dict[tuple, dict] = {}
    owner: dict[tuple, str] = {}  # chiave di deduplica → fonte che ha tenuto l'evento
    stats = {} if stats is None else stats
    fail_at: dict[str, float] = {}  # fonte → istante dell'ultimo fallimento di connessione (per l'attesa del giro finale)
    down_nets: dict[str, tuple[list[str], list[str]]] = {}  # subnet dichiarata giù in questo giro → (fonti del gruppo, sentinelle)

    METER.attach(client)
    today = now.date()

    def host_of(name: str) -> str | None:
        """Host da ricordare (vedi parkable_host); senza stato degli host (prove con --source) nessuno."""
        a = SOURCES[name]
        return None if unreachable_state is None else parkable_host(a)

    def fetch(name: str, force: bool = False) -> Got:
        """Solo rete (un host per fonte, 1 richiesta/s ciascuno): può girare in parallelo. force: le sentinelle di un cluster
        si provano anche se il loro host è parcheggiato."""
        host = host_of(name)
        if host and not force and not unreachable.due(unreachable_state, host, today):
            h = unreachable_state[host]
            return Got([], f"host irraggiungibile ({h['fails']} tentativi falliti, {h['reason']}): riprovo dal "
                           f"{unreachable.retry_on(unreachable_state, host):%d/%m}", 0.0, 0, "parked")
        got = fetch_source(name, client, now, horizon_days, source_budget)
        if got.kind == "connect":
            fail_at[name] = time.monotonic()
        return got

    def subnet_back(sub: str, group: list[str]) -> None:
        """La subnet risponde: toglie la voce di «giù» (registrando l'interruzione risolta) e azzera i parcheggi dei suoi host."""
        parked = [h for h in clusters.parked_hosts(group, host_of, unreachable_state)]
        back = clusters.mark_up(unreachable_state, sub)
        if back and health is not None:
            sourcehealth.record_outage(health, sub, back, today)
        if clusters.should_release(back, parked):
            clusters.release(unreachable_state, parked)
            log.warning("Rete: %s risponde (%s), azzero i parcheggi di %d host", sub,
                        f"era giù dal {date.fromisoformat(back):%d/%m}" if back else "molti host erano fermi", len(parked))

    def probe_clusters(batch: list[str]) -> dict[str, Got]:
        """Sentinelle per subnet (vedi clusters.py). Restituisce gli esiti già pronti: le sentinelle e, per le subnet giù, tutte le
        altre fonti del gruppo, che non si tentano né si parcheggiano. Senza limiti di rete o senza stato degli host non fa nulla."""
        gate = httpfetch.DEFAULT_GATE
        if gate is None or unreachable_state is None:
            return {}
        cand = [n for n in batch if host_of(n)]
        subnet = {n: gate.net.subnet(host_of(n)) for n in cand}  # già risolte da process()
        grouped = clusters.groups(cand, subnet.get)
        chosen = {s: clusters.pick_canaries(g, host_of, unreachable_state, last_ok=lambda n: sourcehealth.last_ok(health, n))
                  for s, g in grouped.items()}
        chosen = {s: c for s, c in chosen.items() if len(c) == clusters.CANARIES}
        sentinels = [n for c in chosen.values() for n in c]
        if not sentinels:
            return {}
        with ThreadPoolExecutor(WORKERS) as pool:
            tried = dict(zip(sentinels, pool.map(lambda n: fetch(n, force=True), sentinels)))
        pre: dict[str, Got] = {}
        for sub, canaries in chosen.items():
            group = grouped[sub]
            if clusters.is_down([tried[n].kind for n in canaries]):
                since = clusters.mark_down(unreachable_state, sub, today, tried[canaries[0]].error or "", len(group))
                why = (f"rete del fornitore non raggiungibile ({sub}, {len(canaries)} sentinelle senza risposta, "
                       f"dal {date.fromisoformat(since):%d/%m}): riprovo al prossimo import")
                down_nets[sub] = (group, canaries)
                for n in group:
                    pre[n] = tried[n]._replace(kind="cluster") if n in tried else Got([], why, 0.0, 0, "cluster")
                log.warning("Rete: %s in %s non tentate (%d sentinelle su %d senza risposta, giù dal %s)",
                            fonti(len(group) - len(canaries)), sub, len(canaries), len(canaries), f"{date.fromisoformat(since):%d/%m}")
            else:
                for n in canaries:
                    pre[n] = tried[n]
                subnet_back(sub, group)
        return pre

    def process(batch: list[str], probe: bool = True, rereading: bool = False, late: bool = False) -> None:
        pre: dict[str, Got] = {}
        with ThreadPoolExecutor(WORKERS) as pool:
            order = batch
            if (gate := httpfetch.DEFAULT_GATE) is not None:  # i worker non si concentrano su un solo hosting
                gate.net.prefetch(urlsplit(SOURCES[n].base).netloc for n in batch)  # DNS in parallelo, una volta
                order = interleave(batch, lambda n: gate.net.subnet(urlsplit(SOURCES[n].base).netloc))
                pre = probe_clusters(batch) if probe else {}
            todo = [n for n in order if n not in pre]
            done = pre | dict(zip(todo, pool.map(lambda n: fetch(n, force=late), todo)))  # late: gli host sono parcheggiati dal primo giro
            fetched = [done[n] for n in batch]
        # Geocoding (Nominatim, 1 richiesta/s in tutto) in sequenza, dagli eventi più vicini nel tempo: se il budget
        # di richieste del giro finisce, i più lontani restano senza geocoding e lo prendono nei giorni dopo.
        pending = []
        https_images: Counter[str] = Counter()  # immagini http portate a https, per fonte (solo log)
        for name, got in zip(batch, fetched):
            found, error = got.found, got.error
            if force_zero and slugify(SOURCES[name].region) == force_zero[0] and (not rereading or force_zero[1]):
                found = []  # prova: la regione «non ha eventi» (solo dry-run, vedi _main)
            stats[name] = {"events": 0, "skipped": 0, "excluded": 0, "duplicates": 0, "error": error,
                           "seconds": round(got.seconds, 1), "requests": got.requests}
            if got.kind:  # "parked" (saltata senza rete), "cluster" (subnet giù), "connect" (connessione fallita) o "budget" (tempo esaurito): niente secondo giro
                stats[name][got.kind] = True
            if host := host_of(name):
                update_host(unreachable_state, host, got, today, late)
            if error:
                log.error("%s: fonte non raggiungibile (%s), la salto", name, error)
            pending += [(name, ev) for ev in found]
        pending.sort(key=lambda p: (p[1]["startTime"], p[1]["sourceUrl"]))
        for name, ev in pending:
            source: Adapter = SOURCES[name]
            year = datetime.fromtimestamp(ev["startTime"] / 1000, ROME).year
            if reason := ev.pop("_excluded", None) or exclusion_reason(ev["title"], year):  # prima del geocoding: costa una richiesta
                stats[name]["excluded"] += 1
                if excluded is not None:
                    excluded.append({"id": ev["id"], "title": ev["title"], "reason": reason, "source": name,
                                     "region": slugify(source.region)})
                continue
            http_fixed = finish_event(ev, source, geocoder)
            if http_fixed is None:
                stats[name]["skipped"] += 1
                log.warning("  senza coordinate, scartato: %s", ev["sourceUrl"])
                continue
            https_images[name] += http_fixed
            keep_or_merge(events, owner, stats, name, source, ev)
        for name in batch:
            log.info("%s: %d eventi, %d senza coordinate, %d esclusi, %d doppioni", name, stats[name]["events"],
                     stats[name]["skipped"], stats[name]["excluded"], stats[name]["duplicates"])
            if https_images[name]:
                log.info("%s: %d immagini http portate a https", name, https_images[name])
        if https_images:
            log.info("Immagini http portate a https: %d in %d fonti", sum(https_images.values()), sum(1 for v in https_images.values() if v))

    def retry_late(all_names: list[str]) -> None:
        """Giro finale per le fonti che hanno fallito la connessione e per le subnet dichiarate giù (vedi late_wait nel docstring di collect)."""
        cand = [n for n in all_names if stats[n].get("connect") and host_of(n) and n in fail_at][:LATE_MAX]
        nets = {sub: (group, canaries) for sub, (group, canaries) in down_nets.items() if any(stats[n].get("cluster") for n in group)}
        if not cand and not nets:
            return
        sentinels = [n for _, canaries in nets.values() for n in canaries]
        first = {n: stats[n]["error"] for n in cand + sentinels}
        stamps = [fail_at[n] for n in cand + sentinels if n in fail_at]
        wait = max(0.0, late_wait - (time.monotonic() - max(stamps, default=time.monotonic())))
        log.warning("%s senza connessione e %d subnet giù (%s): giro finale tra %d s (al massimo %d s di lavoro)",
                    fonti(len(cand)), len(nets), fonti(sum(len(g) for g, _ in nets.values())), wait, LATE_BUDGET)
        time.sleep(wait)
        gate = httpfetch.DEFAULT_GATE
        sub: Callable[[str], str | None] = (lambda n: gate.net.subnet(host_of(n))) if gate is not None else (lambda n: None)
        started = time.monotonic()
        tried: list[str] = []
        down: set[str] = set()
        extra: list[str] = []  # fonti di una subnet tornata raggiungibile: non erano state tentate
        if sentinels:  # le sentinelle di ogni subnet giù si riprovano per prime: se una risponde, il resto del gruppo rientra
            process(sentinels, probe=False, late=True)
            tried += sentinels
            for net, (group, canaries) in nets.items():
                if clusters.is_down(["connect" if stats[n].get("connect") else "" for n in canaries]):
                    down.add(net)  # ancora giù: resta «cluster», si riprova al prossimo import
                    for n in canaries:
                        stats[n].pop("connect", None)
                        stats[n]["cluster"] = True
                else:
                    subnet_back(net, group)
                    for n in group:
                        if n not in canaries and stats[n].get("cluster"):
                            first[n] = stats[n]["error"]
                            extra.append(n)
        pending = cand + extra
        if gate is not None:
            gate.net.prefetch(host_of(n) for n in pending)
        queue = interleave(pending, sub) if gate is not None else list(pending)
        while queue and time.monotonic() - started <= LATE_BUDGET:
            queue = [n for n in queue if sub(n) not in down]
            chunk, queue = queue[:LATE_CHUNK], queue[LATE_CHUNK:]
            if not chunk:
                break
            process(chunk, probe=False, late=True)
            tried += chunk
            for net in {sub(n) for n in tried if sub(n) and not sub(n).startswith("host:")}:
                members = [n for n in tried if sub(n) == net]
                if len(members) >= clusters.CANARIES and all(stats[n].get("connect") for n in members):
                    down.add(net)  # nessuna risponde: la subnet è ancora giù, il resto non si tenta
        for n in pending + sentinels:
            if n in tried:
                stats[n] |= {"late": "fallito" if stats[n]["error"] else "ok", "first_error": first[n]}
            else:
                stats[n]["late"] = "non tentata"
        log.info("Giro finale: %s recuperate su %d tentate (%d non tentate); subnet riprese: %s",
                 fonti(sum(1 for n in tried if not stats[n]["error"])), len(tried), len(pending + sentinels) - len(tried),
                 ", ".join(sorted(set(nets) - down)) or "nessuna")

    process(names)
    failed = [n for n in names if stats[n]["error"] and not any(stats[n].get(k) for k in ("parked", "cluster", "connect", "budget"))]
    if failed and retry_wait is not None:
        log.warning("%s non raggiungibili: riprovo tra %d s", fonti(len(failed)), retry_wait)
        time.sleep(retry_wait)
        first = {n: stats[n]["error"] for n in failed}
        process(failed, probe=False)
        for n in failed:
            stats[n] |= {"retry": "fallito" if stats[n]["error"] else "ok", "first_error": first[n]}
        log.info("Secondo tentativo: %s recuperate su %d", fonti(sum(1 for n in failed if not stats[n]["error"])), len(failed))
    if late_wait is not None and unreachable_state is not None:
        retry_late(names)
    if health is not None:
        hold_zero_regions(names, events, stats, process, today, health, reread_wait, yesterday_of, held_out)
        sourcehealth.update(health, stats, today)
    return list(events.values())


def finish_event(ev: dict, source: Adapter, geocoder: Geocoder) -> int | None:
    """Ultima mano su un evento non escluso, uguale per tutti gli adapter: coordinate (sempre dentro la provincia della fonte), località,
    nome italiano, testi puliti, immagini https, longRunning, regione di import e contentHash. None = nessuna coordinata trovata: da
    scartare (l'evento non è completo); altrimenti il numero di immagini http portate a https (solo per il log)."""
    locate(ev, source, geocoder)
    if ev["lat"] is None:
        return None
    enrich(ev, ev.pop("_place", None) or place_of(geocoder, ev, source), fallback_place(source))
    use_italian_name(ev)
    clean_texts(ev)
    if getattr(source, "name", "") in NO_IMAGES:
        ev.update({k: "" for k in IMAGE_FIELDS if k in ev})
    http_fixed = clean_images(ev)
    if is_long_running(ev):
        ev["longRunning"] = True
    ev["importRegion"] = slugify(source.region)  # regione del registro, non quella di Nominatim
    ev["contentHash"] = content_hash(ev)
    return http_fixed


def keep_or_merge(events: dict[tuple, dict], owner: dict[tuple, str], stats: dict[str, dict], name: str, source: Adapter, ev: dict) -> None:
    """Deduplica tra fonti: inserisce `ev` (della fonte `name`) in `events`, o lo conta come doppione. `owner`: chiave → fonte che ha
    tenuto l'evento. Stesso evento da più fonti: vince quella comunale, più ricca, su una fonte regionale (Open Data Hub); tra due
    fonti dello stesso tipo resta il primo. Una fonte con sessions (Ticketmaster) tiene come eventi distinti gli spettacoli dello
    stesso titolo, giorno e comune a orari diversi. Chi perde passa il link d'acquisto a chi vince, se questo non ne ha (keep_ticket).
    Aggiorna stats["events"] e stats["duplicates"] delle fonti coinvolte."""
    key = dedupe_key(ev)
    kept = owner.get(key)
    if kept == name and has_sessions(source) and events[key]["startTime"] != ev["startTime"]:
        key = key + (ev["startTime"],)
        kept = owner.get(key)
    if kept is None or (is_regional(SOURCES[kept]) and not is_regional(source)):
        if kept is not None:
            stats[kept]["events"] -= 1
            stats[kept]["duplicates"] += 1
            keep_ticket(ev, events[key])
        events[key], owner[key] = ev, name
        stats[name]["events"] += 1
    else:
        stats[name]["duplicates"] += 1
        keep_ticket(events[key], ev)


def keep_ticket(winner: dict, loser: dict) -> None:
    """Stesso evento da due fonti: il vincitore senza link d'acquisto prende quello dell'altra (Ticketmaster)."""
    if not winner["ticketUrl"] and loser["ticketUrl"]:
        winner["ticketUrl"] = loser["ticketUrl"]
        winner["contentHash"] = content_hash(winner)


def alt_index(rows: list[dict]) -> dict[tuple[str, str], tuple[str, str]]:
    """(sigla provincia, slug di ogni grafia) → (nome italiano, alias): "Bolzano - Bozen" e "Bozen" portano a Bolzano."""
    out = {}
    for r in rows:
        if r["comune_alt"]:
            it, alt = r["comune"], r["comune_alt"]
            for name in (it, alt, f"{it} - {alt}", f"{alt} - {it}", f"{it}/{alt}", f"{alt}/{it}"):
                out[(r["provincia"], slugify(name))] = (it, alt)
    return out


ALT = alt_index(read_rows())


def use_italian_name(ev: dict) -> None:
    """Comuni bilingui: city e citySlug restano il nome ufficiale italiano (slug stabile), l'alias va in cityAlt."""
    hit = ALT.get((ev["province"], ev["citySlug"]))
    if ev.get("region"):
        ev["region"] = ev["region"].split("/")[0].strip()  # "Trentino-Alto Adige/Südtirol" → nome italiano (slug della pagina regione)
    if hit:
        ev["city"], ev["citySlug"], ev["cityAlt"] = hit[0], slugify(hit[0]), hit[1]
        if ev.get("locality") and ALT.get((ev["province"], slugify(ev["locality"]))) == hit:
            del ev["locality"]  # Nominatim ripete il comune come frazione


def clean_texts(ev: dict) -> None:
    """Ultimo controllo su tutti gli adapter: niente tag né entità HTML nei testi (la descrizione tiene gli a capo)."""
    ev["shortDescription"] = html_to_text(ev["shortDescription"])
    for k in ("title", "venueName", "address"):
        ev[k] = one_line(ev[k])


def safe_lookup(geocoder: Geocoder, query: str, viewbox: str | None, **kw) -> tuple[float, float] | None:
    """geocoder.lookup che, se Nominatim non risponde (503, timeout), dà "non trovato": un errore momentaneo non deve fermare la regione."""
    try:
        return geocoder.lookup(query, viewbox, **kw)
    except httpx.HTTPError as e:
        log.warning("  geocoding non riuscito (%s), passo oltre", str(e)[:80])
        return None


def locate(ev: dict, source: Adapter, geocoder: Geocoder) -> None:
    """Coordinate dell'evento, sempre dentro la provincia della fonte.

    Quelle della fonte fuori provincia si scartano (capita: Umbria, Varsi…); si prova con gli indirizzi
    (comune e provincia nella query, risultato nel riquadro); in ultima istanza il centro del comune,
    con approxLocation=True.
    """
    queries = ev.pop("_geocode")
    if ev["lat"] is not None and not in_viewbox(ev["lat"], ev["lng"], source.viewbox):
        log.warning("  coordinate fuori provincia (%s, %s), le ignoro: %s", ev["lat"], ev["lng"], ev["sourceUrl"])
        ev["lat"] = ev["lng"] = None
    prov = PROVINCES.get(source.province, (source.province, None))[0]
    for q in queries:
        if ev["lat"] is not None:
            return
        hit = safe_lookup(geocoder, f"{q}, {prov}", source.viewbox)
        if hit:
            ev["lat"], ev["lng"] = hit
    if ev["lat"] is None:
        city = queries[0].rsplit(",", 1)[-1].strip() if queries else source.city
        # il centro del comune vale anche a budget finito (essential): meglio un punto approssimato che perdere l'evento
        hit = (safe_lookup(geocoder, f"{city}, {prov}", source.viewbox, essential=True)
               or safe_lookup(geocoder, f"{source.city}, {prov}", source.viewbox, essential=True))
        if hit:
            ev["lat"], ev["lng"] = hit
            ev["approxLocation"] = True
            log.warning("  luogo non trovato, uso il centro di %s: %s", city, ev["sourceUrl"])


def place_of(geocoder: Geocoder, ev: dict, source: Adapter) -> dict | None:
    """Comune, frazione, provincia e regione dalle coordinate; se Nominatim non risponde, non dà un comune
    o cade in un'altra provincia vale il comune della fonte."""
    try:
        return geocoder.reverse(ev["lat"], ev["lng"], source.city, source.province)
    except httpx.HTTPError as e:
        log.warning("  reverse geocoding non riuscito (%s), uso il comune della fonte", e)
        return None


MISSING_RUNS_TO_REMOVE = 2
BATCH = 400  # limite Firestore 500 operazioni per batch
GET_ALL_CHUNK = 300  # documenti per chiamata get_all (primo import di una regione grande)
MAX_WRITES = 15_000  # quota Spark 20.000 scritture al giorno, con margine
MAX_GEOCODE = 3_000  # richieste nuove a Nominatim per giro
MAX_READS = 40_000  # quota Spark 50.000 letture al giorno, con margine
#: campi letti in una sola query di proiezione: bastano a decidere cosa scrivere
PROJECTION = ["source", "contentHash", "removedAt", "missingRuns", "sourceUrl", "startTime", "endTime", "createdAt",
              "importRegion", "geohash", "citySlug"]


class QuotaExceeded(Exception):
    pass


def source_hosts(source) -> set[str]:
    """Host da cui una fonte può pubblicare eventi: quello del sito e quello della pagina eventi, se diverso (#56)."""
    urls = [source.base, getattr(source, "url_eventi", "")]
    return {urlsplit(u).netloc for u in urls if u}


def mac_host_info(sources: dict, mac_names: list[str]) -> tuple[set[str], dict[str, list[str]]]:
    """(host delle fonti del Mac, {host: altre fonti NON del Mac che lo usano}). Per gli host del Mac GitHub non fa richieste di
    controllo pagina (#70); se un host è condiviso con fonti normali la scelta resta prudente ma va resa visibile nel log."""
    hosts = {host_key(h) for n in mac_names if n in sources for h in source_hosts(sources[n])}
    shared: dict[str, set[str]] = {}
    for n, a in sources.items():
        if n in mac_names or is_regional(a):
            continue
        for h in source_hosts(a):
            if host_key(h) in hosts:
                shared.setdefault(host_key(h), set()).add(n)
    return hosts, {h: sorted(v) for h, v in sorted(shared.items())}


def https_host_set(sources: dict) -> set[str]:
    """Host delle fonti il cui sito nel registro è https: il controllo pagina passa a https gli URL http che li riguardano."""
    return {host_key(h) for a in sources.values() if str(a.base).startswith("https://") for h in source_hosts(a)}


def log_mac_verdicts(checker, read: int, shared: dict[str, list[str]]) -> None:
    """Riga fissa dell'import: quanti verdetti del Mac letti, usati, mancanti (#70), e gli host condivisi con altre fonti."""
    log.info("Verdetti dal Mac: %d letti, %d usati, %d mancanti", read, checker.stats["mac"], checker.stats["mac_missing"])
    for host, others in shared.items():
        log.warning("host del Mac condiviso con: %s (%s): nessuna richiesta di controllo da GitHub, nel dubbio visibile", ", ".join(others), host)


def stale_updates(docs: dict[str, dict], seen_ids: set[str], ok_hosts: set[str], now_ms: int,
                  horizon_ms: int, still_online=None) -> dict[str, dict]:
    """Aggiornamenti per gli eventi scraper non ancora finiti che la loro fonte non pubblica più.

    docs: id → campi (source, sourceUrl, startTime, endTime, missingRuns, removedAt). Solo le fonti che in
    questo giro hanno risposto (ok_hosts) contano, e solo gli eventi che iniziano entro l'orizzonte (gli altri
    non erano nella lista letta). Al 2° import consecutivo senza l'evento: removedAt (nascosto, non cancellato).
    still_online (opzionale, vedi liveness.py): url → True se la pagina dell'evento risponde ancora; chiamata per ultima, solo
    per gli eventi che altrimenti si segnerebbero, e in quel caso l'evento resta com'è.
    """
    out: dict[str, dict] = {}
    for doc_id, d in docs.items():
        if doc_id in seen_ids or d.get("source") != "scraper" or d.get("removedAt") or (d.get("endTime") or 0) < now_ms:
            continue
        if host_key(d.get("sourceUrl") or "") not in {host_key(h) for h in ok_hosts} or (d.get("startTime") or 0) > now_ms + horizon_ms:
            continue
        if still_online is not None and still_online(d.get("sourceUrl") or ""):
            continue
        missing = (d.get("missingRuns") or 0) + 1
        out[doc_id] = {"missingRuns": missing} | ({"removedAt": now_ms} if missing >= MISSING_RUNS_TO_REMOVE else {})
    return out


def stale_preview(docs: dict[str, dict], seen_ids: set[str], sources: dict, ok_names: list[str], now_ms: int,
                  horizon_ms: int) -> dict:
    """Anteprima di sola lettura della pulizia (dry-run): eventi del manifest che questo giro non ha più visto.

    Restituisce {"total": n, "only_new_rule": [(id, sourceUrl)], "by_source": {nome: n}}; `only_new_rule` sono quelli che prima
    di #56 non sarebbero stati considerati (host dell'evento diverso da quello del sito)."""
    ok_hosts = set().union(*(source_hosts(sources[n]) for n in ok_names)) if ok_names else set()
    stale = stale_updates(docs, seen_ids, ok_hosts, now_ms, horizon_ms)
    old_hosts = {urlsplit(sources[n].base).netloc for n in ok_names}
    by_source: dict[str, int] = {}
    only_new = []
    for doc_id in stale:
        url = docs[doc_id].get("sourceUrl") or ""
        if urlsplit(url).netloc not in old_hosts:
            only_new.append((doc_id, url))
        owner = next((n for n in ok_names if host_key(url) in {host_key(h) for h in source_hosts(sources[n])}), "?")
        by_source[owner] = by_source.get(owner, 0) + 1
    return {"total": len(stale), "only_new_rule": only_new, "by_source": by_source}


def plan_writes(events: list[dict], existing: dict[str, dict], ok_hosts: set[str], now_ms: int,
                horizon_ms: int, excluded: set[str] = frozenset(), still_online=None) -> dict:
    """Cosa scrivere: solo gli eventi nuovi o con hash diverso (o da ripristinare), più gli spariti dalla fonte.

    existing: id → campi del documento già nel database (PROJECTION). Gli eventi con `source == manual`
    (modificati dall'admin) non si toccano. excluded: id scartati dal filtro anti-avvisi; se sono già nel
    database si nascondono subito (removedAt), senza aspettare il 2° giro.
    """
    write, unchanged, kept_manual = [], 0, 0
    for ev in events:
        old = existing.get(ev["id"])
        if old is None:
            write.append(ev)
        elif old.get("source") == "manual":
            kept_manual += 1
        elif old.get("contentHash") == ev["contentHash"] and not old.get("removedAt") and not old.get("missingRuns"):
            unchanged += 1
        else:
            write.append(ev)
    stale = stale_updates(existing, {ev["id"] for ev in events} | excluded, ok_hosts, now_ms, horizon_ms, still_online)
    for doc_id in excluded:
        d = existing.get(doc_id)
        if d and d.get("source") == "scraper" and not d.get("removedAt"):
            stale[doc_id] = {"removedAt": now_ms}
    return {"write": write, "unchanged": unchanged, "kept_manual": kept_manual, "stale": stale}


def commit_in_batches(db, ops: list) -> None:
    """ops: funzioni (batch) → None, committate a gruppi di BATCH."""
    for i in range(0, len(ops), BATCH):
        b = db.batch()
        for op in ops[i:i + BATCH]:
            op(b)
        b.commit()


class Retry(Exception):
    """Il manifest non rispecchia più Firestore (documento sparito): si rifà il giro con la riconciliazione completa."""

    def __init__(self, reads: int):
        self.reads = reads


def from_manifest(db, coll, regions: set[str], now_ms: int, directory: Path):
    """(existing, letture, manifest per regione) dal manifest locale più i soli eventi manuali; None se serve la
    riconciliazione (manifest assente, vecchio o non coerente con importState)."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    manifests = {r: manifest.load(directory, r, now_ms) for r in regions}
    if any(m is None for m in manifests.values()):
        return None
    reads = len(regions)
    for d in db.get_all([db.collection(manifest.STATE).document(r) for r in sorted(regions)]):
        if not d.exists or (d.to_dict() or {}).get("token") != manifests[d.id]["token"]:
            return None
    existing: dict[str, dict] = {}
    for m in manifests.values():
        existing |= manifest.prune(m["docs"], now_ms)
    # le modifiche dell'admin (source manual) non passano dal manifest: si rileggono sempre, sono poche
    manual = (coll.where(filter=FieldFilter("importRegion", "in", sorted(regions)))
              .where(filter=FieldFilter("source", "==", "manual")))
    found = {d.id: d.to_dict() or {} for d in manual.select(PROJECTION).stream()}
    return existing | found, reads + max(1, len(found)), manifests


@dataclass(frozen=True)
class WriteJob:
    """Argomenti di write() per _write(), senza `reconcile` (l'unico che cambia al secondo tentativo). I default stanno in write()."""
    events: list[dict]
    now: datetime
    ok_hosts: set[str] | None
    horizon_days: int
    regions: set[str] | None
    db: object
    max_writes: int
    max_reads: int
    excluded: set[str]
    manifest_dir: Path | None
    with_bundles: bool
    still_online: object
    cities: dict | None


def write(events: list[dict], now: datetime, ok_hosts: set[str] | None = None, horizon_days: int = 60,
          regions: set[str] | None = None, db=None, max_writes: int = MAX_WRITES, max_reads: int = MAX_READS,
          excluded: set[str] = frozenset(), manifest_dir: Path | None = None, reconcile: bool = False,
          with_bundles: bool = False, still_online=None, cities: dict | None = None) -> dict:
    """Upsert incrementale. Il confronto parte dal manifest locale (manifest_dir) o, se manca/è vecchio/non coerente
    o con reconcile=True, da una lettura di proiezione degli eventi scraper delle regioni; poi si scrive solo ciò che è
    cambiato. Si ferma prima di scrivere se le quote stimate superano max_writes/max_reads; dopo, i bundle che non stanno
    nel resto si saltano senza eccezioni.
    Restituisce le statistiche (letti, scritti, invariati, nascosti, fonte del confronto)."""
    job = WriteJob(events=events, now=now, ok_hosts=ok_hosts, horizon_days=horizon_days, regions=regions, db=db,
                   max_writes=max_writes, max_reads=max_reads, excluded=excluded, manifest_dir=manifest_dir,
                   with_bundles=with_bundles, still_online=still_online, cities=cities)
    try:
        return _write(job, reconcile)
    except Retry as r:
        log.warning("Il manifest non rispecchia Firestore: riconciliazione completa")
        stats = _write(job, True)
        stats["reads"] += r.reads
        return stats


def _write(job: WriteJob, reconcile: bool) -> dict:
    from google.api_core.exceptions import NotFound
    from google.cloud.firestore_v1.base_query import FieldFilter

    db, events, manifest_dir = job.db, job.events, job.manifest_dir
    if db is None:
        from db import client as firestore_client  # solo qui: il dry-run non richiede credenziali

        db = firestore_client()
    coll = db.collection("events")
    now_ms = int(job.now.timestamp() * 1000)
    regions = job.regions or {ev["importRegion"] for ev in events}
    loaded = from_manifest(db, coll, regions, now_ms, manifest_dir) if manifest_dir and not reconcile else None
    if loaded:
        existing, reads, old = loaded
        compare = "manifest"
    else:
        old, compare = {}, "firestore"
        query = coll.where(filter=FieldFilter("importRegion", "in", sorted(regions)))
        indexed = query.count().get()[0][0].value  # 1 lettura ogni 1000 voci
        reads = max(1, -(-indexed // 1000))
        if reads + indexed > job.max_reads:
            raise QuotaExceeded(f"letture stimate {reads + indexed} > {job.max_reads}: non scrivo")
        existing = {d.id: d.to_dict() or {} for d in query.select(PROJECTION).stream()}
        reads += len(existing)
    # Id non trovati (nuovi, o vecchi documenti senza importRegion): un get_all per createdAt e source manual.
    missing = [ev["id"] for ev in events if ev["id"] not in existing]  # gli esclusi sono tutti nella proiezione o non esistono
    if reads + len(missing) > job.max_reads:
        raise QuotaExceeded(f"letture stimate {reads + len(missing)} > {job.max_reads}: non scrivo")
    elsewhere = {d.id: d.to_dict() or {} for i in range(0, len(missing), GET_ALL_CHUNK)
                 for d in db.get_all([coll.document(x) for x in missing[i:i + GET_ALL_CHUNK]], field_paths=PROJECTION)
                 if d.exists}
    reads += len(missing)
    known = existing | elsewhere
    plan = plan_writes(events, known, job.ok_hosts or set(), now_ms, job.horizon_days * 86_400_000, job.excluded, job.still_online)
    # protocollo importState: segnaposto prima, token nuovo dopo; senza modifiche e col manifest valido non si scrive nulla
    track = bool(manifest_dir) and (compare == "firestore" or bool(plan["write"] or plan["stale"]))
    n_writes = len(plan["write"]) + len(plan["stale"]) + (2 * len(regions) if track else 0)
    if n_writes > job.max_writes:
        raise QuotaExceeded(f"scritture stimate {n_writes} > {job.max_writes}: non scrivo")

    def state(region: str, token: str):
        return lambda b: b.set(db.collection(manifest.STATE).document(region), {"token": token, "savedAt": now_ms})

    ops, docs = [], {}
    for ev in plan["write"]:
        doc = {k: v for k, v in ev.items() if k != "id"}
        doc["createdAt"] = known.get(ev["id"], {}).get("createdAt") or now_ms
        doc["updatedAt"] = now_ms
        docs[ev["id"]] = {k: doc[k] for k in PROJECTION if k in doc}
        ops.append(lambda b, ref=coll.document(ev["id"]), doc=doc: b.set(ref, doc))
    for doc_id, fields in plan["stale"].items():
        ops.append(lambda b, ref=coll.document(doc_id), fields=fields: b.update(ref, fields))
    token = uuid.uuid4().hex
    try:
        if track:
            commit_in_batches(db, [state(r, "pending") for r in sorted(regions)])
        commit_in_batches(db, ops)
        if track:
            commit_in_batches(db, [state(r, token) for r in sorted(regions)])
    except NotFound:
        if compare == "manifest":
            raise Retry(reads) from None
        raise
    if track:
        scraper = {i: d for i, d in known.items() if d.get("source") == "scraper"}
        for doc_id, fields in plan["stale"].items():
            if doc_id in scraper:
                scraper[doc_id] = scraper[doc_id] | fields
        scraper |= docs
        for r in regions:
            manifest.save(manifest_dir, r, {
                "token": token, "savedAt": now_ms,
                "reconciledAt": old[r]["reconciledAt"] if compare == "manifest" else now_ms,
                "docs": {i: d for i, d in scraper.items() if d.get("importRegion") == r}})
    hidden = sum(1 for f in plan["stale"].values() if "removedAt" in f)
    if job.with_bundles:
        extra = write_bundles(db, coll, events, plan, known, now_ms, job.max_writes - n_writes, job.max_reads - reads, job.cities)
        reads += extra["reads"]
        n_writes += extra["writes"]
    stats = {"reads": reads, "written": len(plan["write"]), "unchanged": plan["unchanged"],
             "kept_manual": plan["kept_manual"], "stale": len(plan["stale"]), "hidden": hidden,
             "writes": n_writes, "deleted": 0, "compare": compare}
    log.info("Confronto da %s · letture %d · scritti %d · invariati %d · lasciati al manuale %d · spariti dalla fonte %d "
             "(%d nascosti con removedAt)", compare, reads, stats["written"], stats["unchanged"], stats["kept_manual"],
             stats["stale"], hidden)
    return stats


def write_bundles(db, coll, events: list[dict], plan: dict, known: dict[str, dict], now_ms: int, max_writes: int,
                  max_reads: int, cities: dict | None = None) -> dict:
    """Bundle delle liste (bundles.py): gli eventi di questo giro più quelli manuali e degli utenti, che l'import non vede."""
    from google.cloud.firestore_v1.base_query import FieldFilter

    query = coll.where(filter=FieldFilter("source", "in", ["manual", "user"]))
    manual = {}
    if query.count().get()[0][0].value < max_reads:  # i manuali sono pochi; se non lo fossero, niente lettura
        manual = {d.id: (d.to_dict() or {}) | {"id": d.id} for d in query.stream()}
    reads = len(manual) + 1
    # le righe modificate dall'admin non si sovrascrivono nemmeno quando i manuali non si leggono
    admin = {i for i, d in known.items() if d.get("source") == "manual"} | set(manual)
    upserts = [ev for ev in events if ev["id"] not in admin] + [m for m in manual.values() if not m.get("removedAt")]
    removed = [{"id": i} | known.get(i, {}) for i, f in plan["stale"].items() if "removedAt" in f]
    out = bundles.write_events(db, upserts, removed, now_ms, max_writes, max_reads=max_reads - reads, cities=cities)
    return {"reads": reads + out["reads"], "writes": out["writes"]}


def coverage_doc(region: str, sources: list, events: list[dict], centers: dict[tuple[str, str], tuple[float, float]],
                 now_ms: int, previous: dict | None = None, failed: frozenset[str] | set[str] = frozenset(),
                 regional_failed: bool = False) -> dict:
    """Documento coverage/{regione}: le città con eventi di oggi (qualunque fonte) più i comuni delle fonti attive.

    Lo legge la webapp per la ricerca dei luoghi, la scelta regione → comune e le pagine /regione/[slug]. Un comune di
    una fonte attiva ha il centro geocodificato (resta fuori senza); una città nata solo dagli eventi (fonte
    regionale, Open Data Hub, futuri aggregatori) ha il centro medio dei suoi eventi e, se bilingue, l'alias.

    Una fonte che oggi non ha risposto (`failed`: slug dei suoi comuni) non azzera il comune: restano i dati del documento di
    ieri (`previous`), perché i suoi eventi in Firestore ci sono ancora. Se a mancare è la fonte regionale (`regional_failed`)
    restano anche le città di ieri che oggi non compaiono.
    """
    old = {c["slug"]: c for c in (previous or {}).get("comuni", [])}
    mine = [ev for ev in events if ev["importRegion"] == slugify(region)]
    counts = Counter(ev["citySlug"] for ev in mine)
    comuni: dict[str, dict] = {}
    for s in sources:
        slug = slugify(s.city)
        if (region, slug) in centers:
            lat, lng = centers[(region, slug)]
            alt = ALT.get((s.province, slug))
            comuni[slug] = {"name": s.city, "slug": slug, "province": s.province, "lat": round(lat, 4),
                            "lng": round(lng, 4), "events": counts.get(slug, 0), **({"alt": alt[1]} if alt else {})}
            if slug in failed and slug in old:
                comuni[slug] = old[slug] | {"events": max(old[slug].get("events", 0), counts.get(slug, 0))}
        elif slug in failed and slug in old:  # niente centro oggi (geocoding): quello di ieri
            comuni[slug] = old[slug]
    by_city: dict[str, list[dict]] = {}
    for ev in mine:
        if ev["citySlug"] not in comuni:
            by_city.setdefault(ev["citySlug"], []).append(ev)
    for slug, evs in by_city.items():
        points = [e for e in evs if not e.get("approxLocation")] or evs  # i punti approssimati contano solo se non ce ne sono altri
        first = evs[0]
        comuni[slug] = {"name": first["city"], "slug": slug, "province": first["province"],
                        "lat": round(sum(e["lat"] for e in points) / len(points), 4),
                        "lng": round(sum(e["lng"] for e in points) / len(points), 4), "events": len(evs),
                        **({"alt": first["cityAlt"]} if first.get("cityAlt") else {})}
    if regional_failed:
        comuni |= {slug: c for slug, c in old.items() if slug not in comuni}
    return {"name": region, "updatedAt": now_ms, "comuni": sorted(comuni.values(), key=lambda c: c["name"])}


def previous_coverage(db, regions: set[str]) -> dict[str, dict]:
    """coverage/{regione} di ieri (una lettura per regione): serve a non azzerare i comuni le cui fonti oggi non rispondono."""
    refs = [db.collection("coverage").document(r) for r in sorted(regions)]
    return {d.id: d.to_dict() or {} for d in db.get_all(refs) if d.exists} if refs else {}


def find_centers(names: list[str], geocoder: Geocoder) -> dict[tuple[str, str], tuple[float, float]]:
    """Centro di ogni comune coperto, (regione, slug) → (lat, lng): dalla cache del geocoder, 1 richiesta la prima volta."""
    centers = {}
    for n in names:
        s = SOURCES[n]
        if is_regional(s):
            continue  # fonte regionale: non è un comune
        try:
            hit = geocoder.lookup(f"{s.city}, {PROVINCES.get(s.province, (s.province,))[0]}", s.viewbox, essential=True)
        except httpx.HTTPError as e:
            log.warning("  centro di %s non trovato (%s)", s.city, e)
            hit = None
        if hit:
            centers[(s.region, slugify(s.city))] = hit
    return centers


def write_coverage(db, events: list[dict], names: list[str], centers: dict, now_ms: int,
                   failed: set[str] | frozenset[str] = frozenset(), previous: dict[str, dict] | None = None,
                   docs_out: dict[str, dict] | None = None) -> tuple[int, int, int]:
    """(letture, scritture, byte del bundle coverage). Una scrittura al giorno per regione (coverage/{slug}). `failed`: fonti che oggi non hanno risposto (vedi coverage_doc).
    docs_out (opzionale): riceve i documenti scritti, per le metriche di copertura."""
    by_region: dict[str, list] = {}
    docs: dict[str, dict] = {}
    for n in names:  # anche le regioni con sole fonti regionali: le loro città vengono dagli eventi
        by_region.setdefault(SOURCES[n].region, [])
        if not is_regional(SOURCES[n]):
            by_region[SOURCES[n].region].append(SOURCES[n])
    for region, sources in by_region.items():
        bad = [SOURCES[n] for n in failed if SOURCES[n].region == region]
        docs[slugify(region)] = coverage_doc(
            region, sources, events, centers, now_ms, (previous or {}).get(slugify(region)),
            {slugify(a.city) for a in bad if not is_regional(a)}, any(is_regional(a) for a in bad))
        db.collection("coverage").document(slugify(region)).set(docs[slugify(region)])
    if docs_out is not None:
        docs_out.update(docs)
    out = bundles.write_coverage(db, docs, now_ms)  # letture contate, non limitate: senza version il web resta vecchio
    return out["reads"], len(by_region) + out["writes"], out.get("bytes", 0)


def coverage_metrics(collected: dict[str, dict], docs: dict[str, dict] | None, state: dict | None, health: dict | None,
                     today: date) -> dict:
    """Metriche di copertura del giro, senza letture in più (vengono dai documenti coverage già calcolati e dai registri locali).

    - eventi visibili: eventi dei comuni nel documento coverage, compresi quelli che le fonti saltate oggi lasciano in Firestore
      (una stima: il numero di una fonte ferma resta quello dell'ultimo giorno in cui ha risposto);
    - comuni con almeno un evento; fonti attive, in errore, parcheggiate, in cluster, con connessione fallita;
    - lastOkAt: età in giorni dell'ultimo successo più vecchio tra le fonti del giro, e quante non sono mai riuscite;
    - subnet giù oggi e ultime interruzioni risolte (da unreachable.json e health.json)."""
    comuni = [c for d in (docs or {}).values() for c in d.get("comuni", [])]
    sources = (health or {}).get("sources", {})
    ages = [(today - date.fromisoformat(sources[n]["lastOkAt"])).days for n in collected if sources.get(n, {}).get("lastOkAt")]
    down = [{"subnet": k[len(clusters.PREFIX):], "since": v["since"], "sources": v.get("sources", 0)}
            for k, v in sorted((state or {}).items()) if k.startswith(clusters.PREFIX) and v.get("last") == today.isoformat()]
    return {
        "visible": sum(c.get("events", 0) for c in comuni) if docs is not None else None,
        "comuni_with_events": sum(1 for c in comuni if c.get("events", 0) > 0) if docs is not None else None,
        "comuni": len(comuni) if docs is not None else None,
        "sources": len(collected),
        "sources_error": sum(1 for s in collected.values() if s.get("error") is not None),
        "sources_parked": sum(1 for s in collected.values() if s.get("parked")),
        "sources_cluster": sum(1 for s in collected.values() if s.get("cluster")),
        "sources_connect": sum(1 for s in collected.values() if s.get("connect")),
        "oldest_ok_days": max(ages) if ages else None,
        "never_ok": sum(1 for n in collected if not sources.get(n, {}).get("lastOkAt")),
        "clusters_down": down,
        "outages": list((health or {}).get("outages", []))[-3:],
    }


def month_bounds(now: datetime) -> tuple[str, int, int]:
    """Mese di Roma di `now`: ("2026-11", inizio, fine esclusa) in millisecondi."""
    start = now.astimezone(ROME).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    return f"{start:%Y-%m}", int(start.timestamp() * 1000), int(end.timestamp() * 1000)


TOP_CITIES = 10


def month_stats_doc(region: str, name: str, month: str, month_events: list[dict], before: dict, now_ms: int, upcoming: int = 0) -> dict:
    """Documento stats/{regione}_{AAAA-MM}: eventi attivi nel mese, comuni con eventi e città principali.

    L'import vede solo gli eventi in corso o futuri: gli id già contati nei giorni scorsi (campo `ids`, per comune)
    si uniscono a quelli di oggi, così un evento finito a metà mese resta nel totale.
    `upcoming` invece è la fotografia di oggi: eventi in corso o futuri entro l'orizzonte dell'import, senza unione di id.
    """
    ids: dict[str, list[str]] = {k: list(v) for k, v in (before.get("ids") or {}).items()}
    names: dict[str, str] = dict(before.get("names") or {})
    for ev in month_events:
        slug = ev["citySlug"]
        names[slug] = ev["city"]
        if ev["id"] not in ids.setdefault(slug, []):
            ids[slug].append(ev["id"])
    top = sorted(ids, key=lambda k: (-len(ids[k]), k))[:TOP_CITIES]
    return {"region": region, "name": name, "month": month, "events": sum(len(v) for v in ids.values()),
            "comuni": len(ids), "upcoming": upcoming, "cities": [{"slug": k, "name": names.get(k, k), "n": len(ids[k])} for k in top],
            "names": names, "ids": ids, "updatedAt": now_ms}


def write_month_stats(db, events: list[dict], regions: dict[str, str], now: datetime) -> tuple[int, int]:
    """Una lettura e una scrittura al giorno per regione. Restituisce (letture, scritture)."""
    month, start, end = month_bounds(now)
    refs = {r: db.collection("stats").document(f"{r}_{month}") for r in sorted(regions)}  # slug → nome
    before = {d.reference.path: d.to_dict() or {} for d in db.get_all(list(refs.values()))}
    batch = db.batch()
    for r, ref in refs.items():
        now_ms = int(now.timestamp() * 1000)
        region_events = [e for e in events if e["importRegion"] == r]
        mine = [e for e in region_events if e["startTime"] < end and e["endTime"] >= start]
        upcoming = len({e["id"] for e in region_events if e["endTime"] >= now_ms})
        doc = month_stats_doc(r, regions[r], month, mine, before.get(ref.path, {}), now_ms, upcoming)
        batch.set(ref, doc)
        log.info("Statistiche %s %s: %d eventi nel mese, %d da oggi, %d comuni (1 scrittura)", r, month, doc["events"], upcoming, doc["comuni"])
    batch.commit()
    return len(refs), len(refs)


def excluded_report(excluded: list[dict], sample: int = 20) -> str:
    """Per regione: quanti avvisi il filtro ha lasciato fuori e per quale motivo; poi i titoli di esempio."""
    lines = ["Esclusi dal filtro anti-avvisi:"]
    for region in sorted({x["region"] for x in excluded}):
        mine = [x for x in excluded if x["region"] == region]
        by_reason = ", ".join(f"{r} {n}" for r, n in Counter(x["reason"] for x in mine).most_common())
        lines.append(f"  {region}: {len(mine)} ({by_reason})")
    if not excluded:
        lines.append("  nessuno")
    step = max(1, len(excluded) // sample)  # esempi sparsi su tutte le regioni, non solo i primi
    lines += [f"  - [{x['region']}/{x['source']}] {x['title']} ({x['reason']})" for x in excluded[::step][:sample]]
    return "\n".join(lines)


def skipped_sources(collected: dict[str, dict], previous: dict[str, dict]) -> list[dict]:
    """Fonti che non hanno risposto nemmeno al secondo tentativo, con gli eventi che il comune aveva ieri (copertura):
    li legge ci_report.py per avvisare. Per una fonte regionale vale il totale degli eventi della regione."""
    out = []
    for name, st in sorted(collected.items()):
        if not st["error"] or st["error"] == HELD_ERROR:  # una regione tenuta ha risposto: la riporta held_regions, non «non ha risposto»
            continue
        a, region = SOURCES[name], slugify(SOURCES[name].region)
        comuni = previous.get(region, {}).get("comuni", [])
        if is_regional(a):
            before = sum(c.get("events", 0) for c in comuni)
        else:
            before = next((c.get("events", 0) for c in comuni if c["slug"] == slugify(a.city)), 0)
        out.append({"source": name, "city": a.city, "region": region, "error": str(st["error"])[:160], "before": before,
                    "regional": is_regional(a)})
    return out


def source_events(collected: dict[str, dict]) -> dict[str, int]:
    """Eventi tenuti oggi per fonte, solo per le fonti che hanno risposto: una a zero qui è a zero senza errore dichiarato.
    Li legge `ci_report.py check-drop` (#89)."""
    return {name: int(st["events"]) for name, st in sorted(collected.items()) if not st["error"]}


ACTIVE_DAYS = 7  # una fonte è «attiva» se ha avuto eventi negli ultimi tanti giorni
ZERO_RECENT_DAYS = 2  # ed è «azzerata» se oggi è a zero e li aveva negli ultimi tanti giorni (non da una settimana a zero)


def source_net(name: str, gate: NetGate | None) -> str | None:
    """Subnet dell'host della fonte (come i cluster), None per fonti regionali o da file e senza gate. Gli host sono già risolti
    (prefetch di `process`, stessa chiave netloc): da cache, nessuna risoluzione DNS in più."""
    host = parkable_host(SOURCES[name])
    return gate.net.subnet(host) if host and gate is not None else None


def zeroed_groups(collected: dict[str, dict], health: dict | None, today: date, key_of: Callable[[str], str | None]) -> list[dict]:
    """Per regione e rete (`key_of`: subnet dell'host, None = fuori dal conteggio) le fonti attive (eventi negli ultimi ACTIVE_DAYS
    giorni secondo `health`) senza errore e a zero eventi oggi: [{"region", "net", "zeroed": [città], "active": n}], solo i gruppi
    con almeno una fonte a zero. Le soglie le applica `ci_report.check_drop`. Senza `health` il risultato è vuoto. Funzione pura:
    nessuna rete, nessun Firestore. Va chiamata dopo `collect`: `sourcehealth.update` non sposta `lastEventsAt` di una fonte a zero."""
    out: dict[tuple[str, str], dict] = {}
    known = (health or {}).get("sources") or {}
    if not known:
        return []
    for name, st in sorted(collected.items()):
        a = SOURCES[name]
        if is_regional(a) or st.get("error"):
            continue
        try:
            last = date.fromisoformat(known.get(name, {}).get("lastEventsAt", ""))
        except (TypeError, ValueError):
            continue
        age = (today - last).days
        if age > ACTIVE_DAYS or (net := key_of(name)) is None:  # key_of (DNS) solo per le fonti attive
            continue
        region = slugify(a.region)
        g = out.setdefault((region, net), {"region": region, "net": net, "zeroed": [], "active": 0})
        g["active"] += 1
        if st["events"] == 0 and age <= ZERO_RECENT_DAYS:  # azzerata solo se aveva eventi da poco: la fine stagionale non fa gruppo per giorni
            g["zeroed"].append(a.city)
    return [g for g in out.values() if g["zeroed"]]


def idle_sources(collected: dict[str, dict], health: dict | None, today: date) -> list[dict]:
    """Fonti attive senza eventi da 4 settimane (`sourcehealth.idle`) tra quelle di questo import, senza le regionali (non sono
    righe del registro: `activate.py --declassa` non le conosce). Solo per il riepilogo. Funzione pura: nessuna rete."""
    out = [{"region": slugify(SOURCES[n].region), "city": SOURCES[n].city, "name": n,
            "lastEventsAt": ((health or {}).get("sources") or {}).get(n, {}).get("lastEventsAt", "")}
           for n in sourcehealth.idle(health, today) if n in collected and n in SOURCES and not is_regional(SOURCES[n])]
    return sorted(out, key=lambda x: (x["region"], x["city"]))


def summary(stats: dict[str, dict], sources: dict) -> str:
    """Tabella eventi per comune, errori e comuni a zero; va anche nel riepilogo del job GitHub."""
    lines = ["| comune | eventi | senza coordinate | errore |", "|---|---|---|---|"]
    for name, st in sorted(stats.items()):
        retried = " (anche al secondo tentativo)" if st.get("retry") == "fallito" else " (anche al giro finale)" if st.get("late") == "fallito" else ""
        done = "riuscita al secondo tentativo" if st.get("retry") == "ok" else "riuscita al giro finale" if st.get("late") == "ok" else ""
        lines.append(f"| {sources[name].city} | {st['events']} | {st['skipped']} | {(st['error'] or '') + retried}{done} |")
    zero = [sources[n].city for n, st in sorted(stats.items()) if st["events"] == 0 and not is_regional(sources[n])]  # le fonti regionali (Ticketmaster...) non sono comuni
    errors = [sources[n].city for n, st in sorted(stats.items()) if st["error"]]
    slow = sorted(((st.get("seconds", 0), n) for n, st in stats.items()), reverse=True)[:10]
    if slow and slow[0][0]:
        lines += ["", "Fonti più lente:", "| comune | secondi | richieste | esito |", "|---|---|---|---|"]
        lines += [f"| {sources[n].city} | {sec:.0f} | {stats[n].get('requests', 0)} | {'errore' if stats[n]['error'] else 'ok'} |"
                  for sec, n in slow]
    lines += ["", f"Totale: {sum(st['events'] for st in stats.values())} eventi da {len(stats)} comuni",
              f"Comuni a zero ({len(zero)}): {', '.join(zero) or '-'}",
              f"Comuni con errori ({len(errors)}): {', '.join(errors) or '-'}"]
    text = "\n".join(lines)
    print(text)  # il riepilogo unico del workflow lo scrive ci_report.py
    return text


def log_detail_summary(names: list[str], sources: dict) -> None:
    """Una riga per regione sui dettagli delle pagine evento (#81): quanti saltati perché finiti, quanti riletti a rotazione, quanta
    coda di sitemap resta da esplorare (fonti con coda: finché è > 0 la memoria non è completa), sitemap senza URL saltate."""
    memo = detailmemo.shared(httpfetch.CACHE_DIR)
    if memo is None:
        return
    for region, c in sorted(memo.summary({n: sources[n].region for n in names}).items()):
        log.info("Dettagli (%s): richieste di dettaglio %d, saltati (finiti) %d, riletti a rotazione %d, coda da esplorare %d "
                 "(fonti con coda %d), sitemap vuote saltate %d", region, c.get("gets", 0), c.get("skipped", 0), c.get("rotated", 0),
                 c.get("tail_left", 0), c.get("tail_sources", 0), c.get("sitemap_skipped", 0))


def persist_state(state_file: Path, state: dict | None, health_file: Path, health: dict | None, dry_run: bool) -> bool:
    """Salva lo stato degli host (con le subnet giù) e la salute delle fonti. Nel dry-run no: non deve spostare in avanti
    né parcheggi né cluster né lastOkAt (ticket #16; nel workflow la cache del dry-run è comunque solo in lettura)."""
    if dry_run:
        return False
    if state is not None:
        unreachable.save(state_file, state)
    if health is not None:
        sourcehealth.save(health_file, health)
    return True


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    finally:
        httpfetch.DEFAULT_GATE = None  # lo stato globale non esce dall'import (i test chiamano main più volte)
        detailmemo.reset()


def _main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="stampa gli eventi senza scrivere")
    p.add_argument("--source", action="append", choices=sorted(SOURCES), help="fonte (ripetibile)")
    p.add_argument("--solo-ticketmaster", action="store_true",
                   help="solo le fonti Ticketmaster (tutte le regioni, o quelle di --regione), senza i comuni; vale come --source")
    p.add_argument("--dump", type=Path, help="con --dry-run: scrive gli eventi in questo file JSON (per i controlli)")
    p.add_argument("--regione", action="append", help="regione del registro (ripetibile), per esempio lombardia")
    p.add_argument("--max-writes", type=int, default=MAX_WRITES, help="si ferma prima di scrivere oltre N documenti")
    p.add_argument("--max-reads", type=int, default=MAX_READS, help="oltre N documenti letti si ferma prima di scrivere gli eventi; i bundle in eccesso si saltano")
    p.add_argument("--reconcile", action="store_true",
                   help="ignora il manifest locale e rilegge da Firestore (riconciliazione completa)")
    p.add_argument("--stats-out", type=Path, help="scrive qui le statistiche dell'import (JSON)")
    p.add_argument("--sitemap-out", type=Path,
                   help="scrive qui gli eventi della regione per la sitemap (il job cleanup li unisce: sitemap.py)")
    p.add_argument("--fonti-mac", type=Path,
                   help="cartella con i file scaricati dal Mac mini (scarica.py): le fonti di sources/mac-mini.txt li leggono invece della rete")
    p.add_argument("--no-liveness", action="store_true",
                   help="non controllare se la pagina di un evento non più in lista risponde ancora (interruttore di emergenza)")
    p.add_argument("--max-geocode", type=int, default=MAX_GEOCODE,
                   help="richieste nuove a Nominatim per giro (le altre, dagli eventi più lontani, nei giorni dopo)")
    p.add_argument("--horizon-days", type=int, default=60, help="importa eventi che iniziano entro N giorni")
    p.add_argument("--source-budget", type=float, default=SOURCE_BUDGET,
                   help="secondi concessi a ogni fonte dei Comuni (0 = nessun tetto); oltre, la fonte è saltata")
    p.add_argument("--retry-wait", type=float, default=300,
                   help="secondi prima di riprovare, a fine giro, le fonti non raggiungibili (0 = subito, -1 = non riprovare)")
    p.add_argument("--late-wait", type=float, default=LATE_WAIT,
                   help="secondi dall'ultimo fallimento prima del giro finale per le fonti che non si sono connesse (-1 = nessun giro finale)")
    p.add_argument("--reread-wait", type=float, default=REREAD_WAIT,
                   help="secondi prima di rileggere, senza cache, le fonti di una regione che oggi risulta a zero eventi (-1 = non rileggere)")
    p.add_argument("--ip-interval", type=float, default=IP_INTERVAL,
                   help="secondi minimi tra due richieste allo stesso IP, qualunque sia l'host (0 = nessun limite per IP)")
    p.add_argument("--subnet-concurrency", type=int, default=SUBNET_CONCURRENCY,
                   help="richieste in volo al massimo nella stessa subnet /24")
    args = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    gate = NetGate(ip_interval=args.ip_interval, subnet_concurrency=args.subnet_concurrency)
    httpfetch.DEFAULT_GATE = gate  # lo usano tutti i Fetcher creati dagli adapter
    logsafe.setup()

    now = datetime.now(timezone.utc)
    if args.solo_ticketmaster:  # come --source: niente coverage né statistiche mensili, che sarebbero parziali
        args.source = [n for n, a in SOURCES.items() if n.startswith("ticketmaster-")
                       and (not args.regione or slugify(a.region) in args.regione)]
        if not args.source:
            log.error("Nessuna fonte Ticketmaster: imposta TICKETMASTER_API_KEY")
            return 1
    mac_names: list[str] | None = None  # elenco del Mac: nomi + fonti delle subnet `net:` (solo DNS), limitato alla regione in corso

    def mac_list() -> list[str]:
        nonlocal mac_names
        if mac_names is None:
            from scarica import resolved_list
            mac_names = resolved_list(sources=SOURCES, only=lambda a: not args.regione or slugify(a.region) in args.regione)
        return mac_names

    if args.fonti_mac:
        if args.fonti_mac.is_dir():
            with_file_sources(SOURCES, args.fonti_mac, mac_list())
        else:
            log.warning("Cartella dei dati del Mac assente (%s): le sue fonti restano sulla rete", args.fonti_mac)
    names = args.source or [n for n, a in SOURCES.items() if not args.regione or slugify(a.region) in args.regione]
    if not names:
        log.error("Nessuna fonte attiva per questa selezione")
        return 1
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(30, connect=CONNECT_TIMEOUT), follow_redirects=True) as client:
        geocoder = Geocoder(client, HERE / "geocache.json", args.max_geocode,
                            float(os.environ.get("NOMINATIM_INTERVAL", "1")), strict=args.dry_run)
        stats: dict[str, dict] = {}
        excluded: list[dict] = []
        state_file = HERE / "unreachable.json"
        state = None if args.source else unreachable.load(state_file)  # con --source (prove a mano) nessun salto né scrittura
        health_file = HERE / "health.json"
        health = None if args.source else sourcehealth.load(health_file)
        held: dict[str, dict] = {}

        def yesterday_of(slug: str) -> int | None:
            """Eventi della regione quando ne aveva: dal registro locale; se manca (cache persa) una lettura di coverage/{slug} su
            Firestore, solo in questo caso raro e mai nel dry-run (senza credenziali: sconosciuto, vale «ne aveva»)."""
            known = sourcehealth.region_last_events(health, slug)
            if known is not None or args.dry_run:
                return known
            from db import client as firestore_client

            return sum(c.get("events", 0) for c in previous_coverage(firestore_client(), {slug}).get(slug, {}).get("comuni", []))

        zero_test = os.environ.get("FORZA_ZERO", "") if args.dry_run else ""  # prova del percorso «regione a zero» (solo dry-run)
        try:
            events = collect(client, geocoder, names, now, args.horizon_days, stats, excluded,
                             None if args.retry_wait < 0 else args.retry_wait, state, args.source_budget or None, health,
                             None if args.reread_wait < 0 else args.reread_wait, yesterday_of, held,
                             (zero_test, os.environ.get("FORZA_SEMPRE") == "true") if zero_test else None,
                             None if args.late_wait < 0 else args.late_wait)
            centers = {} if args.dry_run or args.source else find_centers(names, geocoder)
        finally:
            geocoder.save()
            persist_state(state_file, state, health_file, health, args.dry_run)
            detailmemo.save_all(now.astimezone(ROME).date())  # memoria dei dettagli (#81): sta in .httpcache, come la cache HTTP
    summary(stats, SOURCES)
    log_detail_summary(names, SOURCES)
    print(excluded_report(excluded))
    log.info("Totale dopo deduplica: %d (richieste Nominatim: %d)", len(events), geocoder.requests)
    net = gate.stats()
    busiest = ", ".join(f"{ip} {v['requests']} ric., picco {v['peak60']}/min" for ip, v in list(net["top_ips"].items())[:10])
    log.info("Rete: %d IP, %.0f s di attesa per i limiti (%d pause di subnet); più colpiti: %s",
             net["ips"], net["throttle_s"], net["cooldowns"], busiest or "-")
    if geocoder.deferred:
        log.warning("Geocoding: %d richieste rimandate oltre il budget di %d, servono circa %d giorni "
                    "(gli eventi più vicini nel tempo hanno la precedenza)", len(geocoder.deferred), args.max_geocode,
                    -(-len(geocoder.deferred) // max(1, args.max_geocode)))
    regions_run = {slugify(SOURCES[n].region) for n in names}
    if not events and not regions_run <= set(held):
        code, lines = zero_outcome(sorted(regions_run - set(held)), names, stats, health, now.date())
        for line in lines:
            print(line, flush=True) if line.startswith("::") else log.error("%s", line)
        return code

    if args.dry_run:
        now_ms = int(now.timestamp() * 1000)
        regions = {slugify(SOURCES[n].region) for n in names}
        mans = {r: manifest.load(HERE / "manifests", r, now_ms) for r in regions}
        if all(mans.values()):
            docs = {i: d for m in mans.values() for i, d in manifest.prune(m["docs"], now_ms).items()}
            ok_names = [n for n, st in stats.items() if st["error"] is None]
            pv = stale_preview(docs, {ev["id"] for ev in events} | {x["id"] for x in excluded}, SOURCES, ok_names, now_ms,
                               args.horizon_days * 86_400_000)
            log.info("Anteprima pulizia: %d eventi non più pubblicati (nascosti al 2° giro consecutivo); %d solo con la regola di #56; "
                     "per fonte: %s", pv["total"], len(pv["only_new_rule"]),
                     ", ".join(f"{n} {c}" for n, c in sorted(pv["by_source"].items())) or "-")
            for doc_id, url in pv["only_new_rule"][:30]:
                log.info("  #56: %s  %s", doc_id, url)
        else:
            log.info("Anteprima pulizia: manifest assente o vecchio per %s, niente confronto",
                     ", ".join(r for r, m in mans.items() if not m))
        if args.dump:
            args.dump.write_text(json.dumps(events, ensure_ascii=False, indent=1), encoding="utf-8")
        for ev in sorted(events, key=lambda e: e["startTime"]):
            start = datetime.fromtimestamp(ev["startTime"] / 1000, ROME)
            print(f"{start:%d/%m %H:%M}  {ev['category']:<8} {ev['priceType']:<7} "
                  f"{ev['title'][:55]:<55}  {ev['city'][:18]:<18} {ev['province']:<2} {ev['geohash']}")
        return 0
    ok_hosts = set().union(*(source_hosts(SOURCES[n]) for n, st in stats.items() if st["error"] is None))
    collected = stats  # `write` restituisce le sue statistiche con lo stesso nome
    checker = None
    cities: dict[str, list] = {}  # righe dei c_<slug>, per i tagli in sitemap
    try:
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(30, connect=CONNECT_TIMEOUT),
                          follow_redirects=True) as live_client:
            if not args.no_liveness:  # controllo di pagina prima di segnare un evento come sparito (#56)
                mac_results = read_mac_results(args.fonti_mac, now) if args.fonti_mac and args.fonti_mac.is_dir() else {}
                mac_hosts, mac_shared = mac_host_info(SOURCES, mac_list())  # anche senza artifact: niente richieste (#70)
                if not mac_results:
                    log.warning("Verdetti del Mac assenti, scaduti o vuoti: le pagine delle sue fonti restano visibili, senza richieste")
                checker = LiveChecker(live_client, {ev["sourceUrl"] for ev in events if ev.get("sourceUrl")}, HERE / ".httpcache",
                                      precomputed=mac_results, mac_hosts=mac_hosts,
                                      https_hosts=https_host_set(SOURCES))
            stats = write(events, now, ok_hosts, args.horizon_days, {slugify(SOURCES[n].region) for n in names},
                          max_writes=args.max_writes, max_reads=args.max_reads, excluded={x["id"] for x in excluded},
                          manifest_dir=HERE / "manifests", reconcile=args.reconcile, with_bundles=True, still_online=checker,
                          cities=cities)
    except QuotaExceeded as e:
        log.error("%s", e)
        slugs = sorted(regions_run)
        print(f"::error title=Import: tetto di quota::{', '.join(slugs)}: {e}. Può ripetersi ai prossimi import: controlla la causa e le "
              f"letture e scritture di oggi, poi lancio manuale con regione={slugs[0]} (un job solo ha tutto il budget)", flush=True)
        return 2
    if checker is not None:
        log_mac_verdicts(checker, len(mac_results), mac_shared)
        log.info("Controllo pagine degli eventi non più in lista: %s", ", ".join(f"{k} {v}" for k, v in checker.stats.items()))
        if checker.unknown_by_host:
            log.info("Pagine «unknown» per host (motivo, numero): %s", checker.unknown_summary())
    from db import client as firestore_client

    db = firestore_client()
    failed = {n for n, st in collected.items() if st["error"]}
    previous = previous_coverage(db, {slugify(SOURCES[n].region) for n in failed})
    stats["reads"] += len({slugify(SOURCES[n].region) for n in failed})
    coverage_docs: dict[str, dict] | None = None
    if not args.source:  # con --source il conteggio per comune sarebbe parziale
        coverage_docs = {}
        reads, writes, stats["coverage_bytes"] = write_coverage(db, events, names, centers, int(now.timestamp() * 1000), failed,
                                                                previous, coverage_docs)
        stats["reads"] += reads
        stats["writes"] += writes
        month_regions = {slugify(SOURCES[n].region): SOURCES[n].region for n in names
                         if not is_regional(SOURCES[n]) and slugify(SOURCES[n].region) not in held}  # tenute: niente 0 «da oggi»
        if month_regions:
            reads, writes = write_month_stats(db, events, month_regions, now)
            stats["reads"] += reads
            stats["writes"] += writes
    else:  # i bundle delle liste sono cambiati: una version nuova, scritta per ultima, li rende visibili alla webapp
        stats["writes"] += bundles.bump_version(db, int(now.timestamp() * 1000))
    if args.sitemap_out and not args.source and regions_run - set(held):  # con --source l'elenco sarebbe parziale; le regioni tenute non hanno una parte nuova
        import sitemap

        import weekend

        now_ms = int(now.timestamp() * 1000)
        sitemap.write_part(args.sitemap_out, "+".join(sorted(regions_run - set(held))), sitemap.part_rows(events, now_ms),
                           now_ms, weekend=weekend.part_rows(events, now_ms), cities=sitemap.city_rows(cities, events))
    if args.stats_out:
        args.stats_out.write_text(json.dumps(stats | {
            "region": "+".join(sorted({slugify(SOURCES[n].region) for n in names})), "events": len(events), "excluded": len(excluded),
            "sources": len(names), "geocode": geocoder.requests, "deferred": len(geocoder.deferred),
            "skipped_sources": skipped_sources(collected, previous), "source_events": source_events(collected), "net": net,
            "zeroed_groups": zeroed_groups(collected, health, now.date(), lambda n: source_net(n, gate)),
            "idle_sources": idle_sources(collected, health, now.date()),
            "held_regions": [{"region": r} | v for r, v in sorted(held.items())],
            "coverage": coverage_metrics(collected, coverage_docs, state, health, now.date()),
            "retried_ok": sorted(SOURCES[n].city for n, st in collected.items() if st.get("retry") == "ok" or st.get("late") == "ok")}), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
