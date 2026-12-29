"""Regola di attivazione automatica: una condizione per test, più le righe protette."""

import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
from datetime import date  # noqa: E402

import activate  # noqa: E402
from netcluster import NetGate, Network  # noqa: E402
from activate import check, declassa, judge, note_with_reason, riprendi, select, sospendi, summary_md  # noqa: E402
from registry import COLUMNS  # noqa: E402

NOW = 1_800_000_000_000
BOX = "10.4,45.0,11.4,44.1"
OK_ROW = {"regione": "Lombardia", "comune": "Lecco", "cms": "plone", "robots_ok": "si", "licenza": "CC-BY-4.0",
          "url_eventi": "", "note": "licenza[attivare]: https://x.it/note-legali — «CC-BY 4.0»", "stato": "candidato"}


@pytest.fixture(autouse=True)
def _gate_ripristinato(monkeypatch):
    monkeypatch.setattr(activate.httpfetch, "DEFAULT_GATE", None)  # main() lo imposta: non deve restare ai test dopo


def row(**kw):
    return {c: "" for c in COLUMNS} | OK_ROW | kw


def test_tutto_a_posto():
    assert check(row()) is None
    assert check(row(cms="design_comuni_html", url_eventi="https://x.it/eventi")) is None
    assert check(row(licenza="CC0")) is None


def test_a_adapter_disponibile():
    assert "adapter" in check(row(cms="altro"))
    assert "adapter" in check(row(cms=""))
    assert "pagina eventi" in check(row(cms="design_comuni_html"))


@pytest.mark.parametrize("lic", ["CC-BY-SA-4.0", "CC-BY-NC-4.0", "CC-BY-ND", "CC-BY-NC/ND", "IODL", "riservata",
                                 "non-chiara", "non trovata", "solo-software", ""])
def test_b_licenza_non_aperta(lic):
    assert "licenza" in check(row(licenza=lic))


def test_b_note_legali_non_verificate_o_con_clausola():
    assert "non verificata" in check(row(note="auto: sito"))
    assert "restrittiva" in check(row(note="licenza[attivare] conflitto: x"))
    assert "controllare" in check(row(note="licenza[verificare]: x"))


def test_c_robots():
    assert "robots" in check(row(robots_ok="no"))
    assert "robots" in check(row(robots_ok=""))
    assert "robots" in check(row(note="licenza[escludere]: robots vieta"))


def test_d_dry_run():
    ev = {"title": "Sagra", "startTime": NOW + 1, "endTime": NOW + 2, "lat": 44.6, "lng": 10.9}
    assert judge([ev], BOX, NOW, None) is None
    assert "nessun evento" in judge([], BOX, NOW, None)
    assert "nessun evento" in judge([ev | {"endTime": NOW - 1, "startTime": NOW - 2}], BOX, NOW, None)  # passato
    assert "nessun evento" in judge([ev | {"title": ""}], BOX, NOW, None)
    assert "fuori provincia" in judge([ev | {"lat": 50.0}], BOX, NOW, None)
    no_coords = ev | {"lat": None, "lng": None}
    assert judge([no_coords], BOX, NOW, (44.6, 10.9)) is None  # vale il centro del comune
    assert "fuori provincia" in judge([no_coords], BOX, NOW, None)


def test_righe_protette_non_si_toccano():
    rows = [row(stato=s, comune=s) for s in ("manuale", "escluso", "attivo", "candidato", "da_verificare")]
    rows.append(row(stato="candidato", regione="Veneto", comune="altra"))
    assert [r["comune"] for r in select(rows, {"lombardia"})] == ["candidato", "da_verificare"]


def test_motivo_nelle_note_e_idempotente():
    r = row(note="licenza[attivare]: x")
    n = note_with_reason(r, "dry-run: nessun evento futuro valido")
    assert n.startswith("attivazione: dry-run: nessun evento futuro valido | licenza[attivare]")
    assert note_with_reason(r | {"note": n}, "altro motivo") == "attivazione: altro motivo | licenza[attivare]: x"
    assert note_with_reason(r | {"note": n}, None) == "licenza[attivare]: x"


