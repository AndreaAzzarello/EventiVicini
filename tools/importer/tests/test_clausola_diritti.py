"""Regola di licenza: "tutti i diritti riservati" è accettato solo se riferito esplicitamente a loghi, stemmi, marchi
o elementi grafici; "esclusiva proprietà" è sempre una restrizione. Casi reali in fixtures/html/note_legali_*.html."""

import sys
from functools import partial
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import licenses  # noqa: E402
from licenses import classify, restrictive_clause, sentences  # noqa: E402
from detect_cms import license_of  # noqa: E402
from netcluster import Network  # noqa: E402
from registry import COLUMNS  # noqa: E402

HTML = Path(__file__).parent / "fixtures" / "html"


def page(name: str) -> str:
    return (HTML / f"note_legali_{name}.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("comune", ["bolzano", "ala"])
def test_diritti_riservati_su_marchi_e_loghi_non_e_una_restrizione(comune):
    """Casi reali (Bolzano, Ala/Trentino): CC-BY 4.0 sui contenuti, diritti riservati solo su marchi, loghi, banner."""
    html = page(comune)
    assert "Tutti i diritti riservati" in html and not restrictive_clause(html)
    licenza = next(s for s in sentences(html) if "CC-BY" in s or "creativecommons" in s)
    assert license_of(licenza) == "CC-BY-4.0" and classify(licenza) == "contenuti"


def test_diritti_riservati_nel_piede_di_pagina_resta_una_restrizione():
    """Caso reale (Acqui Terme): "© Comune … Tutti i diritti riservati" senza riferimento a loghi o marchi."""
    assert restrictive_clause(page("acqui"))


@pytest.mark.parametrize("testo,atteso", [
    ("I loghi e gli stemmi sono di proprietà del Comune. Tutti i diritti riservati.", False),
    ("Tutti i diritti riservati sui marchi e sui loghi presenti nel sito.", False),
    ("Die Logos und das Wappen der Gemeinde sind Eigentum der Gemeinde. Alle Rechte vorbehalten.", False),
    ("Les logos et les armoiries de la commune sont sa propriété. Tous droits réservés.", False),
    ("Tutti i diritti riservati.", True),
    ("I testi del sito sono liberi. Il Comune è sempre al lavoro. Tutti i diritti riservati.", True),
    ("Alle Rechte vorbehalten.", True),
    ("Tous droits réservés.", True),
    # "esclusiva proprietà" resta una restrizione anche se la frase nomina i loghi
    ("I loghi sono di esclusiva proprietà del Comune.", True),
    ("I contenuti sono di esclusiva proprietà del Comune.", True),
])
def test_clausola_in_testo_sintetico(testo, atteso):
    assert restrictive_clause(f"<p>{testo}</p>") is atteso


@pytest.mark.parametrize("testo", [
    "Il materiale pubblicato può essere scaricato ed utilizzato esclusivamente senza fini di lucro purché ne venga citata la fonte.",
    "Pertanto nulla, neppure in parte, può essere copiato, modificato o rivenduto per fini di lucro.",
    "I contenuti possono essere riutilizzati per scopi non commerciali.",
    "È vietato l'utilizzo dei contenuti per fini commerciali.",
    "Gli enti possono usare i contenuti senza fini di lucro.",
    "I contenuti sono riutilizzabili dai soggetti che non li utilizzino a fini di lucro.",
    "Le associazioni possono riutilizzare i contenuti solo per scopi non commerciali.",
    "Il materiale può essere utilizzato solo da enti senza fini di lucro.",
    "L'utilizzo dei contenuti è riservato alle associazioni senza scopo di lucro.",
    "L'uso commerciale è vietato.",
    "Il sito è destinato a uso personale e non commerciale.",
    "È vietato qualsiasi uso commerciale.",
    "E' vietata la riproduzione dei contenuti di questo sito web ad uso commerciale o comunque al fine di trarne una qualsiasi utilità.",
    "Tutti i contenuti possono essere scaricati o utilizzati solo secondo le modalità previste dai diritti stessi e comunque non per uso commerciale.",
    "È vietato l'uso commerciale dei contenuti.",
    "Non è consentito l'uso commerciale dei contenuti.",
    "Uso commerciale dei contenuti vietato.",
    "È vietata la commercializzazione dei contenuti.",
    "I contenuti sono utilizzabili solo per uso personale e non commerciale.",
    "È vietata la riproduzione a scopo commerciale dei contenuti.",
    "I contenuti possono essere utilizzati ad esclusione di fini commerciali.",
    "Nessun contenuto può essere copiato a fini commerciali.",
    "È vietato riprodurre i contenuti con finalità commerciali.",
    "I contenuti non possono essere riutilizzati con finalità di lucro.",
    "Il riutilizzo dei contenuti è ammesso per finalità non commerciali.",
])
def test_riuso_solo_non_commerciale_e_una_restrizione(testo):
    assert restrictive_clause(f"<p>{testo}</p>")


@pytest.mark.parametrize("testo", [
    "Le associazioni senza fini di lucro possono richiedere il materiale",
    "Gli enti senza scopo di lucro possono riutilizzare i contenuti.",
    "Le organizzazioni non a scopo di lucro possono distribuire materiale informativo.",
    "Le associazioni di volontariato, che non hanno fini di lucro, possono richiedere il materiale.",
    "I soggetti che non perseguono scopi di lucro possono inviare contenuti.",
    "Le associazioni culturali senza alcun fine di lucro pubblicano i propri contenuti.",
    "Gli organismi non aventi fini di lucro possono ritirare il materiale.",
    "Il Comune consente il link al sito sia su siti pubblici che a fini di lucro.",
    "I dati sono riutilizzabili anche per fini commerciali con licenza CC-BY 4.0.",
    "Uso commerciale consentito dei contenuti.",
    "È consentito il riutilizzo dei contenuti, anche per fini commerciali.",
    "Salvo dove non diversamente specificato, i contenuti sono riutilizzabili anche per fini commerciali.",
    "I contenuti possono essere utilizzati per scopi commerciali e non commerciali.",
    "I contenuti sono riutilizzabili per fini commerciali e non commerciali.",
    "Il riutilizzo dei contenuti è consentito per qualsiasi fine, anche commerciale.",
    "Non è vietato utilizzare i contenuti per fini commerciali.",
    "Uso commerciale e non commerciale dei contenuti consentito.",
])
def test_non_lucro_del_soggetto_o_uso_commerciale_ammesso_non_e_una_restrizione(testo):
    assert not restrictive_clause(f"<p>{testo}</p>")


def test_licenses_non_riscrive_le_righe_attive_e_manuali(monkeypatch, tmp_path):
    base = {c: "" for c in COLUMNS} | {"sito": "https://x.it", "cms": "design_comuni_html", "licenza": "CC-BY-4.0", "note": "prima"}
    rows = [base | {"comune": s, "stato": s} for s in ("attivo", "manuale", "sospeso", "candidato")]
    prima = [dict(r) for r in rows]
    visti = []

    def analyze(_, r):
        visti.append(r["stato"])
        return {"comune": r["comune"], "cms": r["cms"], "pagina": "https://x.it/note", "frase": "I contenuti sono CC-BY 4.0",
                "classe": "contenuti", "conflitto": True, "robots_api": "si", "robots_eventi": "si", "errore": ""}

    monkeypatch.setattr(licenses, "read_rows", lambda: rows)
    monkeypatch.setattr(licenses, "write_rows", lambda r: None)
    monkeypatch.setattr(licenses, "analyze", analyze)
    assert licenses.main(["--cms", "design_comuni_html", "--out", str(tmp_path / "r.md")]) == 0
    assert sorted(visti) == ["attivo", "candidato", "manuale"]
    assert rows[:3] == prima[:3] and "conflitto" in rows[3]["note"]


def test_licenses_legge_una_sospesa_solo_se_nominata_e_non_la_scrive(monkeypatch, tmp_path):
    base = {c: "" for c in COLUMNS} | {"sito": "https://x.it", "cms": "plone", "note": "prima] conflitto", "stato": "sospeso"}
    rows = [base | {"comune": "Modena"}]  # è in EXTRA: senza filtro sarebbe letta di default
    prima = [dict(r) for r in rows]
    letti = []

    def analyze(_, r):
        letti.append(r["comune"])
        return {"comune": r["comune"], "cms": r["cms"], "pagina": "https://x.it/note", "frase": "I contenuti sono CC-BY 4.0",
                "classe": "contenuti", "conflitto": False, "robots_api": "si", "robots_eventi": "si", "errore": ""}

    monkeypatch.setattr(licenses, "read_rows", lambda: rows)
    monkeypatch.setattr(licenses, "write_rows", lambda r: None)
    monkeypatch.setattr(licenses, "analyze", analyze)
    out = ["--out", str(tmp_path / "r.md")]
    for argv in ([], ["--cms", "plone"], ["--conflitto"]):
        assert licenses.main(argv + out) == 0
    assert letti == []
    assert licenses.main(["--comune", "Modena"] + out) == 0
    assert letti == ["Modena"] and rows == prima


CC = '<p>I contenuti del sito sono rilasciati con licenza CC-BY 4.0.</p>'
PAGINE = {
    "presente.it": (200, CC + "<p>I contenuti possono essere riutilizzati per scopi non commerciali.</p>"),
    "assente.it": (200, CC + "<p>I contenuti si possono riutilizzare anche per fini commerciali.</p>"),
    "antibot.it": (200, "<p>Verifica di essere una persona.</p>"),
    "vietato.it": (403, "no"),
    "guasto.it": (503, "giù"),
    "altrove.it": (301, "https://altro.it/note"),
    "altro.it": (200, CC),
    "interno.it": (301, "https://www.interno.it/note"),
    "www.interno.it": (200, CC),
    "robots.it": (200, CC),
}


def test_clausole_esiti_ripresa_e_csv_intatti(monkeypatch, tmp_path):
    viste = []

    def handler(request):
        host, path = request.url.host, request.url.path
        viste.append(host + path)
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /" if host == "robots.it" else "")
        status, body = PAGINE[host]
        return httpx.Response(status, headers={"location": body}) if status == 301 else httpx.Response(status, text=body)

    base = {c: "" for c in COLUMNS} | {"stato": "attivo"}
    hosts = [h for h in PAGINE if h not in ("altro.it", "www.interno.it")]
    rows = [base | {"comune": h, "codice_istat": h, "note": f"licenza[attivare]: https://{h}/note — «x»"} for h in hosts]
    client = httpx.Client
    monkeypatch.setattr(licenses.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(licenses, "Fetcher", partial(licenses.Fetcher, min_interval=0, backoff=0))
    gate = licenses.NetGate
    monkeypatch.setattr(licenses, "NetGate", lambda: gate(Network(lambda h: None), ip_interval=0))
    monkeypatch.setattr(licenses, "CACHE_DIR", None)
    monkeypatch.setattr(licenses, "CLAUSES_STATE", tmp_path / "stato.jsonl")
    monkeypatch.setattr(licenses, "read_rows", lambda: rows)
    monkeypatch.setattr(licenses, "write_rows", lambda r: pytest.fail("i CSV non si scrivono"))
    report = tmp_path / "r.md"
    assert licenses.main(["--clausole", "--out", str(report)]) == 0
    state = licenses.read_state(tmp_path / "stato.jsonl")
    assert {k: (v["esito"], v["motivo"], v["riprova"]) for k, v in state.items()} == {
        "presente.it": ("presente", "", False),
        "assente.it": ("assente", "", False),
        "antibot.it": ("non verificabile", "nella pagina non c'è la licenza aperta", False),
        "vietato.it": ("non verificabile", "HTTP 403", False),
        "guasto.it": ("non verificabile", "HTTP 503", True),
        "altrove.it": ("non verificabile", "rimanda a un altro host", False),
        "robots.it": ("non verificabile", "vietata da robots.txt", False),
        "interno.it": ("assente", "", False),  # stesso sito: il rimando si segue
    }
    assert state["altrove.it"]["pagina"] == "https://altro.it/note"
    assert not [v for v in viste if v.startswith("altro.it")]  # al rimando non parte nessuna richiesta
    assert viste.index("www.interno.it/robots.txt") < viste.index("www.interno.it/note")
    assert "robots.it/note" not in viste
    testo = report.read_text(encoding="utf-8")
    assert "per scopi non commerciali.» | https://presente.it/note" in testo
    assert "ancora da controllare: 0" in testo and "anche per fini commerciali" in testo

    # ripresa dopo un'interruzione a metà riga: si rilegge solo l'errore passeggero
    with open(tmp_path / "stato.jsonl", "a", encoding="utf-8") as f:
        f.write('{"id": "tro')
    viste.clear()
    assert licenses.main(["--clausole", "--out", str(report)]) == 0
    assert {v.split("/")[0] for v in viste} == {"guasto.it"}
    assert len(licenses.read_state(tmp_path / "stato.jsonl")) == 8


def test_frase_citata_contiene_la_clausola_anche_se_lunga():
    s = "a " * 300 + "nulla " + "b " * 75 + "per fini di lucro " + "c " * 200
    m = licenses.NON_COMMERCIAL.search(s)
    frase = licenses.cut(s, *m.span())
    assert len(frase) == 300 and "per fini di lucro" in frase
