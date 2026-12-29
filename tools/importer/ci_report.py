"""Supporto al workflow import-events.yml.

  python ci_report.py matrix                       # regioni con fonti attive e quote per job → GITHUB_OUTPUT
  python ci_report.py summary <cartella> [cleanup.json]   # riepilogo unico → stdout e GITHUB_STEP_SUMMARY
  python ci_report.py simulate [regioni.json]      # quote per giorno della settimana (scenario Italia)
  python ci_report.py sizes <cartella> <sizes.json>   # aggiorna gli eventi per regione (minimo di letture e tetto di scritture del job)
  python ci_report.py check-drop <cartella> <calo.json>   # avviso di calo (#89): scrive drop=true e report in GITHUB_OUTPUT, esce sempre 0
  python ci_report.py guard                        # avvio automatico: go=false se l'import completo del giorno d'import (dalle 08:17 UTC) c'è già; la riserva notturna salta
  python ci_report.py mac-summary <esiti.json>     # riepilogo di scarica-fonti.yml dagli esiti di scarica.py --report
  python ci_report.py mac-artifact <cartella>      # scarica i dati del Mac mini (ultimo artifact fonti-mac non scaduto prodotto su main)
  python ci_report.py retry <comando...>           # esegue il comando e, se esce con 1 (nessun evento raccolto), lo ripete una volta

Quote Spark giornaliere (50.000 letture, 20.000 scritture, 20.000 cancellazioni) divise tra i job della matrice.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from geo import slugify
from registry import read_rows

QUOTA = {"reads": 50_000, "writes": 20_000, "deletes": 20_000}
BUDGET = {"reads": 40_000, "writes": 15_000, "geocode": 3_000}  # con margine, vedi run.py


HOLD_DAYS_TXT = 3  # = run.HOLD_DAYS (ci_report non importa run.py: dipende solo dal registro); un test li tiene allineati
SKIPPED_SHARE = 0.05  # oltre questa quota di fonti saltate il job segnala un avviso
BIG_COMUNE = 50  # un comune che ieri aveva più di tanti eventi e oggi non risponde segnala sempre un avviso


# Avviso di calo (#89): soglie in un solo punto, descritte in docs/importer.md («Avviso di calo»).
DROP_WINDOW = 7  # giorni precedenti confrontati con oggi (la media assorbe il calo del fine settimana)
DROP_MIN_DAYS = 3  # storico minimo per giudicare: prima l'avviso tace
DROP_REGION_PCT = 0.20  # una regione sotto la media di oltre il 20% avvisa
DROP_REGION_MIN_AVG = 30  # sotto questa media (eventi per regione) il numero è rumore (Molise, Basilicata)
DROP_REGION_MIN_DELTA = 10  # e il calo deve valere almeno tanti eventi: in una regione piccola il 20% sono pochi eventi (Umbria 30/11: -7,5)
DROP_SOURCE_MIN = 10  # una fonte con almeno tanti eventi in ognuno dei giorni della finestra che oggi è a zero, senza errore, avvisa
ZERO_GROUP_MIN = 4  # fonti attive della stessa rete (run.zeroed_groups) a zero senza errore nello stesso giorno: avviso rosso
ZERO_GROUP_SHARE = 0.5  # e almeno questa quota delle fonti attive della rete (la fine degli eventi natalizi azzera fonti sparse su molti hosting)
DROP_HISTORY_DAYS = 14  # storico conservato nella cache
DROP_KEEP_SOURCE_MAX = 5  # nello storico restano solo le fonti che hanno avuto almeno tanti eventi in un giorno


RECONCILE_WEIGHT = 7  # una riconciliazione legge ~tutti gli eventi della regione: pesa come 7 giorni di import normale
TURNOVER = 0.07  # quota di eventi nuovi o modificati ogni giorno (stima, vedi README §10)
HORIZON_DAYS = 60


def reconcile_days(weights: dict[str, int]) -> dict[str, int]:
    """Giorno della settimana (0 = lunedì) in cui ogni regione si riconcilia con Firestore.

    LPT deterministico: le regioni più pesanti per prime, ciascuna nel giorno meno carico (a parità, il primo).
    Non dipende dall'ordine d'ingresso, quindi lo stesso input dà sempre la stessa assegnazione."""
    load = [0] * 7
    out: dict[str, int] = {}
    for region in sorted(weights, key=lambda r: (-weights[r], r)):
        day = min(range(7), key=lambda d: (load[d], d))
        load[day] += weights[region]
        out[region] = day
    return out


# senza manifest valido il job rilegge tutti i documenti della regione (con i passati) e tutti i bundle toccati: in
# riconciliazione ~1,95 letture per evento (run 51284681566 e 51008796943), più i bundle, da contare anch'essi nel tetto
FLOOR_FACTOR = 2.5
FLOOR_MIN = 50


def read_floor(events: int) -> int:
    return int(events * FLOOR_FACTOR) + FLOOR_MIN


# base di ogni job nel riparto delle scritture: copre importState e i bundle di una regione piccola; una regione nuova grande va lanciata da sola (#172)
WRITE_BASE = 150


def matrix(rows: list[dict], only: str = "", weekday: int | None = None, force_reconcile: bool = False,
           sizes: dict[str, int] | None = None) -> dict:
    """Regioni da importare con il budget di letture e di scritture per job.

    `sizes` (slug → eventi dell'ultimo import) fissa un minimo per regione: il peso in fonti non basta, perché una sola
    fonte regionale (Trentino-Alto Adige: 88 comuni ma ~1.800 eventi) può valere migliaia di letture se il manifest è
    scaduto. Il minimo si riserva per primo, il resto si divide come prima; se i minimi non stanno nel budget vale la
    sola proporzione (il budget totale non si supera mai).

    Il giorno di riconciliazione si assegna su tutte le regioni attive (anche con `only`), così non cambia
    quando si lancia una regione sola. Il budget di 40.000 letture si divide in proporzione al peso
    (fonti attive) × 7 per chi si riconcilia oggi: la somma non supera mai il budget.

    Il budget di 15.000 scritture si divide in proporzione a eventi (`sizes`) + WRITE_BASE, quindi anche questa somma non
    supera il budget; senza `sizes` le parti sono uguali. Con `only` il job ha tutto il budget."""
    weights: dict[str, int] = {}
    for r in rows:
        if r["stato"] == "attivo":
            weights[slugify(r["regione"])] = weights.get(slugify(r["regione"]), 0) + 1
    days = reconcile_days(weights)
    regions = [r for r in sorted(weights) if not only or r == slugify(only)]
    n = max(1, len(regions))
    flags = {r: force_reconcile or (weekday is not None and days[r] == weekday) for r in regions}
    shares = {r: weights[r] * (RECONCILE_WEIGHT if flags[r] else 1) for r in regions}
    total = sum(shares.values()) or 1
    floors = {r: read_floor(sizes.get(r, 0)) if sizes and sizes.get(r) else 0 for r in regions}
    spare = BUDGET["reads"] - sum(floors.values())
    if spare < 0:
        floors, spare = dict.fromkeys(regions, 0), BUDGET["reads"]
    weight = {r: (sizes or {}).get(r, 0) + WRITE_BASE for r in regions}
    heavy = sum(weight.values()) or 1
    include = [{"region": r, "reads": floors[r] + spare * shares[r] // total,
                "writes": BUDGET["writes"] * weight[r] // heavy, "reconcile": flags[r]} for r in regions]
    return {"regions": regions, "include": include, "geocode": BUDGET["geocode"] // n}


def update_sizes(stats: list[dict], old: dict[str, int]) -> dict[str, int]:
    """Eventi per regione dall'ultimo import riuscito; le regioni senza statistiche (job fallito) mantengono il valore precedente."""
    new = dict(old)
    for s in stats:
        if s.get("region") and s.get("events"):
            new[s["region"]] = int(s["events"])
    return new


def skipped_value(region: str, x: dict, days: dict, past: list[str]) -> int:
    """Eventi che una fonte saltata oggi dava negli ultimi giorni (restano in Firestore): l'ultimo valore dello storico per fonte;
    senza storico (fonte con meno di DROP_KEEP_SOURCE_MAX eventi) gli eventi di ieri del comune. Una fonte regionale senza storico vale 0:
    il suo «ieri» è il totale della regione e gonfierebbe la compensazione."""
    key = f"{region}/{x.get('source')}"
    for d in reversed(past):
        if key in days[d].get("sources", {}):
            return int(days[d]["sources"][key])
    return 0 if x.get("regional") else int(x.get("before") or 0)


def check_drop(stats: list[dict], history: dict, today: str, explained: list[str] | None = None) -> tuple[list[str], dict]:
    """(messaggi, storico aggiornato). Confronta oggi con la media dei DROP_WINDOW giorni precedenti dello storico.

    Regione: avvisa se ha DROP_REGION_PCT in meno della media, e almeno DROP_REGION_MIN_DELTA eventi in meno (con almeno
    DROP_MIN_DAYS giorni di storico e media da DROP_REGION_MIN_AVG). Agli eventi di oggi si sommano quelli delle fonti saltate
    (`skipped_sources`: restano in Firestore e sono ancora visibili): un calo che sparisce con quella somma è spiegato dalle fonti
    saltate, non avvisa e finisce in `explained` (segnale giallo, se la lista è passata). Fonte: avvisa se oggi ha risposto (nessun
    errore: le fonti in errore non sono in `source_events`) con zero eventi, mentre in almeno DROP_MIN_DAYS giorni della finestra ne
    aveva DROP_SOURCE_MIN o più. Gruppo di rete (`zeroed_groups` di run.py): ZERO_GROUP_MIN o più fonti attive della stessa rete, e
    almeno ZERO_GROUP_SHARE di quelle attive, a zero senza errore (caso Macerata: fonti piccole, nessuna sopra la soglia per fonte).
    history: {"days": {AAAA-MM-GG: {"regions": {slug: n}, "sources": {"regione/fonte": n}}}}; per la regione si salvano gli eventi
    visibili (oggi + fonti saltate). Oggi non entra nel confronto, quindi rilanciare lo stesso giorno dà lo stesso esito."""
    days = history.get("days") if isinstance(history.get("days"), dict) else {}
    past = sorted(d for d in days if d < today)[-DROP_WINDOW:]
    msgs: list[str] = []
    stats = [s for s in stats if s.get("region") not in {h["region"] for h in s.get("held_regions", [])}]  # tenute: né calo né storico
    visible: dict[str, int] = {}
    for s in sorted(stats, key=lambda s: s.get("region", "")):
        region, events = s.get("region"), s.get("events")
        if not region or events is None:
            continue
        skipped = [x for x in s.get("skipped_sources", []) if x.get("region", region) == region]
        comp = sum(skipped_value(region, x, days, past) for x in skipped)
        visible[region] = events + comp
        vals = [days[d]["regions"][region] for d in past if region in days[d].get("regions", {})]
        if len(vals) >= DROP_MIN_DAYS and (avg := sum(vals) / len(vals)) >= DROP_REGION_MIN_AVG:
            def low(n: int) -> bool:
                return n < avg * (1 - DROP_REGION_PCT) and avg - n >= DROP_REGION_MIN_DELTA
            head = f"Regione {region}: oggi {events} eventi, media degli ultimi {len(vals)} giorni {avg:.1f} ({(events - avg) / avg:+.0%})"
            if low(events) and comp and not low(events + comp):
                if explained is not None:
                    explained.append(f"{head}; {len(skipped)} {'fonte saltata valeva' if len(skipped) == 1 else 'fonti saltate valevano'} {comp} eventi, con quelli {events + comp} "
                                     f"({(events + comp - avg) / avg:+.0%}): calo spiegato dalle fonti saltate")
            elif low(events):
                msgs.append(head + (f"; contando i {comp} eventi delle fonti saltate sarebbero {events + comp}" if comp else ""))
        for name, n in sorted((s.get("source_events") or {}).items()):
            vals = [days[d]["sources"][f"{region}/{name}"] for d in past if f"{region}/{name}" in days[d].get("sources", {})]
            big_days = [v for v in vals if v >= DROP_SOURCE_MIN]  # un solo zero nella finestra (anti-bot, ieri) non zittisce l'avviso
            if n == 0 and len(vals) >= DROP_MIN_DAYS and len(big_days) >= DROP_MIN_DAYS:
                msgs.append(f"Fonte {region}/{name}: oggi 0 eventi senza errore, media degli ultimi {len(big_days)} giorni con eventi {sum(big_days) / len(big_days):.1f}")
        for g in s.get("zeroed_groups") or []:
            if len(g["zeroed"]) >= ZERO_GROUP_MIN and len(g["zeroed"]) >= g["active"] * ZERO_GROUP_SHARE:
                msgs.append(f"Regione {g['region']}, rete {g['net']}: {len(g['zeroed'])} fonti su {g['active']} attive a 0 eventi senza errore: "
                            f"{', '.join(g['zeroed'][:12])}{'…' if len(g['zeroed']) > 12 else ''}")
    today_doc = days.get(today, {"regions": {}, "sources": {}})
    new_days = {**days, today: {"regions": {**today_doc.get("regions", {}), **{r: n for r, n in visible.items()}},
                                "sources": {**today_doc.get("sources", {}), **{f"{s['region']}/{n}": v for s in stats if s.get("region") for n, v in (s.get("source_events") or {}).items()}}}}
    kept = sorted(new_days)[-DROP_HISTORY_DAYS:]
    new_days = {d: new_days[d] for d in kept}
    peak: dict[str, int] = {}
    for d in kept:
        for k, v in new_days[d]["sources"].items():
            peak[k] = max(peak.get(k, 0), v)
    for d in kept:
        new_days[d]["sources"] = {k: v for k, v in new_days[d]["sources"].items() if peak[k] >= DROP_KEEP_SOURCE_MAX}
    return msgs, {"days": new_days}


def load_history(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}  # cache assente o corrotta: nessun giudizio finché lo storico non si ricostruisce


def simulate(regions: dict[str, dict]) -> dict:
    """Quote per giorno della settimana nello scenario dato.

    regions: slug → {"events": N, "sources": comuni attivi}. Modello: ogni giorno importState (1) + eventi manuali
    (1) + nuovi eventi in lettura; nel giorno assegnato la riconciliazione legge tutti gli eventi. Scritture:
    eventi cambiati + 2 importState + 1 coverage per regione. Cancellazioni: la pulizia elimina ~eventi/60 al
    giorno. Durata: 3 min + 0,15 min per fonte, regioni in parallelo su 4 job."""
    days = reconcile_days({r: v["sources"] for r, v in regions.items()})
    table = []
    for d in range(7):
        reads = writes = 0
        minutes = []
        for r, v in regions.items():
            changed = round(v["events"] * TURNOVER)
            reads += 2 + changed + (v["events"] if days[r] == d else 0)
            writes += changed + 3
            minutes.append(3 + 0.15 * v["sources"])
        deletes = round(sum(v["events"] for v in regions.values()) / HORIZON_DAYS)
        reads += deletes + 1  # la pulizia legge ciò che elimina
        makespan = max(max(minutes), sum(minutes) / 4) if minutes else 0
        table.append({"day": d, "reads": reads, "writes": writes, "deletes": deletes, "minutes": round(makespan),
                      "user_reads": QUOTA["reads"] - reads,
                      "worst": max(reads / QUOTA["reads"], writes / QUOTA["writes"], deletes / QUOTA["deletes"])})
    return {"days": table, "assignment": days}


DAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


def simulate_text(sim: dict) -> str:
    lines = ["| giorno | letture | scritture | cancellazioni | durata job | letture per gli utenti | quota peggiore | riconciliano |",
             "|---|---|---|---|---|---|---|---|"]
    for t in sim["days"]:
        who = ", ".join(r for r, d in sorted(sim["assignment"].items()) if d == t["day"]) or "-"
        flag = " ⚠️" if t["worst"] > 0.8 else ""
        lines.append(f"| {DAYS[t['day']]} | {t['reads']} | {t['writes']} | {t['deletes']} | ~{t['minutes']} min | "
                     f"{t['user_reads']} | {t['worst']:.0%}{flag} | {who} |")
    return "\n".join(lines)


def skipped_report(stats: list[dict]) -> tuple[list[str], list[str]]:
    """(righe del riepilogo, avvisi ::warning) per le fonti che non hanno risposto nemmeno al secondo tentativo.

    Avviso se sono più del 5% delle fonti dell'import o se tra loro c'è un comune (o una fonte regionale) con più di 50 eventi
    ieri. Il job resta verde ma la pagina dell'esecuzione mostra l'avviso: l'import non fallisce, la copertura di ieri resta."""
    total = sum(s.get("sources", 0) for s in stats)
    skipped = sorted((x for s in stats for x in s.get("skipped_sources", [])), key=lambda x: (-x["before"], x["region"], x["city"]))
    recovered = sorted(c for s in stats for c in s.get("retried_ok", []))
    held = sorted((h for s in stats for h in s.get("held_regions", [])), key=lambda h: h["region"])
    lines = []
    warnings = [f"::warning title=Import: regione a zero eventi::{h['region']}: 0 eventi oggi, ieri {h['before']}; tenuti quelli di ieri "
                f"(giorno {h['days']} di {HOLD_DAYS_TXT}{', domani il job fallisce se resta a zero' if h['left'] <= 0 else ''})." for h in held]
    if held:
        lines += ["", f"### ⚠️ Regioni a zero eventi: {len(held)}", "",
                  "Nessun evento anche alla rilettura senza cache: gli eventi di ieri restano in Firestore e la copertura è mantenuta. "
                  f"Se la regione resta a zero per {HOLD_DAYS_TXT} giorni consecutivi il job fallisce.", "",
                  "| regione | eventi ieri | giorno a zero | tolleranza residua (giorni) |", "|---|---|---|---|"]
        lines += [f"| {h['region']} | {h['before']} | {h['days']} | {max(0, h['left'])} |" for h in held]
    if recovered:
        lines += ["", f"Fonti recuperate al secondo tentativo: {len(recovered)} ({', '.join(recovered[:30])}{'…' if len(recovered) > 30 else ''})."]
    if not skipped:
        return lines, warnings
    share = len(skipped) / max(1, total)
    big = [x for x in skipped if x["before"] > BIG_COMUNE and not x.get("regional")]  # «ieri» di una fonte regionale è il totale della regione
    lines += ["", f"### ⚠️ Fonti saltate: {len(skipped)} su {total} ({share:.0%})", "",
              "Non hanno risposto nemmeno al secondo tentativo: i loro eventi restano in Firestore e la copertura di ieri è stata mantenuta.", "",
              "| comune | regione | eventi ieri | errore |", "|---|---|---|---|"]
    lines += [f"| {x['city']} | {x['region']} | {x['before']} | {x['error'].replace('|', '/')} |" for x in skipped]
    if share > SKIPPED_SHARE or big:
        why = [f"{len(skipped)} {'fonte' if len(skipped) == 1 else 'fonti'} su {total} ({share:.0%}) non {'ha' if len(skipped) == 1 else 'hanno'} risposto"] if share > SKIPPED_SHARE else []
        if big:
            why.append("comuni con più di %d eventi: %s" % (BIG_COMUNE, ", ".join(f"{x['city']} ({x['before']})" for x in big[:10])))
        warnings.append("::warning title=Import: fonti saltate::" + "; ".join(why) + ". Elenco nel riepilogo dell'esecuzione.")
    return lines, warnings


def coverage_report(stats: list[dict]) -> list[str]:
    """Righe del riepilogo con le metriche di copertura (stats[i]["coverage"], vedi run.coverage_metrics): eventi visibili,
    comuni con almeno un evento, fonti in errore, parcheggiate o in cluster, età dell'ultimo successo, subnet giù e rete.
    Vuoto se nessuna regione le ha (statistiche di prima, o prove con --source)."""
    rows = [s for s in stats if s.get("coverage")]
    if not rows:
        return []
    c = {k: sum((s["coverage"].get(k) or 0) for s in rows) for k in ("visible", "comuni_with_events", "comuni", "sources",
                                                                        "sources_error", "sources_parked", "sources_cluster", "never_ok")}
    oldest = max((s["coverage"]["oldest_ok_days"] for s in rows if s["coverage"].get("oldest_ok_days") is not None), default=None)
    today_events = sum(s["events"] for s in rows)
    lines = ["", "### Copertura", "",
             "| regione | fonti | in errore | parcheggiate | in cluster | eventi oggi | eventi visibili | comuni con eventi | ultimo successo più vecchio |",
             "|---|---|---|---|---|---|---|---|---|"]
    for s in sorted(rows, key=lambda s: s["region"]):
        m = s["coverage"]
        age = "" if m.get("oldest_ok_days") is None else f"{m['oldest_ok_days']} g"
        vis = "" if m.get("visible") is None else m["visible"]
        com = "" if m.get("comuni") is None else f"{m['comuni_with_events']} su {m['comuni']}"
        lines.append(f"| {s['region']} | {m['sources']} | {m['sources_error']} | {m['sources_parked']} | {m['sources_cluster']} | "
                     f"{s['events']} | {vis} | {com} | {age} |")
    lines += ["", f"**Copertura**: {c['visible']} eventi visibili (stima, {today_events} estratti oggi), "
              f"{c['comuni_with_events']} comuni con almeno un evento su {c['comuni']}; "
              f"{c['sources']} fonti, {c['sources_error']} in errore ({c['sources_parked']} parcheggiate, {c['sources_cluster']} in cluster); "
              f"ultimo successo più vecchio: {'-' if oldest is None else str(oldest) + ' giorni'}, {c['never_ok']} fonti mai riuscite."]
    down = [(s["region"], d) for s in rows for d in s["coverage"].get("clusters_down", [])]
    if down:
        lines += ["", "### ⚠️ Cluster di rete non raggiungibili", "",
                  "Più siti dello stesso hosting non rispondono dal runner: non sono stati parcheggiati uno a uno e si riprovano al prossimo import.", "",
                  "| subnet | regione | fonti | giù dal |", "|---|---|---|---|"]
        lines += [f"| {d['subnet']} | {r} | {d['sources']} | {d['since']} |" for r, d in down]
    outages = [(s["region"], o) for s in rows for o in s["coverage"].get("outages", [])]
    if outages:
        lines += ["", "Interruzioni di rete risolte di recente: " + "; ".join(f"{o['subnet']} ({r}, dal {o['since']} al {o['until']})" for r, o in outages) + "."]
    net = [s["net"] for s in rows if s.get("net")]
    if net:
        lines += ["", "Rete: " + "; ".join(f"{s['region']} {s['net']['throttle_s']:.0f} s di attesa per i limiti, "
                                          f"{s['net']['cooldowns']} pause di subnet, picco {max((v['peak60'] for v in s['net']['top_ips'].values()), default=0)}/min per IP"
                                          for s in sorted(rows, key=lambda s: s["region"]) if s.get("net")) + "."]
    return lines


COVERAGE_WARN = 0.5  # tutta Italia starebbe al 90% del limite: a metà c'è ancora tempo per ridurre i campi


def coverage_size_report(stats: list[dict]) -> tuple[list[str], list[str]]:
    """(righe del riepilogo, avvisi ::warning) sulla dimensione di bundles/coverage, comune a tutte le regioni: vale la più grande
    tra i job (stats[i]["coverage_bytes"]). Vuoto se nessuno l'ha calcolata (--source, statistiche di prima)."""
    size = max((s.get("coverage_bytes", 0) for s in stats), default=0)
    if not size:
        return [], []
    from bundles import MAX_COVERAGE  # qui: guard e plan girano senza le dipendenze di bundles

    line = f"Bundle coverage: {size} byte su {MAX_COVERAGE} ({size / MAX_COVERAGE:.0%})."
    if size > MAX_COVERAGE:
        # ogni job unisce la sua regione al bundle già scritto: restano ferme solo quelle che lo porterebbero oltre
        over = ", ".join(sorted(s["region"] for s in stats if s.get("coverage_bytes", 0) > MAX_COVERAGE))
        why = f"copertura non aggiornata per {over}: ricerca dei luoghi e pagine regione restano quelle di prima."
    elif size >= COVERAGE_WARN * MAX_COVERAGE:
        why = "oltre metà del limite, ridurre i campi prima di superarlo."
    else:
        return ["", line], []
    return ["", f"⚠️ {line} {why[0].upper()}{why[1:]}"], [f"::warning title=Bundle coverage::{line} {why[0].upper()}{why[1:]}"]


def idle_report(stats: list[dict]) -> list[str]:
    """Righe del riepilogo con le fonti attive senza eventi da 4 settimane (stats[i]["idle_sources"], vedi run.idle_sources).
    Solo informativa: nessun avviso, nessun effetto su check_drop. Vuoto se non ce ne sono."""
    rows = sorted((x for s in stats for x in s.get("idle_sources") or []), key=lambda x: (x["region"], x["city"]))
    if not rows:
        return []
    lines = ["", "### Fonti attive senza eventi da 4 settimane", "",
             "Rispondono ma non pubblicano eventi. Per declassarle: `python activate.py --declassa <nome>[,<nome>]`; "
             "il ricontrollo settimanale le riattiva quando tornano eventi.", "",
             "| comune | regione | nome | ultimo evento |", "|---|---|---|---|"]
    lines += [f"| {x['city']} | {x['region']} | {x['name']} | {x.get('lastEventsAt') or 'mai'} |" for x in rows]
    return lines


def summary(stats: list[dict], cleanup: dict | None) -> str:
    cleanup = cleanup or {}
    head = ["| regione | comuni | eventi | letture | confronto | scritture | invariati | nascosti | geocoding | rimandati |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for s in sorted(stats, key=lambda s: s["region"]):
        head.append(f"| {s['region']} | {s.get('sources', '')} | {s['events']} | {s['reads']} | {s.get('compare', '')} | {s['writes']} | "
                    f"{s['unchanged']} | {s['hidden']} | {s.get('geocode', 0)} | {s.get('deferred', 0)} |")
    total = {k: sum(s.get(k, 0) for s in stats) for k in ("events", "reads", "writes", "unchanged", "hidden")}
    reads, deletes = total["reads"] + cleanup.get("reads", 0), cleanup.get("deleted", 0)
    lines = ["## Import eventi", "", *head, "",
             f"**Totali**: {total['events']} eventi, {total['unchanged']} invariati, {total['hidden']} nascosti.", "",
             "| quota Spark | usata | limite | |", "|---|---|---|---|"]
    for name, used, key in (("letture", reads, "reads"), ("scritture", total["writes"], "writes"),
                            ("cancellazioni", deletes, "deletes")):
        lines.append(f"| {name} | {used} | {QUOTA[key]} | {'⚠️ oltre il 75%' if used > 0.75 * QUOTA[key] else 'ok'} |")
    if cleanup:
        lines += ["", f"Pulizia: {cleanup.get('deleted', 0)} documenti eliminati su {cleanup.get('due', 0)} da eliminare."]
    lines += coverage_report(stats)
    lines += coverage_size_report(stats)[0]
    lines += idle_report(stats)
    lines += skipped_report(stats)[0]
    return "\n".join(lines)


MARKER = re.compile(r"^guard \(dry_run=(\w*), regione=([^)]*)\)$")  # nome del job guard: gli input del run, che l'API non espone


def is_full_import(run: dict, jobs: list[dict]) -> bool:
    """Import completo = workflow import-events, avviato da schedule o workflow_dispatch, non dry-run, senza regione,
    con il job `plan` partito (un run che ha saltato per il guard non è un import). Gli input si leggono dal nome del
    job `guard` (l'API dei run non li dà); i run senza quel nome (precedenti) si deducono dai job: più regioni e pulizia non saltata."""
    if run["event"] not in ("schedule", "workflow_dispatch") or run.get("conclusion") in ("cancelled", "skipped"):
        return False
    by_name = {j["name"]: j for j in jobs}
    if "plan" not in by_name or by_name["plan"]["conclusion"] == "skipped":
        return False
    marker = next((m for j in jobs if (m := MARKER.match(j["name"]))), None)
    if marker:
        return marker[1] != "true" and not marker[2].strip()
    return sum(j["name"].startswith("import (") for j in jobs) > 1 and by_name.get("cleanup", {}).get("conclusion") != "skipped"


WORKER_UTC = (8, 17)  # ora UTC del Cron Trigger del Worker (scheduler/wrangler.toml, «17 8 * * *»): un test li tiene allineati
MAC_UTC = (6, 45)  # idem per scarica-fonti.yml (Mac mini), «45 6 * * *»


def window_start(now: datetime, at: tuple[int, int] = WORKER_UTC) -> datetime:
    """Inizio del «giorno d'import» in corso: l'ultima volta che l'orologio ha segnato WORKER_UTC. Il giorno d'import va da quell'ora
    alla stessa ora del giorno dopo (come il reset della quota Firestore, che avviene prima), non da mezzanotte UTC: un'esecuzione
    notturna di riserva appartiene all'import del giorno prima, non a quello che il Worker farà alle 08:17."""
    now = now.astimezone(timezone.utc)
    start = now.replace(hour=at[0], minute=at[1], second=0, microsecond=0)
    return start if now >= start else start - timedelta(days=1)


def started_at(run: dict, jobs: list[dict] | None = None) -> datetime:
    """Avvio effettivo del run. Non `created_at` (una riserva creata alle 01:59 può partire alle 15:15) e non `run_started_at` da solo:
    un re-run («Re-run failed jobs») lo sposta in avanti (13/12: avviato alle 01:59, run_attempt 2 alle 15:15) e un import di ieri
    sembrerebbe di oggi. Il job `guard` conserva l'ora originale, quindi vale il suo `started_at`; senza, run_started_at e created_at."""
    guard_job = [j["started_at"] for j in jobs or [] if (MARKER.match(j.get("name", "")) or j.get("name") == "guard") and j.get("started_at")]
    raw = min(guard_job) if guard_job else run.get("run_started_at") or run["created_at"]
    return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(timezone.utc)


def import_done_today(runs: list[dict], since: datetime, current_id: int, jobs_of, counts=is_full_import) -> bool:
    """True se dall'inizio del giorno d'import (`since`) è già partito un altro import completo: in corso o terminato, riuscito o no.
    jobs_of(run_id) → job del run [{name, conclusion, started_at}]. Un run che ha saltato per il guard non è un import (vedi is_full_import).
    I job si leggono solo dei run che possono contare: l'avvio originale non è mai dopo run_started_at."""
    for r in runs:
        if r["id"] == current_id or r["event"] not in ("schedule", "workflow_dispatch") or started_at(r) < since:
            continue
        jobs = jobs_of(r["id"])
        if started_at(r, jobs) >= since and counts(r, jobs):
            return True
    return False


def guard_decision(auto: bool, event: str, now: datetime, runs: list[dict], current_id: int, jobs_of) -> tuple[bool, str, str]:
    """(go, messaggio, avviso). I lanci manuali (auto falso) partono sempre. Con auto (schedule o Worker) si salta se nel giorno
    d'import in corso c'è già un import completo. Una riserva `schedule` prima dell'ora del Worker guarda lo stesso giorno d'import di ieri:
    se c'è salta (il Worker farà l'import dopo il Mac), se manca parte con un avviso, così un Worker rotto non cancella l'import."""
    if not auto:
        return True, "Lancio manuale: parto.", ""
    start = window_start(now)
    done = import_done_today(runs, start, current_id, jobs_of)
    early = event == "schedule" and start.date() < now.astimezone(timezone.utc).date()  # la finestra è iniziata ieri: non sono ancora le 08:17
    at = f"{WORKER_UTC[0]:02d}:{WORKER_UTC[1]:02d}"
    if done and early:
        return False, f"Riserva partita prima dell'orario del Worker: salto, l'import parte alle {at} UTC dopo il Mac.", ""
    if done and event != "schedule" and start.date() < now.astimezone(timezone.utc).date():
        return False, (f"Avvio automatico prima delle {at} UTC: l'import del giorno d'import è già partito ieri, salto "
                       "(per forzarlo: lancio manuale senza auto)."), ""
    if done:
        return False, "Import completo di oggi già avviato: salto.", ""
    if early:
        return True, "Riserva partita prima dell'orario del Worker, ma ieri l'import non c'è stato: parto.", \
            f"Import di ieri non trovato: il Worker non è partito alle {at} UTC di ieri, la riserva fa l'import ora."
    return True, "Nessun import completo oggi: parto.", ""


def is_mac_run(run: dict, jobs: list[dict]) -> bool:
    """Giro del Mac che vale: `scarica` eseguito e riuscito o in corso (con `if-no-files-found: error` riuscito = artifact c'è).
    Un run che ha saltato `scarica` per il guard risulta success ma non ha dati; uno `scarica` fallito non conta, così la riserva riprova."""
    if run["event"] not in ("schedule", "workflow_dispatch") or run.get("conclusion") in ("cancelled", "skipped"):
        return False
    return any(j["name"] == "scarica" and j["conclusion"] in ("success", None) for j in jobs)


def mac_guard_decision(event: str, now: datetime, runs: list[dict], current_id: int, jobs_of) -> tuple[bool, str, str]:
    """(go, messaggio, avviso) per scarica-fonti.yml. workflow_dispatch (Worker, lanci manuali) parte sempre. Una riserva `schedule` guarda
    la finestra 06:45-06:45 UTC in corso; prima delle 06:45 è quella di ieri e, se manca il giro, il Worker non è partito."""
    if event != "schedule":
        return True, "Avvio dal Worker o manuale: parto.", ""
    start = window_start(now, MAC_UTC)
    if import_done_today(runs, start, current_id, jobs_of, is_mac_run):
        return False, "Giro del Mac già fatto o in corso nella finestra: salto la riserva.", ""
    if start.date() < now.astimezone(timezone.utc).date():
        return True, "Riserva prima delle 06:45 UTC e nessun giro ieri: parto.", \
            "Worker del Mac non partito alle 06:45 di ieri: la riserva scarica ora"
    return True, "Nessun giro del Mac nella finestra: parto.", ""


def guard(workflow: str = "import-events.yml", title: str = "Import: riserva senza Worker", at: tuple[int, int] = WORKER_UTC,
          decide=None) -> bool:
    """Scrive go=true/false in GITHUB_OUTPUT e l'esito nel riepilogo del run. AUTO = schedule o auto=true, EVENT = github.event_name.
    Con `decide` (Mac) la decisione è sua; se GitHub non risponde parte."""
    repo, now = os.environ.get("GITHUB_REPOSITORY", ""), datetime.now(timezone.utc)
    auto = (os.environ.get("EVENT") == "schedule") if decide else os.environ.get("AUTO") == "true"  # il dispatch non interroga l'API
    runs: list[dict] = []

    def gh(path: str) -> dict:
        return json.loads(subprocess.run(["gh", "api", f"repos/{repo}/{path}"], capture_output=True, text=True,
                                         check=True).stdout)

    def jobs_of(rid: int) -> list[dict]:
        return gh(f"actions/runs/{rid}/jobs?per_page=100")["jobs"]

    run_id, event = int(os.environ.get("GITHUB_RUN_ID", 0)), os.environ.get("EVENT", "")
    try:
        if auto:  # created= va indietro di un giorno oltre l'inizio: un run creato prima può essere partito dopo (concurrency)
            since = (window_start(now, at) - timedelta(days=1)).strftime("%Y-%m-%d")
            runs = gh(f"actions/workflows/{workflow}/runs?created=>={since}&per_page=50")["workflow_runs"]
        if decide:
            go, msg, warn = decide(event, now, runs, run_id, jobs_of)
        else:
            go, msg, warn = guard_decision(auto, event, now, runs, run_id, jobs_of)
    except (subprocess.CalledProcessError, ValueError, KeyError):
        if not decide:
            raise
        # shortcut: un doppio giro costa 40 minuti del Mac, un giorno saltato dati vecchi; se GitHub non risponde la riserva parte
        go, msg, warn = True, "Il guard non ha letto i run di GitHub: parto.", "Guard del Mac: run non letti, la riserva scarica comunque."
    print(msg)
    if warn:
        print(f"::warning title={title}::{warn}")
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"**Guard**: {msg}" + (f" ⚠️ {warn}" if warn else "") + chr(10))
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"go={str(go).lower()}" + chr(10))
    return go


