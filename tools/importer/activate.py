"""Attivazione automatica delle fonti, con la regola approvata. Una riga diventa "attivo" SOLO se:

  a) esiste un adapter per il suo CMS (plone, wordpress-dci, design_comuni_html);
  b) licenses.py ha classificato le note legali come licenza dei CONTENUTI, aperta e senza restrizioni:
     CC0 o CC-BY (mai NC, ND, SA, "esclusiva proprietà" o "tutti i diritti riservati");
  c) robots.txt permette i percorsi usati (robots_ok e controllo di licenses.py);
  d) il dry-run del comune produce almeno 1 evento futuro valido: titolo, date e coordinate dentro la provincia
     (se la fonte non dà le coordinate vale il centro del comune, geocodificato una volta e tenuto in cache);
  e) la pagina legale citata nelle note, riletta ora (solo per chi ha passato a–d), ha ancora la licenza aperta e
     nessuna clausola restrittiva o non commerciale. Se non si può verificare, o è la home, la riga non si attiva.
     Unica eccezione: la clausola non commerciale dei comuni in autorizzazioni.csv (autorizzazione scritta).

Tutte le altre restano "da_verificare" con il motivo in `note` ("attivazione: …"). Le righe "manuale", "escluso",
"sospeso" e quelle già "attivo" non si toccano; fanno eccezione solo i comandi per nome: --declassa (attivo →
da_verificare), --sospendi (→ sospeso) e --riprendi (sospeso → da_verificare).

Uso:  python activate.py --regione lombardia [--dry-run] [--workers 8]
      python activate.py --istat 001001 --istat 001002          # solo queste righe (codice ISTAT)
      python activate.py --tutte --only-reason "nessun evento futuro valido"   # ricontrollo settimanale
      python activate.py --tutte --dal-mac                    # ricontrollo dal Mac mini (IP di casa), un blocco a settimana
      python activate.py --declassa nome[,nome] [--dry-run]   # fonti attive senza eventi da 4 settimane (riepilogo dell'import)
      python activate.py --sospendi nome[,nome] --motivo "..." [--dry-run]   # licenza o richiesta del titolare
      python activate.py --riprendi nome[,nome] [--dry-run]   # annulla una sospensione
Per --declassa, --sospendi e --riprendi il nome è il comune (slug) o il codice ISTAT.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

import fetch as httpfetch
import logsafe
from adapters import CMS_ADAPTERS, load_sources
from fetch import CACHE_DIR, Blocked, Fetcher, RobotsUnknown
from geo import PROVINCES, in_viewbox, slugify
from geocode import Geocoder
from licenses import check_clause, note_url
from netcluster import NetGate, Network, interleave
from registry import USER_AGENT, base_url, read_authorizations, read_rows, write_rows
from scarica import LIST_FILE, MAC_MAX_MIN, MAC_SECONDS, add_names, read_nets, resolved_list

log = logging.getLogger("importer")
TODO = {"da_verificare", "candidato"}
HORIZON_DAYS = 45  # solo per l'attivazione dei comuni (prova di una fonte); l'import vero usa run.py --horizon-days (60)
HERE = Path(__file__).parent
NOTE_TAG = re.compile(r"^licenza\[([a-z]+)\]( conflitto)?")
REASON = re.compile(r"^attivazione: [^|]*(\| ?|$)")
OPEN_CONTENT = re.compile(r"CC0|CC-BY(-\d\.\d)?")  # fullmatch: niente -SA, -NC, -ND, IODL
HOME_PATH = re.compile(r"/?((it|it-it|de|fr)/?)?((home(page)?|index)(\.\w+)?/?)?", re.I)
UNVERIFIED = "note legali non verificabili"  # il ricontrollo (--only-reason) riprende sempre queste righe
MAC_MARK = " (dal Mac)"  # in coda al motivo di chi è stato respinto dal Mac: lo riprende solo il Mac (#206)
MAC_BLOCKS = 4  # il ricontrollo dal Mac valuta un blocco a settimana
# Il sito rifiuta le richieste o robots.txt lo vieta: si lascia stare. Il vecchio testo ambiguo «non raggiungibile o vietata
# da robots.txt» non rientra: si ricontrolla e il Fetcher, che rispetta robots.txt, scrive il motivo preciso.
REFUSED = re.compile(r"HTTP (401|403|451)\b|'4\d\d [^']*denied|robots\.txt vieta|\(vietata da robots", re.I)


def check(row: dict) -> str | None:
    """Condizioni a–c sulla riga del registro: il motivo del rifiuto, o None se si può passare al dry-run."""
    if row["cms"] not in CMS_ADAPTERS:
        return f"nessun adapter per il CMS {row['cms'] or 'non rilevato'}"
    if row["cms"] == "design_comuni_html" and not row["url_eventi"]:
        return "pagina eventi non trovata"
    m = NOTE_TAG.match(REASON.sub("", row["note"]))  # dopo un primo passaggio la nota comincia con "attivazione: …"
    if not m:
        return "licenza dei contenuti non verificata (serve licenses.py)"
    if m.group(2):
        return "clausola restrittiva sui contenuti (esclusiva proprietà / diritti riservati)"
    if not OPEN_CONTENT.fullmatch(row["licenza"]):
        return f"licenza dei contenuti non aperta o non chiara ({row['licenza'] or 'assente'})"
    if m.group(1) != "attivare":
        return "robots.txt o note legali da controllare a mano"
    if row["robots_ok"] != "si":
        return "robots.txt non permette i percorsi usati"
    return None


def judge(events: list[dict], viewbox: str | None, now_ms: int, center: tuple[float, float] | None) -> str | None:
    """Condizione d: il motivo del rifiuto, o None se c'è almeno un evento futuro valido."""
    future = [e for e in events if e.get("title") and e.get("startTime") and (e.get("endTime") or 0) >= now_ms
              and e["endTime"] >= e["startTime"]]
    if not future:
        return "dry-run: nessun evento futuro valido"
    for e in future:
        if e.get("lat") is not None and in_viewbox(e["lat"], e["lng"], viewbox):
            return None
        if e.get("lat") is None and center is not None:  # senza coordinate: vale il centro del comune
            return None
    return "dry-run: coordinate fuori provincia o non trovate"