def test_errore_imprevisto_in_un_sito_non_ferma_le_altre(monkeypatch):
    import activate

    class Boom:
        def events(self, *a):
            raise ValueError("unknown url type: '/robots.txt'")

    monkeypatch.setattr(activate, "load_sources", lambda rows: {"lecco": Boom()})
    events, reason = activate.fetch_events(row(), None, None)
    assert events == [] and reason.startswith("dry-run: errore imprevisto (ValueError")


def test_ricontrollo_solo_i_respinti_per_nessun_evento():
    no_ev = "attivazione: dry-run: nessun evento futuro valido | licenza[attivare]: x"
    rows = [row(comune="a", stato="da_verificare", note=no_ev),
            row(comune="b", stato="da_verificare", note="attivazione: clausola restrittiva sui contenuti | x"),
            row(comune="c", stato="da_verificare", note="attivazione: dry-run: coordinate fuori provincia | x"),
            row(comune="d", stato="candidato", note=no_ev),  # mai respinta davvero: non è un "da_verificare"
            row(comune="e", stato="attivo", note=no_ev), row(comune="f", stato="escluso", note=no_ev),
            row(comune="g", stato="da_verificare", note=no_ev, regione="Veneto")]
    assert [r["comune"] for r in select(rows, None, "nessun evento futuro valido")] == ["a", "g"]
    assert [r["comune"] for r in select(rows, {"veneto"}, "nessun evento futuro valido")] == ["g"]
    assert len(select(rows, None)) == 5  # senza filtro sul motivo: da_verificare e candidato di tutte le regioni


def test_riepilogo_del_ricontrollo():
    todo = [row(comune="Lecco", codice_istat="1"), row(comune="Como", codice_istat="2"),
            row(comune="Verona", codice_istat="3", regione="Veneto")]
    text = summary_md(todo, {"1": None, "2": "dry-run: nessun evento futuro valido", "3": "dry-run: nessun evento futuro valido"})
    assert "| Lombardia | 2 | 1 | 1 |" in text and "| Veneto | 1 | 0 | 1 |" in text
    assert "Attivati in Lombardia: Lecco." in text and "Veneto: " not in text.split("Attivati")[-1]
    assert "**Totale**: 3 rivalutati, 1 attivati." in text


OGGI = date(2026, 12, 21)


def test_declassa_tocca_solo_le_righe_indicate_e_il_ricontrollo_le_ritrova():
    rows = [row(comune="Lecco", stato="attivo"), row(comune="Como", stato="attivo"), row(comune="Sondrio", stato="da_verificare")]
    prima = [dict(r) for r in rows]
    assert [r["comune"] for r in declassa(rows, ["lecco"], OGGI)] == ["Lecco"]
    assert rows[0]["stato"] == "da_verificare"
    assert rows[0]["note"].startswith("attivazione: dry-run: nessun evento futuro valido (declassata 2026-12-21) | licenza[attivare]")
    assert rows[1:] == prima[1:]
    assert [r["comune"] for r in select(rows, None, "nessun evento futuro valido")] == ["Lecco"]  # Sondrio: motivo diverso
    assert check(rows[0]) is None  # il ricontrollo la rivaluta come una respinta qualunque


def test_declassa_nome_sconosciuto_o_non_attivo_o_ambiguo_non_scrive_nulla():
    rows = [row(comune="Lecco", stato="attivo"), row(comune="Como", stato="candidato"),
            row(comune="Bagno", stato="attivo", regione="Lombardia"), row(comune="Bagno", stato="attivo", regione="Toscana")]
    prima = [dict(r) for r in rows]
    for nomi, parte in ((["zzz"], "zzz: sconosciuto"), (["como"], "como: sconosciuto o non attivo"), (["bagno"], "ambiguo")):
        with pytest.raises(ValueError, match=parte):
            declassa(rows, ["lecco"] + nomi, OGGI)
        assert rows == prima  # nemmeno «lecco», valido