def load_sizes(path: Path) -> dict[str, int]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return {k: int(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}  # cache assente: vale la sola proporzione in fonti


def describe_mac_dir(dest: Path) -> str:
    """«31 file di fonti + _liveness.json (N verdetti, generato alle HH:MM UTC)»: i file delle fonti e, a parte, i verdetti sulle
    pagine sparite (#70). Un _liveness.json assente o illeggibile si dice, non si nasconde nel conteggio."""
    files = len([f for f in dest.glob("*.json") if not f.name.startswith("_")])
    try:
        doc = json.loads((dest / "_liveness.json").read_text(encoding="utf-8"))
        n = len(doc["results"])
        at = datetime.fromisoformat(doc["checkedAt"]).astimezone(timezone.utc)
        return f"{files} file di fonti + _liveness.json ({n} verdetti, generato alle {at:%H:%M} UTC)"
    except FileNotFoundError:
        return f"{files} file di fonti, _liveness.json assente"
    except (OSError, ValueError, KeyError, TypeError):
        return f"{files} file di fonti, _liveness.json illeggibile"


def pick_mac_artifact(artifacts: list) -> tuple[dict | None, str]:
    """(artifact scelto, causa se nessuno). Vale il più recente (created_at) non scaduto, prodotto da un run su main del
    nostro repo: un fork con un branch chiamato main riporta head_branch=main ma head_repository_id diverso, e i suoi file non
    sono fidati. I run senza artifact non compaiono: è il motivo per cui si parte dagli artifact e non dai run."""
    if not isinstance(artifacts, list) or not all(isinstance(a, dict) for a in artifacts):
        return None, "risposta di GitHub non valida"
    if not artifacts:
        return None, "nessun artifact fonti-mac pubblicato"
    live = [a for a in artifacts if not a.get("expired")]
    if not live:
        last = max((str(a.get("created_at", ""))[:10] for a in artifacts), default="") or "?"
        return None, f"tutti gli artifact fonti-mac sono scaduti (l'ultimo del {last}, si conservano 3 giorni)"
    def ours_ok(a: dict) -> bool:
        w = a.get("workflow_run") or {}
        return w.get("head_branch") == "main" and w.get("repository_id") is not None and w.get("head_repository_id") == w.get("repository_id")

    ours = [a for a in live if ours_ok(a)]
    if not ours:
        return None, "gli artifact fonti-mac non scaduti vengono solo da branch diversi da main o da fork"
    return max(ours, key=lambda a: str(a.get("created_at", ""))), ""


def one_line(text: str, limit: int = 160) -> str:
    """Prima riga non vuota, senza `::` (che in un comando di workflow ne cambierebbe il senso) e di lunghezza limitata."""
    first = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    return first.replace("::", ": ")[:limit]


def md_code(text: str) -> str:
    """Testo di un sito esterno in codice inline: link, HTML e menzioni restano inerti, `|` e backtick non rompono la tabella."""
    clean = "".join(ch for ch in one_line(str(text)) if ch.isprintable()).replace("`", "'").replace("|", "/")
    return f"`{clean or '?'}`"


def mac_summary(doc: dict | None) -> str:
    """Riepilogo di scarica-fonti.yml dagli esiti di `scarica.py --report`; `None` se non ci sono."""
    head = ["## Fonti dal Mac mini", ""]
    if doc is None:
        return "\n".join([*head, "⚠️ Nessun dato: lo scaricamento non è partito o si è fermato prima della prima fonte."])
    names, results = doc["names"], doc["results"]
    failed = {n: r for n, r in results.items() if r["error"]}
    ok = {n: r["events"] for n, r in results.items() if not r["error"]}
    missing = [n for n in names if n not in results]
    minutes, seconds = divmod(int(doc["seconds"]), 60)
    lines = [*head, f"**Totali**: {len(names)} fonti in elenco, {len(ok)} riuscite, {len(failed)} fallite, "
                    f"{len(missing)} senza esito, {sum(ok.values())} eventi grezzi; durata "
                    f"{'' if doc['done'] else 'almeno '}{minutes} min {seconds} s."]
    if doc["deadline"]:
        lines += ["", "⚠️ Scadenza dei 45 minuti: le fonti rimaste non sono state scaricate per intero."]
    if not doc["done"]:
        lines += ["", "⚠️ Giro interrotto prima della fine (errore o tempo dello step)."]
        if missing:
            lines += ["", "Senza esito: " + ", ".join(md_code(n) for n in missing) + "."]
    if failed:
        lines += ["", "### Fallite", "", "| fonte | motivo |", "|---|---|"]
        lines += [f"| {md_code(n)} | {md_code(r.get('crash') or r['error'])} |" for n, r in sorted(failed.items())]
    if ok:
        lines += ["", "### Riuscite", "", "| fonte | eventi |", "|---|---|"]
        lines += [f"| {md_code(n)} | {e} |" for n, e in sorted(ok.items(), key=lambda kv: (-kv[1], kv[0]))]
    return "\n".join(lines)


def mac_artifact(dest: Path) -> bool:
    """Scarica in `dest` l'ultimo artifact `fonti-mac` non scaduto prodotto da un run su main (#54) e scrive `dir=` in
    GITHUB_OUTPUT. Senza segreti. Si sceglie dall'elenco degli artifact e non dall'ultimo run riuscito: la riserva di
    scarica-fonti.yml salta il job `scarica` ma il run risulta `success` senza artifact (14/12: l'import prendeva quello).
    Qualunque problema (nessun artifact, scaduto, rete) non ferma l'import: le fonti del Mac restano saltate, e il
    warning dice la causa. La freschezza dei dati si controlla file per file (adapters/filesource.py)."""
    repo = os.environ.get("GITHUB_REPOSITORY", "AndreaAzzarello/EventiVicini")

    def gh(*args: str) -> str:
        return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout

    def skip(why: str) -> bool:
        print(f"::warning::Dati del Mac non scaricati ({why}): le sue fonti restano saltate.")
        return False

    try:
        doc = json.loads(gh("api", f"repos/{repo}/actions/artifacts?name=fonti-mac&per_page=30"))
        art, why = pick_mac_artifact(doc.get("artifacts") or [])
    except subprocess.CalledProcessError as e:
        return skip(f"API GitHub: {one_line(e.stderr) or 'codice ' + str(e.returncode)}")
    except (OSError, ValueError, TypeError, AttributeError) as e:
        return skip(f"risposta di GitHub non valida: {type(e).__name__}")
    if art is None:
        return skip(why)
    run = art["workflow_run"]
    try:
        gh("run", "download", str(run["id"]), "-R", repo, "-n", "fonti-mac", "-D", str(dest))
    except subprocess.CalledProcessError as e:
        return skip(f"download dal run {run['id']} non riuscito: {one_line(e.stderr) or 'codice ' + str(e.returncode)}")
    except (OSError, KeyError, TypeError) as e:
        return skip(f"download non riuscito: {type(e).__name__}")
    print(f"Dati del Mac: run {run['id']} del {art.get('created_at', '?')}, {describe_mac_dir(dest)}")
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"dir={dest}" + chr(10))
    return True