def legal_reason(a: dict) -> str | None:
    """Condizione e, dall'esito di licenses.check_clause: il motivo del rifiuto, o None. La home non è una pagina legale."""
    page = a["pagina"].replace("|", "%7C")  # «|» chiude il motivo nella nota
    p = urlsplit(page)
    if a["url"] and not p.query and HOME_PATH.fullmatch(p.path):
        return f"{UNVERIFIED} (la pagina è la home: {page})"
    if a["esito"] == "presente" and a["id"] not in read_authorizations():
        return f"clausola non commerciale nelle note legali ({page})"
    if a["esito"] not in ("assente", "presente"):  # prima di «restrittiva»: una pagina di errore con «diritti riservati» si riprova
        return f"{UNVERIFIED} ({a['motivo']}: {page})"
    if a["restrittiva"]:
        return f"clausola restrittiva nelle note legali ({page})"
    if not OPEN_CONTENT.fullmatch(a["licenza"]):  # check_clause accetta anche SA e IODL: qui no
        return f"{UNVERIFIED} (ora dichiara {a['licenza']}: {page})"
    return None


def check_legal(rows: list[dict], gate: NetGate, workers: int) -> dict[str, dict]:
    """Rilegge le pagine legali (mai dallo stato di --clausole, che può essere vecchio): codice ISTAT → esito."""
    host = lambda r: urlsplit(note_url(r)).netloc  # noqa: E731
    gate.net.prefetch(host(r) for r in rows if note_url(r))
    rows = interleave(rows, lambda r: gate.net.subnet(host(r)))
    # client senza rimandi automatici: check_clause li segue a mano, con robots.txt e stesso host a ogni passo
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=20) as client, ThreadPoolExecutor(workers) as pool:
        fetcher = Fetcher(client, cache_dir=CACHE_DIR, gate=gate)
        return dict(zip((r["codice_istat"] for r in rows), pool.map(lambda r: check_clause(fetcher, r), rows)))