def test_declassa_tutto_o_niente_elenca_tutti_i_rifiutati_con_il_motivo():
    rows = [row(comune="Lecco", stato="attivo"), row(comune="Mano", stato="attivo", note="verificato a mano 2026-03"),
            row(comune="Lic", stato="attivo", licenza="CC-BY-NC-4.0")]
    prima = [dict(r) for r in rows]
    with pytest.raises(ValueError) as e:
        declassa(rows, ["lecco", "mano", "lic", "zzz"], OGGI)
    msg = str(e.value)
    assert "mano: non tornerebbe attiva" in msg and "lic: non tornerebbe attiva" in msg and "zzz: sconosciuto" in msg
    assert "lecco" not in msg
    assert rows == prima


def test_main_declassa_non_si_combina_e_non_tocca_la_rete(monkeypatch, capsys):
    import activate

    rows: list[dict] = []
    scritte = []
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "write_rows", lambda r: scritte.append(r))
    monkeypatch.setattr(activate.httpx, "Client", lambda *a, **k: pytest.fail("rete"))

    def fresche():
        rows[:] = [row(comune="Lecco", stato="attivo")]

    fresche()
    with pytest.raises(SystemExit):
        activate.main(["--declassa", "lecco", "--tutte"])
    with pytest.raises(SystemExit):
        activate.main(["--declassa", "zzz"])
    assert scritte == [] and rows[0]["stato"] == "attivo"
    assert activate.main(["--declassa", "lecco", "--dry-run"]) == 0 and scritte == []  # dry-run: niente scrittura
    fresche()
    assert activate.main(["--declassa", "lecco"]) == 0 and len(scritte) == 1 and scritte[0][0]["stato"] == "da_verificare"
    assert "build_source_licenses.py" in capsys.readouterr().out


def test_sospendi_scrive_il_motivo_e_il_ricontrollo_non_la_riprende():
    rows = [row(comune="Lecco", stato="attivo", licenza="non-chiara"), row(comune="Como", stato="attivo")]
    como = dict(rows[1])
    assert [r["comune"] for r in sospendi(rows, ["lecco"], "clausola non commerciale", OGGI)] == ["Lecco"]
    assert rows[0]["stato"] == "sospeso" and rows[0]["licenza"] == "non-chiara" and rows[1] == como
    assert rows[0]["note"].startswith("attivazione: clausola non commerciale (sospesa 2026-12-21) | licenza[attivare]")
    assert select(rows, None, "nessun evento futuro valido") == []


@pytest.mark.parametrize("names, motivo", [(["lecco", "zzz"], "m"), (["lecco"], " "), (["lecco"], "a | b")])
def test_sospendi_rifiuta_senza_scrivere(names, motivo):
    rows = [row(comune="Lecco", stato="attivo")]
    prima = [dict(r) for r in rows]
    with pytest.raises(ValueError):
        sospendi(rows, names, motivo, OGGI)
    assert rows == prima


def test_main_sospendi(monkeypatch):
    import activate

    rows = [row(comune="Lecco", stato="attivo")]
    scritte = []
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "write_rows", lambda r: scritte.append(r))
    for argv in (["--sospendi", "lecco"], ["--motivo", "m", "--tutte"], ["--sospendi", "lecco", "--motivo", "m", "--tutte"]):
        with pytest.raises(SystemExit):
            activate.main(argv)
    assert activate.main(["--sospendi", "lecco", "--motivo", "m", "--dry-run"]) == 0 and scritte == []


@pytest.mark.parametrize("motivo", ["richiesta del titolare", "dry-run: nessun evento futuro valido"])
def test_ccby_sospesa_resta_fuori_da_ogni_selezione(motivo):
    rows = [row(comune="Lecco", stato="attivo")]
    sospendi(rows, ["lecco"], motivo, OGGI)
    assert check(rows[0]) is None  # la licenza non la blocca: la blocca solo lo stato
    for regions, only in ((None, ""), ({"lombardia"}, ""), (None, "nessun evento futuro valido")):
        assert select(rows, regions, only) == []


