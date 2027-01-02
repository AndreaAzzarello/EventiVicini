"""Scarica dal Mac mini (IP di casa) gli eventi grezzi delle fonti che il runner GitHub non raggiunge (#54).

Legge l'elenco in sources/mac-mini.txt e, per ogni fonte, scrive <out>/<fonte>.json con gli eventi così come li
restituisce l'adapter (nessun geocoding, nessuna deduplica, nessun accesso a Firestore: il Mac non ha segreti).
Un file per fonte, con l'ora del download: chi lo rilegge decide per ogni fonte se è abbastanza fresco.

    python scarica.py --list sources/mac-mini.txt --out fonti-mac [--state ~/.cache/scarica-fonti] [--report riepilogo.json]

Con --state il Mac ricorda l'ultimo download riuscito di ogni fonte e ricontrolla (404/410/redirect = sparita) le pagine
degli eventi che oggi non sono più in lista: l'esito per URL va in <out>/_liveness.json e l'importer lo usa al posto della
richiesta dal runner GitHub, che quelle pagine non le raggiunge (#70). Gli spariti restano «pendenti» in <state>/_pending.json
(fino a 2 verdetti `gone`, alla fine dell'evento o dopo 14 giorni), così il secondo giro della pulizia trova il verdetto anche
il giorno dopo. Senza stato o senza esito vale «nel dubbio visibile»: GitHub non rifà mai il controllo per queste fonti.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

import detailmemo
import fetch as httpfetch
from adapters import is_regional
from fetch import CONNECT_FAILED
import logsafe
import run
from liveness import LiveChecker
from meter import BudgetExceeded
from netcluster import NetGate, Network

log = logging.getLogger("importer")
HERE = Path(__file__).parent
VERSION = 1
LIST_FILE = HERE / "sources" / "mac-mini.txt"
NET_PREFIX = "net:"
# Secondi per fonte: dal Mac le fonti sane impiegano 5-45 s (misure del 12/11); oltre 3 minuti la fonte è bloccata, si segna in errore e si passa alla prossima.
SOURCE_BUDGET = 180
# Secondi per tutto il download: oltre, nessuna nuova richiesta e le fonti restanti vanno in errore. Sta sotto il timeout dello
# step di scarica-fonti.yml, così il run finisce e l'artifact parte (#145).
DEADLINE = 45 * 60
DEADLINE_ERROR = "tempo del job esaurito"
# Tetto del giro in un giorno normale, in minuti: oltre, il ricontrollo dal Mac (activate.py --dal-mac, #206) non attiva altre
# fonti. Sta ben sotto DEADLINE perché nei giorni lenti il giro dura più del doppio.
MAC_MAX_MIN = 25
# Secondi per fonte secondo il CMS, misurati sui giri del 27 e 28/12/2026. Un CMS sconosciuto vale come il più lento.
MAC_SECONDS = {"design_comuni_html": 25, "wordpress-dci": 2, "plone": 27}
LIVENESS_FILE = "_liveness.json"
PENDING_FILE = "_pending.json"  # nello stato del Mac: eventi spariti da ricontrollare nei giorni dopo (non va nell'artifact)
PENDING_MAX_DAYS = 14
MAX_CONNECT_FAILS = 6  # connessioni fallite di fila nella stessa subnet prima di non tentare il resto
MAX_GONE_CHECKS = 150  # richieste di controllo per run: oltre, gli altri URL restano «nel dubbio visibili»


def _lines(path: Path) -> list[str]:
    return [line for raw in path.read_text(encoding="utf-8").splitlines() if (line := raw.split("#", 1)[0].strip())]


def read_list(path: Path = LIST_FILE) -> list[str]:
    """Nomi delle fonti, uno per riga; righe vuote, commenti (#) e righe `net:<subnet>` ignorati; ripetizioni tolte."""
    names: list[str] = []
    for name in _lines(path):
        if not name.startswith(NET_PREFIX) and name not in names:
            names.append(name)
    return names


def read_nets(path: Path = LIST_FILE) -> list[str]:
    """Subnet intere (`net:93.56.55.0/24`, una per riga): tutte le fonti comunali che stanno lì vanno scaricate dal Mac."""
    nets: list[str] = []
    for line in _lines(path):
        if line.startswith(NET_PREFIX) and (net := line[len(NET_PREFIX):].strip()) and net not in nets:
            nets.append(net)
    return nets


def add_names(names: list[str], path: Path = LIST_FILE) -> None:
    """Aggiunge all'elenco i nomi che mancano, ognuno al suo posto in ordine alfabetico; commenti e righe `net:` restano."""
    lines = path.read_text(encoding="utf-8").split("\n")
    for name in sorted(set(names) - set(read_list(path))):
        at = [i for i, line in enumerate(lines) if (s := line.split("#", 1)[0].strip()) and not s.startswith(NET_PREFIX)]
        lines.insert(next((i for i in at if lines[i].strip() > name), at[-1] + 1 if at else len(lines)), name)
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def expand(names: list[str], nets: list[str], sources: dict, network: Network | None = None,
           only: Callable[[object], bool] | None = None) -> list[str]:
    """`names` più le fonti comunali (non regionali) il cui host sta in una delle `nets`. Il DNS non è bloccato: si risolve l'host
    del sito come fa l'importer (`Network.subnet`). Un host che non si risolve non è in nessuna subnet e resta sulla rete.
    `only`: limita le fonti da risolvere (per esempio quelle della regione in corso)."""
    out = list(names)  # poi le subnet nell'ordine delle righe `net:`: allo scadere del tempo si perde per prima l'ultima aggiunta
    if not nets:
        return out
    network = network or Network()
    cand = [(n, a) for n, a in sources.items() if n not in out and not is_regional(a) and (only is None or only(a))]
    network.prefetch(urlsplit(a.base).netloc for _, a in cand)
    found = {n: network.subnet(urlsplit(a.base).netloc) for n, a in cand}
    out += sorted((n for n in found if found[n] in nets), key=lambda n: (nets.index(found[n]), n))
    return out


def resolved_list(path: Path = LIST_FILE, sources: dict | None = None, network: Network | None = None,
                  only: Callable[[object], bool] | None = None) -> list[str]:
    """Elenco finale del Mac: i nomi dell'elenco più le fonti delle subnet `net:`. Lo usano scarica.py e l'importer, così
    scaricare e rileggere partono dallo stesso elenco."""
    return expand(read_list(path), read_nets(path), run.SOURCES if sources is None else sources, network, only)


def download(names: list[str], out: Path, client: httpx.Client, now: datetime, horizon_days: int,
             budget: float | None = None, subnet_of: Callable[[str], str | None] | None = None,
             deadline: float | None = None, progress: Callable[[dict], None] | None = None) -> dict[str, dict]:
    """Scrive un file per fonte e restituisce {nome: {"events": n, "error": str|None}}. Un nome sconosciuto o regionale
    è un errore dell'elenco, non della rete: non si scarica e si segnala.
    subnet_of (host → subnet): se un'intera subnet non si connette (MAX_CONNECT_FAILS fallimenti di connessione di fila, nessun
    successo in mezzo) le sue fonti restanti non si tentano: scrivono un file in errore, come un sito muto. Così un blocco anche
    del Mac non consuma il tempo del job con centinaia di timeout.
    deadline (secondi per tutto il giro): la fonte in corso si ferma alla richiesta successiva, le restanti non si tentano.
    progress: chiamata con gli esiti raccolti fin lì prima di ogni fonte (restano scritti se il processo viene ucciso)."""
    out.mkdir(parents=True, exist_ok=True)
    run.METER.attach(client)
    result: dict[str, dict] = {}
    fails: dict[str, int] = {}  # subnet → fallimenti di connessione consecutivi
    started = time.monotonic()
    for name in names:
        if progress:
            progress(result)
        source = run.SOURCES.get(name)
        if source is None or is_regional(source):
            result[name] = {"events": 0, "error": "fonte sconosciuta o regionale: non va nell'elenco del Mac"}
            log.error("%s: %s", name, result[name]["error"])
            continue
        sub = subnet_of(urlsplit(source.base).netloc) if subnet_of else None
        left = None if deadline is None else deadline - (time.monotonic() - started)
        skip = None
        if left is not None and left <= 0:
            skip = f"{DEADLINE_ERROR}: non tentata"
        elif sub and not sub.startswith("host:") and fails.get(sub, 0) >= MAX_CONNECT_FAILS:
            skip = f"subnet {sub} non raggiungibile nemmeno dal Mac ({MAX_CONNECT_FAILS} connessioni fallite di fila): non tentata"
        if skip:
            _write(out, name, source, now, horizon_days, skip, [])
            result[name] = {"events": 0, "error": skip}
            continue
        cut = left is not None and (budget is None or left < budget)  # finisce prima il tempo del job di quello della fonte
        run.METER.start(left if cut else budget)
        events: list[dict] = []
        error = crash = None
        try:
            events = list(source.events(client, now, horizon_days))
            fails.pop(sub, None)
        except BudgetExceeded as e:
            error = f"{DEADLINE_ERROR}: saltata a metà" if cut else f"saltata: {e}"
        except httpx.HTTPError as e:
            error = logsafe.redact(str(e)) or type(e).__name__
            if sub and isinstance(e, CONNECT_FAILED):
                fails[sub] = fails.get(sub, 0) + 1
            elif sub:
                fails.pop(sub, None)  # il sito ha risposto (403, errore di lettura): la rete c'è
        except Exception as e:  # un bug o una pagina anomala in una fonte non ferma le altre
            log.exception("%s: errore imprevisto", name)
            crash = type(e).__name__
            error = logsafe.redact(f"{crash}: {e}")
        seconds, requests = run.METER.stop()
        log.info("%s: %.1f s, %d richieste, %s", name, seconds, requests,
                 f"errore ({error[:120]})" if error else f"ok, {len(events)} eventi grezzi")
        _write(out, name, source, now, horizon_days, error, events)
        result[name] = {"events": 0 if error else len(events), "error": error}
        if crash:  # il messaggio di un errore imprevisto può citare percorsi del Mac: nel riepilogo pubblico va solo il tipo
            result[name]["crash"] = crash
    return result


def _write(out: Path, name: str, source, now: datetime, horizon_days: int, error: str | None, events: list[dict]) -> None:
    doc = {"version": VERSION, "source": name, "host": urlsplit(source.base).netloc,
           "fetchedAt": now.isoformat(), "horizonDays": horizon_days, "ok": error is None,
           "error": error, "events": [] if error else events}
    tmp = out / f"{name}.json.tmp"
    tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(out / f"{name}.json")


def _write_report(path: Path, names: list[str], result: dict, started: float, done: bool = False) -> None:
    """Esiti del giro per `ci_report.py mac-summary`. Un errore di scrittura non ferma il download."""
    doc = {"names": names, "results": result, "seconds": time.monotonic() - started, "done": done,
           "deadline": any((r["error"] or "").startswith(DEADLINE_ERROR) for r in result.values())}
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(doc), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        log.warning("Esiti per il riepilogo non scritti: %s", type(e).__name__)


def _read_ok(path: Path) -> dict | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and doc.get("ok") else None


def _load_pending(state: Path) -> dict[str, dict]:
    """url → {source, endTime, since, gone}: eventi spariti da una lista e non ancora chiusi; {} se il file manca o è guasto."""
    try:
        doc = json.loads((state / PENDING_FILE).read_text(encoding="utf-8"))
        items = doc["items"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    if not isinstance(items, dict):
        return {}
    num = (int, float)
    return {u: {"source": e["source"], "endTime": int(e["endTime"]), "since": int(e["since"]), "gone": int(e["gone"])}
            for u, e in items.items() if isinstance(u, str) and isinstance(e, dict) and isinstance(e.get("source"), str)
            and all(isinstance(e.get(k), num) and not isinstance(e.get(k), bool) for k in ("endTime", "since", "gone"))}


def _save_pending(state: Path, items: dict[str, dict]) -> None:
    state.mkdir(parents=True, exist_ok=True)
    tmp = state / (PENDING_FILE + ".tmp")
    tmp.write_text(json.dumps({"version": VERSION, "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(state / PENDING_FILE)


def collect_candidates(state: Path, out: Path, names: list[str], now_ms: int,
                       pending: dict[str, dict] | None = None) -> tuple[list[tuple[str, str, int]], set[str]]:
    """([(url, fonte, fine evento)] dal più vicino, URL di oggi). Candidati: eventi non ancora finiti del download precedente che
    la stessa fonte, riuscita anche oggi, non elenca più, più i «pendenti» dei giorni scorsi (stato `_pending.json`) che non sono
    ricomparsi: così un evento sparito ieri si ricontrolla anche oggi e domani (2° verdetto), non solo il giorno dopo la sparizione.
    Una fonte fallita oggi o ieri non ha candidati (non si sa cosa sia sparito)."""
    found: dict[str, tuple[str, int]] = {}
    today_urls: set[str] = set()
    ok_today: set[str] = set()
    for name in names:
        today = _read_ok(out / f"{name}.json")
        if today is None:
            continue
        ok_today.add(name)
        now_urls = {e["sourceUrl"] for e in today["events"] if e.get("sourceUrl")}
        today_urls |= now_urls
        before = _read_ok(state / f"{name}.json")
        for e in (before or {}).get("events", []):
            url = e.get("sourceUrl")
            when = int(e.get("endTime") or e.get("startTime") or now_ms)
            if url and url not in now_urls and when >= now_ms and url not in found:
                found[url] = (name, when)
    for url, e in (pending or {}).items():
        if url not in found and url not in today_urls and e["source"] in ok_today and e["endTime"] >= now_ms:
            found[url] = (e["source"], e["endTime"])
    return [(u, n, w) for u, (n, w) in sorted(found.items(), key=lambda kv: (kv[1][1], kv[0]))], today_urls


def gone_candidates(state: Path, out: Path, names: list[str], now_ms: int,
                    pending: dict[str, dict] | None = None) -> tuple[list[str], set[str]]:
    """(URL da ricontrollare, URL di oggi): vedi collect_candidates."""
    cands, today_urls = collect_candidates(state, out, names, now_ms, pending)
    return [u for u, _, _ in cands], today_urls


def next_pending(old: dict[str, dict], checked: list[tuple[str, str, int]], verdicts: dict[str, str], names: list[str],
                 today_urls: set[str], now_ms: int) -> dict[str, dict]:
    """Nuovo elenco dei pendenti. Esce chi è ricomparso, finito, risultato `gone` per la 2ª volta o pendente da oltre
    PENDING_MAX_DAYS giorni; un dubbio (nessun esito) non azzera né conta. I pendenti di una fonte oggi fallita restano."""
    items: dict[str, dict] = {}
    for url, e in old.items():
        if url not in today_urls and e["endTime"] >= now_ms and e["source"] in names:
            items[url] = dict(e)
    for url, name, when in checked:
        e = items.get(url) or {"source": name, "endTime": when, "since": now_ms, "gone": 0}
        if verdicts.get(url) == "gone":
            e["gone"] += 1
        items[url] = e
    return {u: e for u, e in items.items() if e["gone"] < 2 and now_ms - e["since"] <= PENDING_MAX_DAYS * 86_400_000}


def check_gone(out: Path, state: Path, names: list[str], client: httpx.Client, now: datetime,
               max_checks: int = MAX_GONE_CHECKS) -> dict[str, str]:
    """Ricontrolla i candidati e scrive <out>/_liveness.json con gli esiti certi (online | gone); gli altri non si scrivono."""
    now_ms = int(now.timestamp() * 1000)
    first_run = not state.exists() or not any(state.glob("*.json"))
    old_pending = _load_pending(state)
    candidates, today_urls = collect_candidates(state, out, names, now_ms, old_pending)
    if first_run:
        log.info("Controllo pagine spariti: nessuno stato precedente, primo giro: niente da ricontrollare oggi")
    checker = LiveChecker(client, today_urls, None, max_checks)
    results: dict[str, str] = {}
    verdicts: dict[str, str] = {}
    per_source: dict[str, dict[str, int]] = {}
    for url, name, _ in candidates:
        v = checker.verdict(url)
        verdicts[url] = v
        if v in ("online", "gone"):
            results[url] = v
        c = per_source.setdefault(name, {"online": 0, "gone": 0, "dubbi": 0})
        c[v if v in ("online", "gone") else "dubbi"] += 1
    doc = {"version": VERSION, "checkedAt": now.isoformat(), "results": results}
    (out / LIVENESS_FILE).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    _save_pending(state, next_pending(old_pending, candidates, verdicts, names, today_urls, now_ms))
    for name, c in sorted(per_source.items()):
        log.info("%s: %d pagine controllate (online %d, gone %d, dubbi %d)", name, sum(c.values()), c["online"], c["gone"], c["dubbi"])
    log.info("Controllo pagine spariti: %d candidati (%d già pendenti), %d esiti (%s); %d dubbi", len(candidates),
             sum(1 for u, _, _ in candidates if u in old_pending), len(results),
             ", ".join(f"{k} {v}" for k, v in checker.stats.items() if v), checker.stats["unknown"])
    if checker.unknown_by_host:
        log.info("Pagine «unknown» per host (motivo, numero): %s", checker.unknown_summary())
    return results


def save_state(out: Path, state: Path, names: list[str]) -> None:
    """Tiene l'ultimo download riuscito di ogni fonte: una fonte fallita oggi non cancella il riferimento di ieri."""
    state.mkdir(parents=True, exist_ok=True)
    for name in names:
        if _read_ok(out / f"{name}.json") is not None:
            shutil.copyfile(out / f"{name}.json", state / f"{name}.json")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", type=Path, default=LIST_FILE)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--horizon-days", type=int, default=60)
    p.add_argument("--source-budget", type=float, default=SOURCE_BUDGET)
    p.add_argument("--state", type=Path, help="cartella dove il Mac ricorda l'ultimo download riuscito (controllo delle pagine sparite, #70)")
    p.add_argument("--report", type=Path, help="file con gli esiti del giro, per il riepilogo del workflow")
    args = p.parse_args(argv)
    started = time.monotonic()
    sys.stdout.reconfigure(encoding="utf-8")
    httpfetch.DEFAULT_GATE = NetGate(ip_interval=run.IP_INTERVAL, subnet_concurrency=run.SUBNET_CONCURRENCY)
    logsafe.setup()
    network = httpfetch.DEFAULT_GATE.net
    names = resolved_list(args.list, network=network)
    if not names:
        log.error("Elenco vuoto: %s", args.list)
        return 1
    log.info("Elenco del Mac: %d fonti (%d da subnet intere: %s)", len(names), len(names) - len(read_list(args.list)),
             ", ".join(read_nets(args.list)) or "nessuna")
    now = datetime.now(timezone.utc)

    def report(result: dict, done: bool = False) -> None:
        if args.report:
            _write_report(args.report, names, result, started, done)

    if args.state:  # memoria dei dettagli finiti (#81): senza, ogni giro rilegge gli eventi passati
        detailmemo.keep_in(httpfetch.CACHE_DIR, args.state / "memo" / detailmemo.NAME)  # sottocartella: vedi first_run in check_gone
    timeout = httpx.Timeout(30, connect=run.CONNECT_TIMEOUT)
    with httpx.Client(headers={"User-Agent": run.USER_AGENT}, timeout=timeout, follow_redirects=True) as client:
        result = download(names, args.out, client, now, args.horizon_days, args.source_budget or None, network.subnet, DEADLINE, report)
        report(result)
        if args.state:
            detailmemo.save_all(now.astimezone(run.ROME).date())  # prima del controllo: se lo step scade lì, la memoria resta
            try:
                check_gone(args.out, args.state, names, client, now)
                save_state(args.out, args.state, names)
            except Exception:  # il controllo è un di più: non deve far fallire un download riuscito
                log.exception("Controllo delle pagine sparite saltato")
    report(result, done=True)
    ok = [n for n, r in result.items() if not r["error"]]
    log.info("Scaricate %d fonti su %d, %d eventi grezzi", len(ok), len(result), sum(r["events"] for r in result.values()))
    # Riuscire per metà non è un errore del job (le altre fonti restano valide); nessuna fonte riuscita sì.
    if not ok:  # senza nessun file l'upload non pubblica: resta valido l'artifact di ieri, che uno tutto in errore coprirebbe
        for f in args.out.glob("*.json"):
            f.unlink()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