def fetch_events(row: dict, client: httpx.Client, now: datetime) -> tuple[list[dict], str | None]:
    """Solo rete (1 richiesta/s per host): può girare in parallelo."""
    source = load_sources([row | {"stato": "attivo"}])[slugify(row["comune"])]
    try:
        return [dict(e) for e in source.events(client, now, HORIZON_DAYS)], None
    except Blocked:
        return [], "dry-run: robots.txt vieta i percorsi usati"
    except (RobotsUnknown, httpx.HTTPError) as e:
        return [], f"dry-run: fonte non raggiungibile ({str(e) or type(e).__name__})"
    except Exception as e:  # un sito difettoso (URL non valido, HTML inatteso) non ferma le altre centinaia
        return [], f"dry-run: errore imprevisto ({type(e).__name__}: {str(e)[:80]})"


def select(rows: list[dict], regions: set[str] | None, only_reason: str = "") -> list[dict]:
    """Solo da_verificare e candidato delle regioni indicate (None = tutte): manuale, escluso, attivo e sospeso non si
    toccano mai.

    only_reason: solo le righe respinte l'ultima volta con questo motivo di dry-run (ricontrollo periodico), più quelle
    con le note legali non verificabili."""
    prefixes = (f"attivazione: dry-run: {only_reason}", f"attivazione: {UNVERIFIED}")
    return [r for r in rows if (regions is None or slugify(r["regione"]) in regions) and r["stato"] in TODO
            and (not only_reason or (r["stato"] == "da_verificare" and r["note"].startswith(prefixes)))]


def fuori_dalle_subnet(rows: list[dict], nets: list[str], network: Network) -> list[dict]:
    """Senza le righe il cui sito sta in una subnet `net:` del Mac: il runner non le raggiunge, e un ricontrollo da lì
    cambierebbe il motivo in «non raggiungibile» togliendole per sempre dai giri successivi (#145). Solo DNS."""
    host = lambda r: urlsplit(base_url(r["sito"])).netloc  # noqa: E731
    network.prefetch(host(r) for r in rows if r["sito"])
    return [r for r in rows if not r["sito"] or network.subnet(host(r)) not in nets]


def motivo(row: dict) -> str:
    """Il motivo dell'ultimo rifiuto scritto in testa alla nota, o ""."""
    m = REASON.match(row["note"])
    return m[0].removeprefix("attivazione: ").rstrip(" |") if m else ""


def select_mac(rows: list[dict], nets: list[str], network: Network, week: int) -> list[dict]:
    """Righe da_verificare del blocco `week` che dal Mac hanno senso: fonte non raggiungibile, sito in una subnet `net:` (il
    runner non le riprende) oppure già respinte dal Mac, qualunque sia poi diventato il motivo. Mai chi rifiuta le richieste."""
    todo = [r for r in rows if r["stato"] == "da_verificare" and check(r) is None and not REFUSED.search(motivo(r))
            and motivo(r).startswith(("dry-run:", UNVERIFIED))
            and int(r["codice_istat"]) % MAC_BLOCKS == week % MAC_BLOCKS]
    host = lambda r: urlsplit(base_url(r["sito"])).netloc  # noqa: E731
    sure = lambda r: motivo(r).startswith("dry-run: fonte non raggiungibile") or motivo(r).endswith(MAC_MARK)  # noqa: E731
    if nets:
        network.prefetch(host(r) for r in todo if not sure(r))
    return [r for r in todo if sure(r) or (nets and network.subnet(host(r)) in nets)]


def mac_fit(rows: list[dict], new: list[dict], nets: list[str], network: Network) -> tuple[dict[str, str], list[str]]:
    """Quali righe `new` (ora attivabili) non stanno nel giro del Mac: (codice ISTAT → perché no, nomi da aggiungere a mac-mini.txt
    per quelle che ci stanno). Le meno costose per prime, finché il giro stimato non supera MAC_MAX_MIN. Un nome uguale a una fonte già
    attiva la sovrascriverebbe in load_sources: non si attiva."""
    cms = {slugify(r["comune"]): r["cms"] for r in rows if r["stato"] == "attivo"}
    cost = lambda c: MAC_SECONDS.get(c, max(MAC_SECONDS.values()))  # noqa: E731
    total = sum(cost(cms[n]) for n in resolved_list(sources=load_sources(rows), network=network) if n in cms)
    out, names = {}, []
    for r in sorted(new, key=lambda r: (cost(r["cms"]), r["comune"])):
        name = slugify(r["comune"])
        if name in cms:
            out[r["codice_istat"]] = "non attivata: c'è già una fonte attiva con lo stesso nome"
        elif total + cost(r["cms"]) > MAC_MAX_MIN * 60:
            out[r["codice_istat"]] = f"in attesa: il giro del Mac supererebbe {MAC_MAX_MIN} minuti"
        else:
            total += cost(r["cms"])
            cms[name] = r["cms"]
            if not (nets and network.subnet(urlsplit(base_url(r["sito"])).netloc) in nets):
                names.append(name)
    return out, names