@pytest.mark.parametrize("argv", [["--tutte"], ["--regione", "lombardia"],
                                  ["--tutte", "--only-reason", "nessun evento futuro valido"]])
def test_main_non_riattiva_una_sospesa(monkeypatch, tmp_path, argv):
    import activate

    rows = [row(comune="Lecco", stato="attivo")]
    sospendi(rows, ["lecco"], "dry-run: nessun evento futuro valido", OGGI)  # il motivo peggiore: lo riconosce --only-reason
    prima = dict(rows[0])
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(activate, "HERE", tmp_path)
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "write_rows", lambda r: None)
    monkeypatch.setattr(activate, "fetch_events", lambda *a: ([], None))  # se venisse selezionata tornerebbe attiva
    monkeypatch.setattr(activate, "judge", lambda *a: None)
    assert activate.main(argv) == 0 and rows[0] == prima


@pytest.mark.parametrize("stato", ["da_verificare", "candidato", "sospeso"])
def test_sospendi_vale_anche_per_le_non_attive(stato):
    rows = [row(comune="Lecco", stato=stato, note="attivazione: vecchio motivo | licenza[attivare]: x")]
    sospendi(rows, ["lecco"], "nuovo", OGGI)
    assert rows[0]["stato"] == "sospeso"
    assert rows[0]["note"] == "attivazione: nuovo (sospesa 2026-12-21) | licenza[attivare]: x"


@pytest.mark.parametrize("stato", ["escluso", "manuale"])
def test_sospendi_rifiuta_escluse_e_manuali(stato):
    rows = [row(comune="Lecco", stato="attivo"), row(comune="Como", stato=stato)]
    prima = [dict(r) for r in rows]
    with pytest.raises(ValueError, match="como"):
        sospendi(rows, ["lecco", "como"], "m", OGGI)
    assert rows == prima


def test_sospendi_omonimi_per_codice_istat():
    rows = [row(comune="Livo", stato="attivo", regione="Lombardia", codice_istat="001"),
            row(comune="Livo", stato="da_verificare", regione="Trentino-Alto Adige", codice_istat="002")]
    with pytest.raises(ValueError, match="ambiguo.*001.*002"):
        sospendi(rows, ["livo"], "m", OGGI)
    sospendi(rows, ["002"], "m", OGGI)
    assert [r["stato"] for r in rows] == ["attivo", "sospeso"]


@pytest.mark.parametrize("nota", ["licenza[attivare]: x", ""])
def test_riprendi_torna_da_verificare_senza_motivo(nota):
    rows = [row(comune="Lecco", stato="attivo", note=nota)]
    sospendi(rows, ["lecco"], "m", OGGI)
    assert [r["comune"] for r in riprendi(rows, ["lecco"])] == ["Lecco"]
    assert rows[0]["stato"] == "da_verificare" and rows[0]["note"] == nota
    assert select(rows, None) == rows


def test_riprendi_solo_le_sospese_tutto_o_niente():
    rows = [row(comune="Lecco", stato="sospeso"), row(comune="Como", stato="escluso")]
    prima = [dict(r) for r in rows]
    with pytest.raises(ValueError, match="como: sconosciuto o non sospeso"):
        riprendi(rows, ["lecco", "como"])
    assert rows == prima


def test_main_riprendi(monkeypatch):
    import activate

    rows = [row(comune="Lecco", stato="sospeso")]
    scritte = []
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "write_rows", lambda r: scritte.append(r))
    for altro in (["--tutte"], ["--declassa", "lecco"], ["--sospendi", "lecco", "--motivo", "m"]):
        with pytest.raises(SystemExit):
            activate.main(["--riprendi", "lecco", *altro])
    assert activate.main(["--riprendi", "lecco", "--dry-run"]) == 0 and scritte == []
    rows[0]["stato"] = "sospeso"  # il dry-run lavora sulle righe in memoria
    assert activate.main(["--riprendi", "lecco"]) == 0 and scritte[0][0]["stato"] == "da_verificare"