RETRY_EXIT_CODES = {1}  # 1 = nessun evento raccolto o errore prima di scrivere; 2 (quota Firestore) non si ritenta mai
RETRY_WAIT_S = 300  # attesa prima del secondo tentativo (RETRY_WAIT dall'ambiente): un guasto del sito comunale ha il tempo di rientrare


def run_with_retry(cmd: list[str], env: dict[str, str], runner=subprocess.call, sleeper=time.sleep, out=print) -> int:
    """Esegue `cmd` e, se esce con un codice ritentabile, lo ripete UNA volta dopo l'attesa. Codice finale = quello dell'ultimo tentativo.

    Il codice 1 di run.py arriva sempre prima di ogni scrittura su Firestore (nessun evento raccolto, fonti non valide), quindi il
    ritento non può raddoppiare le scritture. Solo con DRY_RUN=true, FORZA_ERRORE=<regione> fa fallire il primo tentativo di quella
    regione (FORZA_SEMPRE=true anche il secondo): serve a provare il ritento senza import reale.
    Annotazioni nel formato di avviso-calo: `::error title=...::` compare solo se anche il ritento fallisce."""
    region = env.get("REGION", "?")
    forced = env.get("DRY_RUN") == "true" and env.get("FORZA_ERRORE", "") == region
    always = forced and env.get("FORZA_SEMPRE") == "true"
    try:
        wait = max(0, int(env.get("RETRY_WAIT", RETRY_WAIT_S)))
    except ValueError:
        wait = RETRY_WAIT_S
    code = 0
    for attempt in (1, 2):
        if forced and (attempt == 1 or always):
            out(f"::warning title=Errore forzato (prova)::{region}: tentativo {attempt} fatto fallire apposta")
            code = 1
        else:
            code = runner(cmd)
        if code == 0:
            if attempt == 2:
                out(f"::notice title=Import ritentato::{region}: riuscito al secondo tentativo")
            return 0
        if attempt == 2 or code not in RETRY_EXIT_CODES:
            break
        out(f"::warning title=Import ritentato::{region}: primo tentativo uscito con {code}, riprovo tra {wait} s")
        sleeper(wait)
    motivo = "fallito anche al ritento" if attempt == 2 else f"uscito con {code}, nessun ritento per questo codice"
    out(f"::error title=Import non riuscito::{region}: {motivo} (codice {code})")
    return code