def summary_md(todo: list[dict], reasons: dict[str, str | None]) -> str:
    """Riepilogo per GITHUB_STEP_SUMMARY: per regione, comuni rivalutati, attivati (nomi) e ancora respinti."""
    lines = ["## Ricontrollo fonti", "", "| regione | rivalutati | attivati | ancora respinti |", "|---|---|---|---|"]
    names: dict[str, list[str]] = {}
    for region in sorted({r["regione"] for r in todo}):
        rows = [r for r in todo if r["regione"] == region]
        on = [r["comune"] for r in rows if reasons[r["codice_istat"]] is None]
        names[region] = on
        lines.append(f"| {region} | {len(rows)} | {len(on)} | {len(rows) - len(on)} |")
    total = sum(len(v) for v in names.values())
    lines += ["", f"**Totale**: {len(todo)} rivalutati, {total} attivati."]
    for region, on in names.items():
        if on:
            lines += ["", f"Attivati in {region}: {', '.join(sorted(on))}."]
    return "\n".join(lines)


def note_with_reason(row: dict, reason: str | None) -> str:
    note = REASON.sub("", row["note"])
    return note if reason is None else f"attivazione: {reason} | {note}".rstrip(" |")


def _riga(rows: list[dict], name: str, stati: tuple[str, ...]) -> tuple[dict | None, str]:
    """La riga del comune `name` (slug o codice ISTAT) in uno degli `stati`, oppure None con il motivo del rifiuto."""
    hits = [r for r in rows if r["stato"] in stati and name in (slugify(r["comune"]), r["codice_istat"])]
    if not hits:
        return None, f"{name}: sconosciuto o non {' o '.join(stati)}"
    if len(hits) > 1:
        where = ", ".join(sorted(f"{r['regione']} {r['codice_istat']}".strip() for r in hits))
        return None, f"{name}: ambiguo, usa il codice ISTAT ({where})"
    return hits[0], ""


def _righe(rows: list[dict], names: list[str], stati: tuple[str, ...]) -> list[dict]:
    """Come `_riga` per più nomi, tutto o niente."""
    found = [_riga(rows, n, stati) for n in names]
    if refused := [why for r, why in found if r is None]:
        raise ValueError("; ".join(refused))
    return [r for r, _ in found]


def sospendi(rows: list[dict], names: list[str], motivo: str, today: date) -> list[dict]:
    """Porta a sospeso, con un motivo scritto a mano (licenza, richiesta del titolare): nessuno script automatico tocca
    più la riga. La colonna `licenza` non cambia. Tutto o niente. `escluso` e `manuale` sono rifiutate: `riprendi` le
    riporterebbe a da_verificare."""
    if not motivo.strip() or "|" in motivo:
        raise ValueError("serve un motivo, senza «|»")
    found = _righe(rows, names, ("attivo", "da_verificare", "candidato", "sospeso"))
    for r in found:
        r["stato"] = "sospeso"
        r["note"] = note_with_reason(r, f"{motivo.strip()} (sospesa {today.isoformat()})")
    return found


def riprendi(rows: list[dict], names: list[str]) -> list[dict]:
    """Annulla una sospensione: sospeso → da_verificare senza il motivo, mai direttamente attivo. Tutto o niente."""
    found = _righe(rows, names, ("sospeso",))
    for r in found:
        r["stato"] = "da_verificare"
        r["note"] = note_with_reason(r, None)
    return found