def test_check_vale_anche_dopo_un_primo_passaggio_con_il_motivo_nelle_note():
    r = row(note="attivazione: dry-run: nessun evento futuro valido | licenza[attivare]: https://x.it/note — «CC-BY 4.0»")
    assert check(r) is None
    assert "restrittiva" in check(r | {"note": "attivazione: dry-run: x | licenza[attivare] conflitto: y"})


def test_istat_valuta_solo_le_righe_indicate(monkeypatch):
    rows = [row(comune=c, codice_istat=i, stato="da_verificare", cms="") for c, i in (("alfa", "001"), ("beta", "002"))]
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "Geocoder", lambda *a, **k: SimpleNamespace(save=lambda: None))
    assert activate.main(["--istat", "002", "--dry-run"]) == 0
    assert activate.httpfetch.DEFAULT_GATE.ip_interval == 1.0  # limite per IP attivo
    with pytest.raises(SystemExit):
        activate.main(["--istat", "999"])


def test_ricontrollo_dal_runner_salta_le_subnet_del_mac():
    rows = [row(comune="a", sito="https://a.it"), row(comune="b", sito="https://b.it"), row(comune="c", sito="")]
    net = Network({"a.it": "10.0.1.1", "b.it": "10.0.9.1"}.get)
    assert [r["comune"] for r in activate.fuori_dalle_subnet(rows, ["10.0.1.0/24"], net)] == ["b", "c"]
    wf = (Path(__file__).parents[3] / ".github" / "workflows" / "recheck-sources.yml").read_text(encoding="utf-8")
    assert "--salta-subnet-mac" in wf


def test_i_comuni_dello_stesso_hosting_non_vanno_in_fila(monkeypatch):
    ips = {"a1.it": "10.0.1.1", "a2.it": "10.0.1.1", "b.it": "10.0.2.1"}
    rows = [row(comune=h[:-3], codice_istat=h, stato="da_verificare", sito=f"https://{h}") for h in ips]
    visti = []
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "NetGate", lambda: NetGate(Network(ips.get)))
    monkeypatch.setattr(activate, "fetch_events", lambda r, c, now: (visti.append(r["comune"]) or [], "dry-run: x"))
    monkeypatch.setattr(activate, "Geocoder", lambda *a, **k: SimpleNamespace(save=lambda: None))
    assert activate.main(["--tutte", "--dry-run", "--workers", "1"]) == 0
    assert visti == ["a1", "b", "a2"]


CC = "<p>I contenuti del sito sono rilasciati con licenza CC-BY 4.0.</p>"
NC = "<p>I contenuti possono essere riutilizzati per scopi non commerciali | solo così.</p>"
LEGALI = {  # comune: (status, corpo o destinazione del rimando, motivo atteso nella nota)
    "pulita": (200, CC, None),
    "nc": (200, CC + NC, "clausola non commerciale nelle note legali"),
    "riservata": (200, CC + "<p>Tutti i diritti riservati.</p>", "clausola restrittiva nelle note legali"),
    "guasto": (503, "", "note legali non verificabili (HTTP 503"),
    "vietata": (200, CC, "note legali non verificabili (vietata da robots.txt"),
    "altrove": (301, "https://altro.it/note", "note legali non verificabili (rimanda a un altro host"),
    "allahome": (301, "https://allahome.it/", "note legali non verificabili (la pagina è la home"),
    "muta": (200, "<p>Benvenuti.</p>", "note legali non verificabili (nella pagina non c'è la licenza aperta"),
    "piede": (200, "<p>Tutti i diritti riservati.</p>", "note legali non verificabili (nella pagina non"),
    "sharealike": (200, CC.replace("CC-BY", "CC-BY-SA"), "note legali non verificabili (ora dichiara CC-BY-SA-4.0"),
    "senzaeventi": (200, CC, "dry-run: nessun evento futuro valido"),
}


