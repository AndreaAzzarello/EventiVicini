"""Verifica la licenza dei CONTENUTI dei siti candidati (+ Modena, Formigine, Sassuolo, Mirandola).

Uso:  python licenses.py                    # tutti i 27, scrive reports/licenze_er.md e aggiorna sources/*.csv
      python licenses.py --comune Imola     # solo alcuni (ripetibile; il report e il CSV coprono solo quelli)
      python licenses.py --no-csv           # non tocca i CSV
      python licenses.py --clausole         # solo elenco delle fonti attive con clausola non commerciale (#163):
                                            # rilegge la pagina citata nelle note, non scrive i CSV, riprende da dove si era fermato
Per ogni sito cerca nella home (anche nel piè di pagina) e nei percorsi tipici le pagine "Note legali",
"Termini d'uso", "Licenza", "Privacy", ne estrae la frase testuale sulla licenza e dice se riguarda i
contenuti o solo il tema/software. Rispetta robots.txt (protego), 1 richiesta/s per host, UA del registro.
Non cambia MAI la colonna `stato`; nelle righe `attivo`, `manuale` e `sospeso` non scrive nemmeno `licenza` e `note`.
Il sito di una riga `sospeso` si legge solo se il comune è nominato con --comune.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from html import unescape
from urllib.parse import unquote, urljoin
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from detect_cms import is_open, is_restrictive, license_of, links_of
from fetch import CACHE_DIR, RETRY_STATUS, Blocked, Fetcher, RobotsUnknown
from geo import slugify
from netcluster import NetGate, interleave
from registry import PROTECTED, USER_AGENT, base_url, host_key, read_authorizations, read_rows, write_rows

EXTRA = {"modena", "formigine", "sassuolo", "mirandola"}
REPORT = Path(__file__).parent / "reports" / "licenze_er.md"
CLAUSES_REPORT = REPORT.with_name("clausole_non_commerciali.md")
CLAUSES_STATE = CACHE_DIR / "clausole_nc.jsonl"  # un esito per riga, per riprendere; cancellalo per rifare tutto
NOTE_URL = re.compile(r"licenza(?:\[[^\]]*\])?(?: conflitto)?: (https?://\S+)")
MONEY = re.compile(r"lucr|commerc", re.I)
LINK_TEXT = re.compile(r"note legali|termini d.uso|condizioni d.uso|licenz|privacy|condizioni di utilizzo|copyright|"
                       r"impressum|rechtliche hinweise|nutzungsbedingungen|nutzungshinweise|lizenz|datenschutz|"
                       r"mentions l[ée]gales|conditions d.utilisation|licence|confidentialit[ée]", re.I)
LINK_PATH = re.compile(r"note[-_]legali|termini|condizioni|licenz|privacy|copyright|impressum|rechtliche|nutzung|lizenz|"
                       r"datenschutz|mentions|licence|conditions", re.I)
TYPICAL = ["/note-legali", "/it/note-legali", "/it-it/note-legali", "/note-legali-e-privacy", "/privacy",
           "/it/privacy", "/termini-di-utilizzo", "/licenza", "/amministrazione-trasparente",
           "/de/impressum", "/impressum", "/de/rechtliche-hinweise", "/rechtliche-hinweise",  # Alto Adige
           "/fr/mentions-legales", "/mentions-legales", "/fr/conditions-d-utilisation"]  # Valle d'Aosta
MAX_PAGES = 8
LICENSE_HIT = re.compile(r"creative\s*commons|creativecommons\.org|\bcc[\s-]*by\b|\bcc0\b|\biodl\b|licenz|riutilizzo|riutilizzabil|riuso|"
                         r"diritti riservati|copyright|riproduzione|diritto d.autore|"
                         r"lizenz|weiterverwendung|wiederverwendung|rechte vorbehalten|urheberrecht|"
                         r"licence|r[ée]utilisation|droits r[ée]serv[ée]s|droit d.auteur", re.I)
SOFTWARE = re.compile(r"\btema\b|theme|software|codice|\bcode\b|design system|open source|github|sviluppat|quellcode|logiciel|"
                      r"riusabil|riuso del|template|\bplugin\b|agid", re.I)
CONTENT = re.compile(r"contenut|testi|\bdati\b|immagin|informazioni|documenti|pubblicat|materiali|sito|"
                     r"inhalt|texte|\bdaten\b|bilder|informationen|dokumente|ver[öo]ffentlicht|website|"
                     r"contenus|textes|donn[ée]es|images|documents|publi[ée]s|site web", re.I)
BLOCK = re.compile(r"</?(p|div|li|ul|ol|br|h[1-6]|tr|td|footer|section|article|nav|header|table)\b[^>]*>", re.I)


def sentences(html: str) -> list[str]:
    """Frasi del testo visibile; i link a creativecommons.org restano come URL nel testo."""
    h = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", html)
    h = re.sub(r'(?is)<a\b[^>]*href=["\']([^"\']*creativecommons[^"\']*)["\'][^>]*>', r" \1 ", h)
    h = BLOCK.sub("\n", h)
    h = re.sub(r"<[^>]+>", " ", h)
    h = re.sub(r"https?://\S*safelinks\S*?url=(https?%3A%2F%2F[^&\s]+)\S*", lambda m: unquote(m.group(1)), unescape(h))
    h = re.sub(r"https?://(?![^\s]*creativecommons)\S+", " ", h)  # URL non-CC (safelinks ecc.) sono rumore
    out = []
    for line in h.split("\n"):
        line = " ".join(line.split())
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ])", line) if s.strip()]
    return out


#: sempre una restrizione sui contenuti
ALWAYS_RESTRICTIVE = re.compile(r"esclusiva proprietà|ausschlie(?:ß|ss)liches eigentum|propri[ée]t[ée] exclusive", re.I)
#: restrizione, a meno che non riguardi solo loghi, stemmi, marchi o elementi grafici
RIGHTS_RESERVED = re.compile(r"tutti i diritti riservati|alle rechte vorbehalten|tous droits r[ée]serv[ée]s", re.I)
BRAND_WORDS = re.compile(r"\blogo\b|\blogos\b|\bloghi\b|stemm[ai]\b|\bmarchi[o]?\b|segni distintivi|elementi grafici|\bgrafic[ah]e?\b|"
                         r"\bbanner\b|\btestate\b|wappen|\bmarken?\b|grafik|armoiries|\bmarques?\b|[ée]l[ée]ments graphiques", re.I)


#: clausola non commerciale: vale solo se la stessa frase parla di riuso dei materiali (REUSE). Solo italiano
_FINE, _LUCRO = r"(?:fin[ei]|scop[oi]|finalità)", r"(?:di\s+lucro|commercial[ei])"
_USO = r"(?:uso|utilizzo|riutilizzo)(?:\s+commerciale|(?:\s+dei\s+contenuti)?\s+a\s+fini\s+commerciali)|commercializzazione"
_NO = r"(?:vietat\w|non\s+(?:è\s+|sono\s+)?(?:consentit|ammess|permess|autorizzat)\w)"
NON_COMMERCIAL = re.compile(rf"(?:senza|non per|non a)\s+(?:alcun[oa]?\s+)?{_FINE}\s+{_LUCRO}|{_FINE}\s+non\s+(?:commercial[ei]|lucrativ[io])|"
                            rf"(?:uso|utilizzo|riutilizzo)\s+(?:(?:strettamente\s+)?personale\s+e\s+)?non\s+commerciale|"
                            rf"{_NO}\s+(?:l['’]\s*|la\s+|il\s+|ogni\s+|qualsiasi\s+|qualunque\s+)?(?:{_USO})|(?:{_USO})[^.,;]{{0,40}}?\b{_NO}|"
                            rf"\bnon\s+(?:per|ad)\s+uso\s+commerciale|\b(?:nulla|vietat\w)\b[^.;]{{0,160}}?\bad?\s+uso\s+commerciale|"
                            rf"(?:ad\s+esclusione\s+d\w+|esclus[oi])\s+(?:i\s+)?{_FINE}\s+{_LUCRO}|"
                            rf"\b(?:non|nulla|nessun\w*|vietat\w)\b[^.]{{0,160}}?\b(?:per|a|con)\s+{_FINE}\s+{_LUCRO}", re.I)
REUSE = re.compile(r"\buso\b|utilizz|scaric|riprodott|riprodur|riproduzion|copiat|modificat|rivendut|riuso|riutilizz|distribuit|materiale|contenut|commercializz", re.I)
#: formule che negano il divieto: si tolgono prima del confronto
NOT_A_BAN = re.compile(r"\bnon\s+(?:è|sono)\s+vietat\w|\b(?:dove\s+)?non\s+(?:diversamente|altrimenti)\s+(?:specificat|indicat)\w", re.I)
#: «le associazioni senza fini di lucro possono…»: il non lucro dice chi è il soggetto, non come si usa
SUBJECT = re.compile(rf"\b(?:associazion[ei]|ent[ei]|organizzazion[ei]|organism[oi]|societ[àa]|soggett[oi]|fondazion[ei]|cooperativ[ae]|comitat[oi]|istituzion[ei]|onlus)\b"
                     rf"(?:\s+(?!(?:può|possono|potr\w+|usa\w*|utilizz\w+|senza|non|che)\b)[\w'’]+){{0,3}}?,?\s+"
                     rf"(?:senza|non\s+a(?:venti)?|non\s+per|(?:che\s+)?non\s+(?:hanno|ha|perseguono|persegue|operano|opera|perseguenti|aventi))\s+"
                     rf"(?:(?:alcun[oa]?|per|a)\s+)?{_FINE}\s+{_LUCRO}", re.I)
#: «solo da enti senza fini di lucro» invece limita il riuso: il soggetto resta nel confronto
ONLY = re.compile(r"\b(?:solo|soltanto|soli|sole|esclusiv\w+|unicamente|riservat\w+)\b", re.I)


def non_commercial(sentence: str) -> bool:
    s = NOT_A_BAN.sub(" ", sentence)
    s = s if ONLY.search(s) else SUBJECT.sub(" ", s)
    return bool(NON_COMMERCIAL.search(s) and REUSE.search(s))


def restrictive_clause(html: str, nc: bool = True) -> bool:
    """True se la pagina limita il riuso dei contenuti. "Tutti i diritti riservati" è accettato solo se la stessa frase o
    la precedente lo riferisce esplicitamente a loghi, stemmi, marchi o elementi grafici ("I loghi … sono di proprietà
    del Comune. Tutti i diritti riservati."); la licenza aperta sui contenuti è verificata a parte (classify, recommend).
    È una restrizione anche il riuso limitato ai fini non di lucro (non_commercial); nc=False la ignora (autorizzazione scritta del Comune)."""
    if ALWAYS_RESTRICTIVE.search(html):
        return True
    ss = sentences(html)
    if nc and any(non_commercial(s) for s in ss):
        return True
    return any(RIGHTS_RESERVED.search(s) and not BRAND_WORDS.search(" ".join(ss[max(0, i - 1):i + 1])) for i, s in enumerate(ss))


def best_sentence(html: str) -> str:
    """La frase più pertinente sulla licenza: prima CC/Creative Commons, poi 'licenza', poi il resto."""
    ss = sentences(html)
    # un titolo ("Riutilizzo dei dati pubblicati") da solo non dice nulla: gli si accoda la frase dopo
    ss = [s + " " + ss[i + 1] if len(s) < 60 and not s.endswith(".") and i + 1 < len(ss) else s for i, s in enumerate(ss)]
    hits = [s for s in ss if LICENSE_HIT.search(s) and 25 <= len(s)]
    def rank(s: str) -> int:
        return 0 if re.search(r"creative\s*commons|creativecommons|\bcc[\s-]*by", s, re.I) else 1 if re.search(r"licenz|lizenz|licence", s, re.I) else 2
    hits = [s for s in hits if rank(s) < 2 or re.search(r"riutilizzo|riutilizzabil|riuso|tutti i contenuti|riproduzione|weiterverwendung|inhalt|r[ée]utilisation|contenus", s, re.I)]  # copyright/privacy generici no
    if not hits:
        return ""
    s = min(hits, key=lambda s: (rank(s), license_of(s) == "non trovata", not re.search(r"riuso|riutilizz|contenut|inhalt|weiterverwendung|r[ée]utilisation|contenus", s, re.I), len(s)))
    if len(s) > 300 and (m := LICENSE_HIT.search(s)):  # tronca attorno alla licenza, non in testa
        a = max(0, min(m.start() - 150, len(s) - 300))
        s = s[a:a + 300]
    return s[:300]


def classify(sentence: str) -> str:
    if not sentence:
        return "non-trovata"
    sw, ct = bool(SOFTWARE.search(sentence)), bool(CONTENT.search(sentence))
    if sw and not re.search(r"contenut|\bdati\b|testi|inhalt|\bdaten\b|texte|contenus|donn[ée]es|textes", sentence, re.I):
        return "solo-software"
    return "contenuti" if ct and not sw else "non-chiara"


def robots_state(f: Fetcher, url: str) -> str:
    p = urlsplit(url)
    ok = f.allowed(url)
    return "sconosciuto" if ok is None else "si" if ok else "no"


def get(f: Fetcher, url: str) -> httpx.Response | None:
    try:
        r = f.get(url)
        return r if r.status_code < 400 else None
    except (Blocked, RobotsUnknown, httpx.HTTPError):
        return None


def analyze(f: Fetcher, r: dict) -> dict:
    base = base_url(r["sito"])
    res = {"comune": r["comune"], "cms": r["cms"], "url_eventi": r["url_eventi"], "pagina": "", "frase": "",
           "classe": "non-trovata", "conflitto": False, "robots_eventi": "n/d", "robots_api": "", "api": "", "errore": ""}
    api = base + ("/++api++/@search" if r["cms"] == "plone" else "/wp-json/wp/v2/")
    if r["cms"] == "design_comuni_html":  # l'adapter legge le pagine HTML della sezione eventi
        api = r["url_eventi"] or base + "/"
    res["api"] = api
    res["robots_api"] = robots_state(f, api)
    if r["url_eventi"]:
        res["robots_eventi"] = robots_state(f, r["url_eventi"])
    home = get(f, base + "/")
    if home is None:
        res["errore"] = "home non raggiungibile o vietata da robots"
        return res
    base = base_url(str(home.url))
    host = urlsplit(base).netloc
    cands: list[str] = []
    for url, text in links_of(home.text, base):
        if urlsplit(url).netloc == host and (LINK_TEXT.search(text) or LINK_PATH.search(urlsplit(url).path)):
            if url not in cands:
                cands.append(url)
    cands += [base + t for t in TYPICAL if base + t not in cands]
    # prima il piè di pagina della home (link CC diretti), poi le pagine legali
    pages = [(base + "/", home.text)]
    for url in cands[:MAX_PAGES + len(TYPICAL)]:
        if len(pages) > MAX_PAGES:
            break
        if (resp := get(f, url)) is not None and resp.text.strip():
            pages.append((str(resp.url), resp.text))
    found = []
    # clausola restrittiva sulla stessa pagina della licenza aperta: l'automatismo non può decidere
    nc = r["codice_istat"] not in read_authorizations()
    res["conflitto"] = any(restrictive_clause(html, nc) for _, html in pages[1:])
    for url, html in pages:
        if s := best_sentence(html):
            found.append((0 if re.search(r"creative\s*commons|creativecommons|\bcc[\s-]*by", s, re.I) else 1, url != base + "/", url, s))
    if found:
        # tra le frasi sulla licenza, preferisci quella che dice "contenuti" (le note legali valgono più del footer)
        _, _, res["pagina"], res["frase"] = min(found, key=lambda x: (classify(x[3]) != "contenuti", x[0], x[1]))
        res["classe"] = classify(res["frase"])
    else:
        res["errore"] = f"{len(pages)} pagine controllate, nessuna frase sulla licenza"
    return res


def recommend(a: dict) -> tuple[str, str]:
    """(licenza per il CSV, raccomandazione)."""
    lic = license_of(a["frase"]) if a["frase"] else "non trovata"
    if a["robots_api"] == "no" or a["robots_eventi"] == "no" or is_restrictive(lic):
        return (lic if a["classe"] == "contenuti" else a["classe"]), "escludere"
    csv_lic = lic if a["classe"] == "contenuti" and lic != "non trovata" else         {"contenuti": "non-chiara", "non-trovata": "non trovata"}.get(a["classe"], a["classe"])
    ok = not a["conflitto"] and a["classe"] == "contenuti" and is_open(lic) and a["robots_api"] == "si" and a["robots_eventi"] in ("si", "n/d")
    return csv_lic, "attivare" if ok else "da verificare a mano"


def render(results: list[dict]) -> str:
    cnt = Counter(a["raccomandazione"] for a in results)
    cls = Counter(a["classe"] for a in results)
    out = ["# Licenze dei contenuti: comuni Emilia-Romagna", "",
           "## Metodo", "",
           "- Per ogni comune (candidati WordPress/Plone più Modena, Formigine, Sassuolo, Mirandola) lo script `licenses.py` "
           "scarica la home e cerca i link a note legali, termini d'uso, condizioni d'uso, licenza, privacy (anche nel piè di pagina) "
           "e prova percorsi tipici (`/note-legali`, `/it/note-legali`, `/privacy`, `/amministrazione-trasparente`...).",
           "- Dalle pagine estrae la frase testuale che nomina CC-BY / Creative Commons / licenza (max 300 caratteri, riportata senza modifiche).",
           "- Classe: `contenuti` (la licenza riguarda testi, dati, immagini del sito), `solo-software` (riguarda tema, codice, design system), "
           "`non-chiara`, `non-trovata`. La classificazione è euristica sulle parole della frase: le `contenuti` vanno comunque lette.",
           "- Robots (protego, UA `" + USER_AGENT + "`): pagina eventi e percorso API usato dall'adapter "
           "(Plone `/++api++/@search`, WordPress `/wp-json/wp/v2/`).",
           "- Regola: **attivare** solo se la frase attesta licenza aperta sui CONTENUTI e robots permette l'API; **escludere** se robots vieta "
           "o la licenza è restrittiva; altrimenti **da verificare a mano**. Nessuno `stato` è stato modificato.", "",
           "## Riepilogo", "",
           f"- Comuni analizzati: {len(results)}",
           "- Raccomandazione: " + ", ".join(f"{k} {v}" for k, v in cnt.most_common()),
           "- Classe licenza: " + ", ".join(f"{k} {v}" for k, v in cls.most_common()), "",
           "## Tabella", "",
           "| comune | CMS | licenza | frase (pagina) | robots | raccomandazione |", "|---|---|---|---|---|---|"]
    for a in results:
        frase = f"«{a['frase']}» ({a['pagina']})" if a["frase"] else (a["errore"] or "nessuna frase trovata")
        frase += " **Attenzione: nelle note legali c'è anche una clausola restrittiva (esclusiva proprietà / diritti riservati).**" * a["conflitto"]
        robots = f"eventi: {a['robots_eventi']}; API: {a['robots_api']}"
        out.append("| " + " | ".join(x.replace("|", "\\|") for x in
                   (a["comune"], a["cms"], a["licenza"], frase, robots, a["raccomandazione"])) + " |")
    return "\n".join(out) + "\n"


def note_url(r: dict) -> str:
    m = NOTE_URL.search(r["note"])
    return m.group(1) if m else ""


def source_key(r: dict) -> str:
    return r["codice_istat"] or f"{r['regione']}/{r['comune']}"


def cut(s: str, start: int, end: int) -> str:
    """300 caratteri di `s` che contengono il pezzo trovato (se ci sta), fino al suo finale compreso."""
    a = max(0, min(start - 150, len(s) - 300), min(end + 50, len(s)) - 300)
    return s[a:a + 300]


def check_clause(f: Fetcher, r: dict) -> dict:
    """Esito di una fonte: presente / assente / non verificabile. `riprova`: errore passeggero, al prossimo lancio si rilegge.
    "Assente" solo se la pagina contiene ancora la licenza aperta: una pagina anti-bot o la home non dicono nulla."""
    url = note_url(r)
    res = {"id": source_key(r), "url": url, "esito": "non verificabile", "pagina": url, "frase": "", "motivo": "",
           "dubbie": [], "riprova": False, "restrittiva": False, "licenza": ""}
    if not url:
        return res | {"motivo": "nessun URL nelle note"}
    try:
        final = url
        for _ in range(5):  # il client non segue i rimandi: ogni passo passa da get(), che controlla il robots.txt
            page = f.get(final)
            if not page.has_redirect_location:
                break
            final = urljoin(final, page.headers["location"])
            if host_key(final) != host_key(url):
                return res | {"pagina": final, "motivo": "rimanda a un altro host"}
        else:
            return res | {"pagina": final, "motivo": "troppi rimandi"}
        if page.status_code >= 400:
            return res | {"motivo": f"HTTP {page.status_code}", "riprova": page.status_code in RETRY_STATUS}
        ss = sentences(page.text)
        res["pagina"] = final
        res["restrittiva"] = restrictive_clause(page.text, nc=False)  # esclusiva proprietà / diritti riservati: serve ad activate.py
        res["dubbie"] = [cut(s, *m.span()) for s in ss if (m := MONEY.search(s)) and REUSE.search(s) and not non_commercial(s)][:5]
        res["licenza"] = license_of(best_sentence(page.text))
        if s := next((s for s in ss if non_commercial(s)), ""):
            m = NON_COMMERCIAL.search(s)
            return res | {"esito": "presente", "frase": cut(s, *(m.span() if m else (0, 0)))}
        if is_open(res["licenza"]):
            return res | {"esito": "assente"}
        return res | {"motivo": "nella pagina non c'è la licenza aperta"}
    except Blocked:
        return res | {"motivo": "vietata da robots.txt"}
    except RobotsUnknown:
        return res | {"motivo": "robots.txt non raggiungibile", "riprova": True}
    except Exception as e:  # una pagina rotta non deve fermare il giro
        return res | {"motivo": f"errore {type(e).__name__}", "riprova": True}


def read_state(path: Path) -> dict[str, dict]:
    """id → ultimo esito. Una riga troncata da un'interruzione si salta."""
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
                out[rec["id"]] = rec
            except (ValueError, KeyError, TypeError):
                pass
    return out


def render_clauses(rows: list[dict], state: dict[str, dict]) -> str:
    done = [(r, state[source_key(r)]) for r in rows if state.get(source_key(r), {}).get("url") == note_url(r)]
    auth = read_authorizations()
    kind = lambda r, a: "autorizzate" if a["esito"] == "presente" and r["codice_istat"] in auth else a["esito"]  # noqa: E731
    by = {k: [(r, a) for r, a in done if kind(r, a) == k] for k in ("presente", "autorizzate", "non verificabile", "assente")}
    cell = lambda x: x.replace("|", "\\|")  # noqa: E731
    name = lambda r: f"{r['comune']} ({r['provincia']})"  # noqa: E731
    out = ["# Fonti attive: clausola non commerciale nella pagina della licenza", "",
           "Generato da `python licenses.py --clausole`. Riconoscimento automatico sul solo italiano, da controllare a mano. "
           "Guarda solo la pagina citata nelle note del registro: non altre pagine, PDF o testi caricati via JavaScript.", "",
           f"- Fonti attive: {len(rows)}; ancora da controllare: {len(rows) - len(done)}"]
    out += [f"- {k.capitalize()}: {len(v)}" for k, v in by.items()]
    out += ["", "## Presente", "", "| comune | frase | pagina |", "|---|---|---|"]
    out += [f"| {cell(name(r))} | «{cell(a['frase'])}» | {cell(a['pagina'])} |" for r, a in by["presente"]]
    out += ["", "## Autorizzate", "", "Clausola presente, superata dall'autorizzazione scritta del Comune (autorizzazioni.csv).", "",
            ", ".join(name(r) for r, _ in by["autorizzate"])]
    out += ["", "## Non verificabile", "", "| comune | motivo | pagina |", "|---|---|---|"]
    out += [f"| {cell(name(r))} | {cell(a['motivo'])} | {cell(a['pagina'])} |" for r, a in by["non verificabile"]]
    out += ["", "## Assente", "", ", ".join(name(r) for r, _ in by["assente"])]
    odd: dict[str, list[str]] = {}
    for _, a in done:
        for s in a["dubbie"]:
            odd.setdefault(s, []).append(a["pagina"])
    out += ["", "## Frasi con lucro o commercio non classificate come clausola", ""]
    out += [f"- «{s}» (pagine: {len(u)}, per esempio {u[0]})" for s, u in sorted(odd.items(), key=lambda x: -len(x[1]))]
    return "\n".join(out) + "\n"


def clauses(rows: list[dict], todo: list[dict], out: Path) -> int:
    """Controlla le fonti di `todo` non ancora controllate; il report copre tutte le attive di `rows`. Non scrive i CSV."""
    state = read_state(CLAUSES_STATE)
    todo = [r for r in todo if (a := state.get(source_key(r))) is None or a["riprova"] or a["url"] != note_url(r)]
    print(f"da controllare: {len(todo)}", flush=True)
    gate = NetGate()
    gate.net.prefetch(urlsplit(note_url(r)).netloc for r in todo if note_url(r))
    todo = interleave(todo, lambda r: gate.net.subnet(urlsplit(note_url(r)).netloc))
    CLAUSES_STATE.parent.mkdir(parents=True, exist_ok=True)
    cut = CLAUSES_STATE.exists() and not CLAUSES_STATE.read_bytes().endswith(b"\n")
    try:
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=20) as client, \
                open(CLAUSES_STATE, "a", encoding="utf-8") as log:
            log.write("\n" * cut)
            fetcher = Fetcher(client, cache_dir=CACHE_DIR, gate=gate)
            pool = ThreadPoolExecutor(8)
            pending = {pool.submit(check_clause, fetcher, r): r for r in todo}
            try:
                n = 0
                while pending:
                    # con timeout: su Windows un'attesa senza limite non sente Ctrl+C
                    for job in wait(pending, timeout=1, return_when=FIRST_COMPLETED).done:
                        r, a = pending.pop(job), job.result()
                        n += 1
                        state[a["id"]] = a
                        log.write(json.dumps(a, ensure_ascii=False) + "\n")
                        log.flush()
                        print(f"{n}/{len(todo)} {r['comune']:<28} {a['esito']:<17} {a['motivo']}", flush=True)
            finally:
                pool.shutdown(cancel_futures=True)
    finally:  # anche dopo Ctrl+C il report mostra quanto fatto
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_clauses(rows, state), encoding="utf-8")
        print(f"report: {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--comune", action="append", help="solo questo comune (ripetibile)")
    p.add_argument("--cms", help="tutti i comuni con questo CMS (es. design_comuni_html), non solo i candidati")
    p.add_argument("--regione", action="append", help="solo questa regione (ripetibile), per esempio lombardia")
    p.add_argument("--out", type=Path, help="file del report")
    p.add_argument("--conflitto", action="store_true",
                   help="solo le righe con marcatore `conflitto` (ricalcola dopo un cambio della regola sulle clausole)")
    p.add_argument("--no-csv", action="store_true", help="non aggiornare i CSV")
    p.add_argument("--clausole", action="store_true", help="elenca le fonti attive con clausola non commerciale (non scrive i CSV)")
    args = p.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    rows = read_rows()
    only = {c.lower() for c in args.comune} if args.comune else None
    regions = {slugify(x) for x in args.regione or []}
    if args.clausole:
        active = [r for r in rows if r["stato"] == "attivo"]
        todo = [r for r in active if (not only or r["comune"].lower() in only) and (not regions or slugify(r["regione"]) in regions)]
        return clauses(active, todo, args.out or CLAUSES_REPORT)
    args.out = args.out or REPORT
    todo = [r for r in rows if r["sito"] and (only or r["stato"] != "sospeso") and (not regions or slugify(r["regione"]) in regions) and (r["comune"].lower() in only if only else
                                              (r["stato"] != "attivo" and "] conflitto" in r["note"]) if args.conflitto else                                              r["cms"] == args.cms if args.cms else
                                              r["stato"] == "candidato" or r["comune"].lower() in EXTRA)]
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=20, follow_redirects=True) as client:
        fetcher = Fetcher(client, cache_dir=CACHE_DIR, gate=NetGate())  # siti diversi sullo stesso IP: 1 richiesta/s in tutto
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda r: analyze(fetcher, r), todo))
    for r, a in zip(todo, results):
        a["licenza"], a["raccomandazione"] = recommend(a)
        print(f"{a['comune']:<24} {a['cms']:<14} {a['classe']:<14} {a['licenza']:<12} {a['raccomandazione']}", flush=True)
        if not args.no_csv and r["stato"] not in PROTECTED:  # `stato` non si tocca; le righe protette cambiano solo per scelta
            r["licenza"] = a["licenza"]
            # [raccomandazione] e "conflitto" servono ad activate.py: la clausola restrittiva non sta in altre colonne
            tag = f"licenza[{a['raccomandazione'].split()[0]}]" + (" conflitto" if a["conflitto"] else "")
            r["note"] = (f"{tag}: {a['pagina']} — «{a['frase']}»" if a["frase"]
                         else f"{tag}: non trovata ({a['errore'] or 'nessuna pagina'})")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(results), encoding="utf-8")
    if not args.no_csv:
        write_rows(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