def declassa(rows: list[dict], names: list[str], today: date) -> list[dict]:
    """Porta da attivo a da_verificare le righe dei nomi indicati (slug del comune), con la nota che `select(..., "nessun evento
    futuro valido")` riconosce: il ricontrollo settimanale le riattiva se tornano eventi. Tutto o niente: se un nome è sconosciuto,
    non attivo, ambiguo (più regioni) o la riga non passerebbe `check` (non tornerebbe attiva da sola), ValueError con tutti i
    rifiutati e nessuna riga modificata."""
    found: list[dict] = []
    refused: list[str] = []
    for name in names:
        hit, why = _riga(rows, name, ("attivo",))
        if hit is None:
            refused.append(why)
        elif (why := check(hit)) is not None:
            refused.append(f"{name}: non tornerebbe attiva al ricontrollo ({why})")
        else:
            found.append(hit)
    if refused:
        raise ValueError("; ".join(refused))
    for r in found:
        r["stato"] = "da_verificare"
        r["note"] = note_with_reason(r, f"dry-run: nessun evento futuro valido (declassata {today.isoformat()})")
    return found


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--regione", action="append", help="regione (ripetibile), per esempio lombardia")
    p.add_argument("--tutte", action="store_true", help="tutte le regioni")
    p.add_argument("--istat", action="append", help="solo queste righe, per codice ISTAT (ripetibile)")
    p.add_argument("--salta-subnet-mac", action="store_true",
                   help="salta i siti nelle subnet `net:` di sources/mac-mini.txt (per il ricontrollo dal runner GitHub)")
    p.add_argument("--dal-mac", action="store_true",
                   help="ricontrollo dal Mac mini: le non raggiungibili dal runner, un blocco a settimana, con il tetto sul giro")
    p.add_argument("--only-reason", default="",
                   help='solo le righe respinte con questo motivo di dry-run, per esempio "nessun evento futuro valido"')
    p.add_argument("--declassa", default="",
                   help="nome[,nome]: porta le righe attivo indicate a da_verificare (solo registro, nessuna richiesta di rete)")
    p.add_argument("--sospendi", default="", help="nome[,nome]: porta a sospeso (da attivo, da_verificare, candidato o sospeso); richiede --motivo")
    p.add_argument("--motivo", default="", help="motivo della sospensione, scritto nelle note")
    p.add_argument("--riprendi", default="", help="nome[,nome]: annulla una sospensione (sospeso -> da_verificare)")
    p.add_argument("--dry-run", action="store_true", help="stampa l'esito senza scrivere i CSV")
    p.add_argument("--workers", type=int, default=8, help="comuni in parallelo (1 richiesta/s per host)")
    args = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    logsafe.setup(logging.WARNING)

    if args.motivo and not args.sospendi:
        p.error("--motivo vale solo con --sospendi")
    if per_nome := [v for v in (args.declassa, args.sospendi, args.riprendi) if v]:
        if args.regione or args.tutte or args.only_reason or args.istat or len(per_nome) > 1:
            p.error("--declassa, --sospendi e --riprendi non si combinano tra loro né con --regione, --tutte e --only-reason")
        rows = read_rows()
        names = [n.strip() for n in per_nome[0].split(",") if n.strip()]
        prima = {id(r): r["stato"] for r in rows}
        try:
            done = (sospendi(rows, names, args.motivo, date.today()) if args.sospendi
                    else riprendi(rows, names) if args.riprendi
                    else declassa(rows, names, date.today()))
        except ValueError as e:
            p.error(f"nessuna riga modificata. {e}")
        for r in done:
            print(f"{r['comune']} ({r['regione']}): {prima[id(r)]} -> {r['stato']}")
        if not args.dry_run:
            write_rows(rows)
            print("Ora rigenera la tabella licenze: python build_source_licenses.py")
        return 0

    if not args.regione and not args.tutte and not args.istat:
        p.error("indica --regione <nome> (ripetibile), --tutte oppure --istat")
    if args.dal_mac and (args.only_reason or args.salta_subnet_mac or args.istat):
        p.error("--dal-mac sceglie da solo le righe: non si combina con --only-reason, --salta-subnet-mac e --istat")
    regions = None if args.tutte or not args.regione else {slugify(r) for r in args.regione}
    rows = read_rows()
    todo = select(rows, regions, args.only_reason)
    if args.istat:
        if missing := set(args.istat) - {r["codice_istat"] for r in todo}:
            p.error(f"codici ISTAT non valutabili (sconosciuti o non {' o '.join(sorted(TODO))} nella selezione): {', '.join(sorted(missing))}")
        todo = [r for r in todo if r["codice_istat"] in args.istat]
    nets = read_nets()
    gate = httpfetch.DEFAULT_GATE = NetGate()  # lo usano i Fetcher degli adapter: 1 richiesta/s anche per IP
    if args.dal_mac:
        todo = select_mac(todo, nets, gate.net, date.today().toordinal() // 7)
    if args.salta_subnet_mac:
        todo = [r for r in todo if not motivo(r).endswith(MAC_MARK)]
    if args.salta_subnet_mac and nets:
        prima = len(todo)
        todo = fuori_dalle_subnet(todo, nets, Network())
        print(f"{prima - len(todo)} comuni saltati: sito in una subnet del Mac ({', '.join(nets)})", flush=True)
    reasons: dict[str, str | None] = {}
    now = datetime.now(timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    candidates = []
    for r in todo:
        reasons[r["codice_istat"]] = check(r)
        if reasons[r["codice_istat"]] is None:
            candidates.append(r)
    print(f"{len(todo)} comuni da valutare, {len(candidates)} passano le condizioni a–c: dry-run in corso", flush=True)

    host = lambda r: urlsplit(base_url(r["sito"])).netloc  # noqa: E731
    gate.net.prefetch(host(r) for r in candidates)
    candidates = interleave(candidates, lambda r: gate.net.subnet(host(r)))  # i worker non aspettano tutti lo stesso IP
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True) as client:
        with ThreadPoolExecutor(args.workers) as pool:
            done = []

            def work(r: dict) -> tuple[list[dict], str | None]:
                out = fetch_events(r, client, now)
                done.append(r["comune"])
                if len(done) % 25 == 0:
                    print(f"  scaricati {len(done)}/{len(candidates)}", flush=True)
                return out

            fetched = list(pool.map(work, candidates))
        geocoder = Geocoder(client, HERE / "geocache.json")
        try:
            for r, (events, error) in zip(candidates, fetched):
                box = load_sources([r | {"stato": "attivo"}])[slugify(r["comune"])].viewbox
                reason = error
                if reason is None:
                    center = None
                    if any(e.get("lat") is None for e in events):  # 1 richiesta per comune, poi in cache
                        center = geocoder.lookup(f"{r['comune']}, {PROVINCES.get(r['provincia'], (r['provincia'],))[0]}", box)
                    reason = judge(events, box, now_ms, center)
                reasons[r["codice_istat"]] = reason
        finally:
            geocoder.save()

    legal = check_legal([r for r in candidates if reasons[r["codice_istat"]] is None], gate, args.workers)
    for r, (events, _) in zip(candidates, fetched):
        if a := legal.get(r["codice_istat"]):
            reasons[r["codice_istat"]] = legal_reason(a)
        reason = reasons[r["codice_istat"]]
        print(f"{r['comune']:<28} {len(events):>3} eventi  {'ATTIVO' if reason is None else reason}", flush=True)
        if a and a["frase"]:
            print(f"    «{a['frase']}»", flush=True)

    held: dict[str, str] = {}  # attivabili ma lasciate come sono
    names: list[str] = []
    if args.dal_mac:
        ok = [r for r in todo if reasons[r["codice_istat"]] is None]
        held, names = mac_fit(rows, ok, nets, gate.net)
        reasons |= held
    for r in todo:
        reason = reasons[r["codice_istat"]]
        if args.dal_mac and reason and reason.startswith(("dry-run:", UNVERIFIED)):
            reason += MAC_MARK
        if not args.dry_run and r["codice_istat"] not in held:
            r["stato"] = "attivo" if reason is None else "da_verificare"
            r["note"] = note_with_reason(r, reason)
    if not args.dry_run:
        write_rows(rows)
        if names:
            add_names(names, LIST_FILE)
    extra = ""
    if held:
        chi = ", ".join(sorted(f"{r['comune']} ({held[r['codice_istat']]})" for r in todo if r["codice_istat"] in held))
        extra = f"\n\nAttivabili ma non attivate: {len(held)}. {chi}."
        print(f"::warning title=Ricontrollo dal Mac::{len(held)} fonti attivabili non attivate: {chi}", flush=True)
    by_reason = Counter(re.sub(r"\(.*", "", v).strip() for v in reasons.values() if v)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(summary_md(todo, reasons) + extra + "\n")
    print(f"\nAttivi: {sum(1 for v in reasons.values() if v is None)} su {len(todo)}")
    for reason, n in by_reason.most_common():
        print(f"  {n:>4}  {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