@pytest.mark.parametrize("dry", [False, True])
def test_attivazione_rilegge_le_note_legali(monkeypatch, tmp_path, capsys, dry):
    viste, scritte = [], []

    def handler(request):
        host, path = request.url.host.removesuffix(".it"), request.url.path
        viste.append(host + path)
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /" if host == "vietata" else "")
        status, body, _ = LEGALI[host]
        if path == "/":
            return httpx.Response(200, text=CC)
        return httpx.Response(status, headers={"location": body}) if status == 301 else httpx.Response(status, text=body)

    def riga(c, **kw):
        return row(comune=c, codice_istat=c, sito=f"https://{c}.it", stato="da_verificare",
                   note=f"licenza[attivare]: https://{c}.it/note — «x»", **kw)

    rows = [riga(c) for c in LEGALI]
    rows += [row(comune=s, codice_istat=s, stato=s) for s in ("attivo", "sospeso")]
    prima = [dict(r) for r in rows]
    client = httpx.Client
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(activate.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(activate, "Fetcher", partial(activate.Fetcher, min_interval=0, backoff=0))
    monkeypatch.setattr(activate, "NetGate", lambda: NetGate(Network(lambda h: None), ip_interval=0))
    monkeypatch.setattr(activate, "CACHE_DIR", None)
    monkeypatch.setattr(activate, "HERE", tmp_path)
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "write_rows", lambda r: scritte.append(r))
    monkeypatch.setattr(activate, "fetch_events", lambda r, c, now: (
        [], "dry-run: nessun evento futuro valido" if r["comune"] == "senzaeventi" else None))
    monkeypatch.setattr(activate, "judge", lambda *a: None)
    assert activate.main(["--tutte"] + ["--dry-run"] * dry) == 0

    out = capsys.readouterr().out
    assert "Attivi: 1 su 11" in out
    assert not [v for v in viste if v.startswith(("altro/", "senzaeventi"))] and "vietata/note" not in viste
    if dry:
        assert scritte == [] and rows == prima
        return
    assert rows[-2:] == prima[-2:]
    for r, (_, _, motivo) in zip(rows, LEGALI.values()):
        assert r["stato"] == ("attivo" if motivo is None else "da_verificare"), r["comune"]
        assert motivo is None or r["note"].startswith(f"attivazione: {motivo}"), r["note"]
        assert check(r) is None and activate.note_url(r) == f"https://{r['comune']}.it/note"  # resta rivalutabile
    assert [r["comune"] for r in select(rows, None, "nessun evento futuro valido")] == [
        "guasto", "vietata", "altrove", "allahome", "muta", "piede", "sharealike", "senzaeventi"]


# --- ricontrollo dal Mac (#206) ---

LONTANE = "attivazione: dry-run: fonte non raggiungibile (robots.txt non raggiungibile ( [ConnectTimeout])) | licenza[attivare]: x"
NET = ["10.0.1.0/24"]
RETE = Network({"in.it": "10.0.1.1", "out.it": "10.0.9.1"}.get)


def mac_row(comune, motivo, sito="https://out.it", istat="4", **kw):
    nota = f"attivazione: {motivo} | licenza[attivare]: x"
    return row(comune=comune, codice_istat=istat, sito=sito, stato="da_verificare", note=nota, **kw)