def main(argv: list[str]) -> int:
    if argv[:1] == ["mac-artifact"] and len(argv) == 2:
        mac_artifact(Path(argv[1]))
        return 0  # mai un errore: l'import prosegue anche senza i dati del Mac
    if argv[:1] == ["mac-summary"] and len(argv) == 2:
        try:
            text = mac_summary(json.loads(Path(argv[1]).read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            text = mac_summary(None)
        if path := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        else:  # solo in locale: in CI il testo dei siti non passa da stdout (comandi di workflow)
            sys.stdout.reconfigure(encoding="utf-8")
            print(text)
        return 0
    if argv[:1] == ["guard"]:
        guard()
        return 0
    if argv[:1] == ["mac-guard"]:
        guard("scarica-fonti.yml", "Mac: riserva senza Worker", MAC_UTC, mac_guard_decision)
        return 0
    if argv[:1] == ["retry"] and len(argv) > 1:
        sys.stdout.reconfigure(line_buffering=True)
        return run_with_retry(argv[1:], dict(os.environ))
    if argv[:1] == ["matrix"]:
        m = matrix(read_rows(), os.environ.get("ONLY", ""), datetime.now(ZoneInfo("Europe/Rome")).weekday(),
                   os.environ.get("RECONCILE") == "true", load_sizes(Path(os.environ.get("SIZES", "sizes.json"))))
        out = "\n".join(f"{k}={json.dumps(v) if k in ('regions', 'include') else v}" for k, v in m.items())
        print(out)
        if path := os.environ.get("GITHUB_OUTPUT"):
            with open(path, "a", encoding="utf-8") as f:
                f.write(out + "\n")
        return 0 if m["regions"] else 1
    if argv[:1] == ["summary"] and len(argv) >= 2:
        stats = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(argv[1]).rglob("stats-*.json"))]
        cleanup = json.loads(Path(argv[2]).read_text(encoding="utf-8")) if len(argv) > 2 and Path(argv[2]).exists() else None
        text = summary(stats, cleanup)
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
        for w in skipped_report(stats)[1] + coverage_size_report(stats)[1]:
            print(w)  # annotazione GitHub: compare in cima alla pagina dell'esecuzione
        if path := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(path, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        return 0
    if argv[:1] == ["sizes"] and len(argv) == 3:
        stats = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(argv[1]).rglob("stats-*.json"))]
        out = Path(argv[2])
        out.write_text(json.dumps(update_sizes(stats, load_sizes(out)), sort_keys=True), encoding="utf-8")
        return 0
    if argv[:1] == ["check-drop"] and len(argv) == 3:
        stats = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(argv[1]).rglob("stats-*.json"))]
        out = Path(argv[2])
        today = datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d")
        explained: list[str] = []
        msgs, new = check_drop(stats, load_history(out), today, explained)
        out.write_text(json.dumps(new, sort_keys=True), encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
        report = chr(10).join(msgs)
        print(report if msgs else "Nessun calo oltre soglia.")
        for m in explained:
            print(f"::warning title=Calo spiegato da fonti saltate::{m}")  # giallo: il job avviso-calo non parte
        if path := os.environ.get("GITHUB_OUTPUT"):
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"drop={str(bool(msgs)).lower()}" + chr(10) + "report<<DROP_EOF" + chr(10) + report + chr(10) + "DROP_EOF" + chr(10))
        if (msgs or explained) and (path := os.environ.get("GITHUB_STEP_SUMMARY")):
            with open(path, "a", encoding="utf-8") as f:
                if msgs:
                    f.write("### ⚠️ Calo di eventi" + chr(10) + chr(10) + chr(10).join(f"- {m}" for m in msgs) + chr(10))
                if explained:
                    f.write("### Calo spiegato da fonti saltate" + chr(10) + chr(10) + chr(10).join(f"- {m}" for m in explained) + chr(10))
        return 0  # il fallimento lo decide il job avviso-calo: questo passo non blocca cache e sitemap
    if argv[:1] == ["simulate"]:
        if len(argv) > 1:
            data = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
        else:  # senza dati: fonti attive dei CSV, eventi = 4 per fonte (stima)
            data = {}
            for r in read_rows():
                if r["stato"] == "attivo":
                    v = data.setdefault(slugify(r["regione"]), {"events": 0, "sources": 0})
                    v["events"] += 4
                    v["sources"] += 1
        sys.stdout.reconfigure(encoding="utf-8")
        print(simulate_text(simulate(data)))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