def test_il_mac_riprende_non_raggiungibili_subnet_e_marcate():
    rows = [mac_row("muta", "dry-run: fonte non raggiungibile (robots.txt non raggiungibile ( [ReadTimeout]))"),
            mac_row("ambigua", "dry-run: fonte non raggiungibile (pagina eventi non raggiungibile o vietata da robots.txt: u)"),
            mac_row("subnet", "dry-run: nessun evento futuro valido", sito="https://in.it"),
            mac_row("legale", "note legali non verificabili (HTTP 503: u)", sito="https://in.it"),
            mac_row("cambiata", "dry-run: errore imprevisto (ValueError: x) (dal Mac)"),
            mac_row("fuori", "dry-run: nessun evento futuro valido"),  # raggiungibile dal runner: resta al giro della domenica
            mac_row("clausola", "clausola restrittiva nelle note legali (u)", sito="https://in.it"),
            mac_row("403", "dry-run: fonte non raggiungibile (pagina eventi assente o non leggibile (HTTP 403): u)"),
            mac_row("denied", "dry-run: fonte non raggiungibile (Client error '400 Bad request: request method denied' for url 'u')"),
            mac_row("disallow", "dry-run: fonte non raggiungibile (robots.txt vieta la pagina eventi (Disallow): u) (dal Mac)"),
            mac_row("vietata", "note legali non verificabili (vietata da robots.txt: u) (dal Mac)")]
    rows += [row(comune=s, codice_istat="4", stato=s, note=LONTANE) for s in ("attivo", "sospeso", "escluso", "manuale")]
    assert [r["comune"] for r in activate.select_mac(rows, NET, RETE, 0)] == ["muta", "ambigua", "subnet", "legale", "cambiata"]


def test_i_blocchi_del_mac_coprono_tutto_in_quattro_settimane():
    rows = [mac_row(f"c{i}", "dry-run: fonte non raggiungibile (x)", istat=f"{i:06}") for i in range(10)]
    visti = [r["comune"] for w in range(100, 104) for r in activate.select_mac(rows, [], RETE, w)]
    assert sorted(visti) == sorted(r["comune"] for r in rows)


def test_una_marcata_resta_al_mac_e_non_al_giro_del_runner(monkeypatch):
    rows = [mac_row("marcata", "dry-run: nessun evento futuro valido (dal Mac)"),
            mac_row("libera", "dry-run: nessun evento futuro valido")]
    visti = []
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "read_nets", lambda: [])
    monkeypatch.setattr(activate, "NetGate", lambda: NetGate(Network(lambda h: None), ip_interval=0))
    monkeypatch.setattr(activate, "fetch_events", lambda r, c, now: (visti.append(r["comune"]) or [], "dry-run: x"))
    monkeypatch.setattr(activate, "Geocoder", lambda *a, **k: SimpleNamespace(save=lambda: None))
    assert activate.main(["--tutte", "--only-reason", "nessun evento futuro valido", "--salta-subnet-mac", "--dry-run"]) == 0
    assert visti == ["libera"]
    with pytest.raises(SystemExit):
        activate.main(["--tutte", "--dal-mac", "--salta-subnet-mac"])


def test_il_tetto_del_mac_tiene_in_attesa_e_scrive_l_elenco(monkeypatch, tmp_path, capsys):
    lista = tmp_path / "mac-mini.txt"
    lista.write_text("# intestazione\nalfa\nzeta\n\n# subnet\nnet:10.0.1.0/24\n", encoding="utf-8")
    nuove = [mac_row(c, "dry-run: fonte non raggiungibile (x)", sito=s, cms="design_comuni_html", url_eventi="https://x/e")
             for c, s in (("beta", "https://out.it"), ("gamma", "https://in.it"), ("zeta2", "https://out.it"),
                          ("doppia", "https://out.it"))]
    for i, r in enumerate(nuove):
        r["codice_istat"] = str(i)
    rows = nuove + [row(comune="doppia", stato="attivo", cms="wordpress-dci", sito="https://altro.it")]
    prima = dict(nuove[2])
    monkeypatch.setattr(activate, "MAC_MAX_MIN", 1)  # 60 s: due design (25 s), la terza no
    monkeypatch.setattr(activate, "LIST_FILE", lista)
    monkeypatch.setattr(activate, "resolved_list", lambda **kw: [])
    monkeypatch.setattr(activate, "read_nets", lambda: NET)
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "write_rows", lambda r: None)
    monkeypatch.setattr(activate, "select_mac", lambda r, *a: r[:4])
    monkeypatch.setattr(activate, "NetGate", lambda: NetGate(RETE, ip_interval=0))
    monkeypatch.setattr(activate, "fetch_events", lambda *a: ([], None))
    monkeypatch.setattr(activate, "judge", lambda *a: None)
    monkeypatch.setattr(activate, "check_legal", lambda *a: {})
    monkeypatch.setattr(activate, "Geocoder", lambda *a, **k: SimpleNamespace(save=lambda: None, lookup=lambda *a: None))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "s.md"))
    assert activate.main(["--tutte", "--dal-mac"]) == 0
    assert [r["stato"] for r in nuove] == ["attivo", "attivo", "da_verificare", "da_verificare"]  # beta, gamma, zeta2, doppia
    assert nuove[2] == prima  # in attesa: riga invariata, il prossimo giro la riprende
    summary = (tmp_path / "s.md").read_text(encoding="utf-8")
    assert "Attivabili ma non attivate: 2." in summary and "zeta2 (in attesa" in summary and "stesso nome" in summary
    assert "::warning" in capsys.readouterr().out
    assert lista.read_text(encoding="utf-8") == "# intestazione\nalfa\nbeta\nzeta\n\n# subnet\nnet:10.0.1.0/24\n"  # gamma sta in net:
    activate.add_names(["beta"], lista)
    assert lista.read_text(encoding="utf-8").count("beta") == 1


@pytest.mark.parametrize("dry", [False, True])
def test_il_mac_marca_i_respinti_e_li_riprende(monkeypatch, tmp_path, dry):
    rows = [mac_row("muta", "dry-run: fonte non raggiungibile (x)"), row(comune="viva", stato="attivo", codice_istat="4")]
    prima = [dict(r) for r in rows]
    scritte = []
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(activate, "LIST_FILE", tmp_path / "mac-mini.txt")  # non esiste: se venisse scritto il test fallisce
    monkeypatch.setattr(activate, "resolved_list", lambda **kw: [])
    monkeypatch.setattr(activate, "read_nets", lambda: [])
    monkeypatch.setattr(activate, "read_rows", lambda: rows)
    monkeypatch.setattr(activate, "write_rows", lambda r: scritte.append(r))
    monkeypatch.setattr(activate, "date", SimpleNamespace(today=lambda: date.fromordinal(7 * 100)))  # blocco 0
    monkeypatch.setattr(activate, "NetGate", lambda: NetGate(RETE, ip_interval=0))
    monkeypatch.setattr(activate, "fetch_events", lambda *a: ([], "dry-run: errore imprevisto (x)"))
    monkeypatch.setattr(activate, "Geocoder", lambda *a, **k: SimpleNamespace(save=lambda: None))
    assert activate.main(["--tutte", "--dal-mac"] + ["--dry-run"] * dry) == 0
    assert not (tmp_path / "mac-mini.txt").exists() and rows[1] == prima[1]
    if dry:
        assert scritte == [] and rows == prima
        return
    assert rows[0]["note"].startswith("attivazione: dry-run: errore imprevisto (x) (dal Mac) | ")
    assert activate.select_mac(rows, [], RETE, 100) == [rows[0]]


def test_workflow_del_ricontrollo_dal_mac_senza_segreti():
    wf = (Path(__file__).parents[3] / ".github" / "workflows" / "recheck-sources.yml").read_text(encoding="utf-8")
    mac = wf.split("\n  mac:\n")[1].split("\n  recheck:\n")[0]
    assert "runs-on: [self-hosted, macOS, ARM64, mac-eventi]" in mac and "github.ref == 'refs/heads/main'" in mac
    assert "secrets." not in mac and "persist-credentials: false" in mac and "--dal-mac" in mac
    assert "permissions:\n      contents: read\n    defaults:" in mac.replace("\r\n", "\n")
    assert "pull_request:" not in wf and "pull_request_target" not in wf
    assert wf.count("self-hosted, macOS") == 1
    pubblica = wf.split("\n  pubblica:\n")[1]
    assert "!cancelled() && needs.recheck.result == 'success'" in pubblica and "tools/importer/sources/mac-mini.txt" in pubblica
