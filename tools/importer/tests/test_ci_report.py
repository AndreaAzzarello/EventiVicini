"""Matrice per regione e riepilogo unico del workflow."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
from ci_report import BUDGET, QUOTA, load_sizes, mac_summary, main, matrix, read_floor, reconcile_days, simulate, summary, update_sizes  # noqa: E402


def row(regione, stato="attivo"):
    return {"regione": regione, "stato": stato}


# #172: eventi per regione (run del 27/11 e del 23/12) e scritture per riscrivere tutta la regione (eventi + bundle + 2)
NOMI = ("abruzzo basilicata calabria campania emilia-romagna friuli-venezia-giulia lazio liguria lombardia marche molise "
        "piemonte puglia sardegna sicilia toscana trentino-alto-adige umbria valle-d-aosta veneto").split()
DIC = dict(zip(NOMI, [24, 1, 244, 53, 198, 27, 103, 89, 895, 79, 2, 255, 20, 38, 60, 257, 1798, 28, 13, 430]))
NOV = dict(zip(NOMI, [23, 12, 209, 37, 677, 48, 73, 67, 1500, 70, 2, 373, 32, 44, 40, 238, 2458, 37, 26, 717]))


@pytest.mark.parametrize("sizes", [None, {}, DIC, NOV, {r: n * 10 for r, n in NOV.items()}, {"lombardia": 60_000}])
def test_somma_dei_tetti_di_scrittura_entro_il_budget(sizes):
    m = matrix([row(r) for r in NOMI], sizes=sizes)
    assert len(m["include"]) == 20 and sum(j["writes"] for j in m["include"]) <= BUDGET["writes"]


@pytest.mark.parametrize("sizes, casi", [(DIC, {"trentino-alto-adige": 1_944, "lombardia": 1_149}),
                                         (NOV, {"trentino-alto-adige": 2_657, "lombardia": 1_924})])
def test_il_tetto_di_scrittura_copre_la_riscrittura_delle_regioni_grandi(sizes, casi):
    writes = {j["region"]: j["writes"] for j in matrix([row(r) for r in NOMI], sizes=sizes)["include"]}
    assert all(writes[r] >= n for r, n in casi.items())


def test_una_regione_sola_ha_tutto_il_budget_di_scritture():
    # lo sblocco di una regione oltre il tetto: lancio manuale con regione=X
    m = matrix([row(r) for r in NOMI], only="trentino-alto-adige", sizes=DIC)
    assert [j["writes"] for j in m["include"]] == [BUDGET["writes"]]


def test_matrice_solo_regioni_con_fonti_attive_e_quote_divise():
    m = matrix([row("Emilia-Romagna"), row("Emilia-Romagna"), row("Lombardia"), row("Veneto", "candidato")])
    assert (m["regions"], m["geocode"]) == (["emilia-romagna", "lombardia"], 1_500)
    assert [j["writes"] for j in m["include"]] == [7_500, 7_500]  # senza dimensioni note: parti uguali
    assert [j["reads"] for j in m["include"]] == [BUDGET["reads"] * 2 // 3, BUDGET["reads"] // 3]  # in proporzione alle fonti
    assert matrix([row("Lombardia"), row("Veneto")], only="Veneto")["regions"] == ["veneto"]
    assert matrix([])["regions"] == []


def test_riepilogo_unico_con_quote():
    stats = [{"region": "lombardia", "events": 100, "reads": 150, "writes": 10, "unchanged": 90, "hidden": 1,
              "sources": 5, "geocode": 7, "deferred": 0},
             {"region": "veneto", "events": 50, "reads": 60, "writes": 0, "unchanged": 50, "hidden": 0}]
    text = summary(stats, {"reads": 40, "deleted": 12, "due": 12})
    assert "| lombardia | 5 | 100 | 150 |  | 10 | 90 | 1 | 7 | 0 |" in text
    assert "| letture | 250 | 50000 | ok |" in text and "| cancellazioni | 12 | 20000 | ok |" in text
    assert "oltre il 75%" in summary([{"region": "x", "events": 1, "reads": 40_000, "writes": 0, "unchanged": 0, "hidden": 0}], None)


def test_riepilogo_fonti_inattive_solo_informativo():
    base = {"region": "marche", "events": 1, "reads": 0, "writes": 0, "unchanged": 0, "hidden": 0}
    idle = [{"region": "marche", "city": "Muta", "name": "muta", "lastEventsAt": ""},
            {"region": "marche", "city": "Ferma", "name": "ferma", "lastEventsAt": "2026-11-10"}]
    text = summary([base | {"idle_sources": idle}], None)
    assert "### Fonti attive senza eventi da 4 settimane" in text and "activate.py --declassa" in text
    assert "| Ferma | marche | ferma | 2026-11-10 |" in text and "| Muta | marche | muta | mai |" in text
    assert "⚠️" not in text.split("### Fonti attive senza eventi")[1] and "::warning" not in text
    assert "Fonti attive senza eventi" not in summary([base], None)
    assert "Fonti attive senza eventi" not in summary([base | {"idle_sources": []}], None)


WEIGHTS = {f"r{i:02d}": w for i, w in enumerate([255, 157, 111, 86, 66, 54, 25, 16, 13, 12, 11, 90, 80, 70, 60, 50, 40, 30, 20, 10])}


def test_riconciliazione_deterministica_bilanciata_e_indipendente_dall_ordine():
    a = reconcile_days(WEIGHTS)
    assert a == reconcile_days(dict(reversed(list(WEIGHTS.items()))))
    load = [sum(w for r, w in WEIGHTS.items() if a[r] == d) for d in range(7)]
    assert max(load) - min(load) <= max(WEIGHTS.values()) and set(a.values()) == set(range(7))
    assert reconcile_days({}) == {} and reconcile_days({"x": 5}) == {"x": 0}


def test_flag_riconciliazione_solo_nel_giorno_assegnato_e_budget_entro_il_limite():
    rows = [row(r) for r, w in WEIGHTS.items() for _ in range(w)]
    days = reconcile_days(WEIGHTS)
    for weekday in range(7):
        m = matrix(rows, weekday=weekday)
        assert {j["region"] for j in m["include"] if j["reconcile"]} == {r for r, d in days.items() if d == weekday}
        assert sum(j["reads"] for j in m["include"]) <= BUDGET["reads"]
    assert all(j["reconcile"] for j in matrix(rows, force_reconcile=True)["include"])
    only = matrix(rows, only="r00", weekday=days["r00"])  # con una sola regione il giorno non cambia
    assert only["include"][0]["reconcile"] and only["include"][0]["reads"] <= BUDGET["reads"]


def test_simulazione_italia_nessun_giorno_oltre_l_80_per_cento():
    regions = {r: {"events": w * 20, "sources": w} for r, w in WEIGHTS.items()}  # scenario estremo: 20 eventi a fonte
    sim = simulate(regions)
    assert len(sim["days"]) == 7 and all(t["worst"] <= 0.8 for t in sim["days"])
    assert all(t["reads"] <= BUDGET["reads"] for t in sim["days"]) and QUOTA["reads"] > BUDGET["reads"]


# Run del 4/11/2026: 978 fonti attive, Piemonte (116) si riconciliava, Trentino-Alto Adige (88 fonti, ~1.800 eventi) ebbe 2.102 letture
# ma ne stimava 2.274 (manifest scaduto: rilettura dei suoi documenti) e non scrisse nulla.
OGGI = {"trentino-alto-adige": 88, "piemonte": 116, "lombardia": 270} | {f"altra-{i:02d}": w for i, w in enumerate([30] * 16 + [24])}


def giorno_piemonte():
    return reconcile_days(OGGI)["piemonte"]


def test_caso_trentino_budget_per_fonti_non_basta():
    m = matrix([row(r) for r, w in OGGI.items() for _ in range(w)], weekday=giorno_piemonte())
    budget = {j["region"]: j["reads"] for j in m["include"]}
    assert 1_900 < budget["trentino-alto-adige"] < 2_274  # ~2.102 come nel run: la stima 2.274 lo supera


def test_minimo_per_regione_dagli_eventi_dell_ultimo_import():
    rows = [row(r) for r, w in OGGI.items() for _ in range(w)]
    m = matrix(rows, weekday=giorno_piemonte(), sizes={"trentino-alto-adige": 1_773, "lombardia": 1_575})
    budget = {j["region"]: j["reads"] for j in m["include"]}
    assert budget["trentino-alto-adige"] >= 2_274 and budget["lombardia"] >= read_floor(1_575)
    assert sum(budget.values()) <= BUDGET["reads"]  # i minimi sono tolti dalla quota, non aggiunti
    assert all(j["reconcile"] for j in m["include"] if j["region"] == "piemonte")


def test_minimi_troppo_grandi_o_cache_assente_tornano_alla_proporzione():
    rows = [row(r) for r, w in OGGI.items() for _ in range(w)]
    def letture(**kw):  # le scritture dipendono sempre da `sizes` (#172): qui si confronta solo il riparto delle letture
        return [j["reads"] for j in matrix(rows, **kw)["include"]]

    base = letture()
    assert letture(sizes={}) == base and letture(sizes=None) == base
    enormi = letture(sizes={"trentino-alto-adige": 60_000})
    assert enormi == base and sum(enormi) <= BUDGET["reads"]
    una = matrix(rows, only="trentino-alto-adige", sizes={"trentino-alto-adige": 1_773})["include"]
    assert una[0]["reads"] == BUDGET["reads"]  # rilancio di una regione sola: tutto il budget


def test_dimensioni_aggiornate_dalle_statistiche_e_cache_illeggibile(tmp_path):
    assert update_sizes([{"region": "lombardia", "events": 1_575}, {"region": "x", "events": 0}, {}], {"veneto": 834, "x": 9}) == {
        "veneto": 834, "x": 9, "lombardia": 1_575}
    f = tmp_path / "sizes.json"
    assert load_sizes(f) == {}
    f.write_text("non json", encoding="utf-8")
    assert load_sizes(f) == {}
    f.write_text('{"veneto": 834}', encoding="utf-8")
    assert load_sizes(f) == {"veneto": 834}


# #89: avviso di calo
from ci_report import DROP_HISTORY_DAYS, check_drop  # noqa: E402


def storico(per_giorno: dict[str, dict]) -> dict:
    return {"days": {d: {"regions": v.get("regions", {}), "sources": v.get("sources", {})} for d, v in per_giorno.items()}}


GIORNI_CALO = [f"2026-11-{d:02d}" for d in range(16, 23)]  # 7 giorni prima di oggi (23/11)
DATA_OGGI = "2026-11-23"


def regione(eventi, valore=200):
    return storico({d: {"regions": {"toscana": valore}} for d in GIORNI_CALO}), [{"region": "toscana", "events": eventi}]


def test_calo_del_25_per_cento_della_regione_avvisa_con_valori():
    h, st = regione(150)
    msgs, _ = check_drop(st, h, DATA_OGGI)
    assert len(msgs) == 1
    assert "toscana" in msgs[0] and "150" in msgs[0] and "200" in msgs[0] and "7 giorni" in msgs[0]


def test_calo_del_9_per_cento_e_il_fine_settimana_passano():
    h, st = regione(182)
    assert check_drop(st, h, DATA_OGGI)[0] == []


def test_la_media_di_sette_giorni_assorbe_il_fine_settimana():
    h = storico({d: {"regions": {"toscana": v}} for d, v in zip(GIORNI_CALO, [220, 220, 220, 220, 220, 190, 180])})  # media ~210
    assert check_drop([{"region": "toscana", "events": 175}], h, DATA_OGGI)[0] == []  # -17% sulla media: sotto soglia


def test_le_fonti_inattive_non_cambiano_check_drop():
    h, st = regione(150)
    idle = [{"region": "toscana", "city": "X", "name": "x", "lastEventsAt": ""}]
    assert check_drop(st, h, DATA_OGGI) == check_drop([st[0] | {"idle_sources": idle}], h, DATA_OGGI)


def test_senza_storico_sufficiente_non_avvisa():
    h = storico({d: {"regions": {"toscana": 200}} for d in GIORNI_CALO[-2:]})
    assert check_drop([{"region": "toscana", "events": 10}], h, DATA_OGGI)[0] == []
    assert check_drop([{"region": "toscana", "events": 10}], storico({}), DATA_OGGI)[0] == []


def test_regione_piccola_non_avvisa():
    h, st = regione(0, valore=10)
    assert check_drop(st, h, DATA_OGGI)[0] == []


def sorgenti(oggi, **storia):
    h = storico({d: {"sources": {"toscana/scandicci": storia.get("ieri", 40)}} for d in GIORNI_CALO})
    return h, [{"region": "toscana", "events": 100, "source_events": {"scandicci": oggi}}]


def test_fonte_grande_a_zero_senza_errore_avvisa():
    h, st = sorgenti(0)
    msgs, _ = check_drop(st, h, DATA_OGGI)
    assert len(msgs) == 1 and "toscana/scandicci" in msgs[0] and "40" in msgs[0] and "0 eventi" in msgs[0]


def test_fonte_a_zero_con_errore_dichiarato_passa():
    h, _ = sorgenti(0)
    assert check_drop([{"region": "toscana", "events": 100, "source_events": {}}], h, DATA_OGGI)[0] == []  # in errore: assente


def test_fonte_piccola_o_non_a_zero_passa():
    assert check_drop(*reversed(sorgenti(0, ieri=5)), DATA_OGGI)[0] == []
    assert check_drop(*reversed(sorgenti(3)), DATA_OGGI)[0] == []


def test_fonte_a_40_con_uno_zero_nella_finestra_avvisa_ancora():
    """Un solo zero nei giorni precedenti (anti-bot, errore di ieri) non zittisce più l'avviso per 7 giorni."""
    h = storico({d: {"sources": {"toscana/scandicci": 0 if i == 2 else 40}} for i, d in enumerate(GIORNI_CALO)})
    msgs, _ = check_drop([{"region": "toscana", "events": 100, "source_events": {"scandicci": 0}}], h, DATA_OGGI)
    assert len(msgs) == 1 and "toscana/scandicci" in msgs[0] and "40.0" in msgs[0]
    soli_due = storico({d: {"sources": {"toscana/scandicci": 40 if i < 2 else 0}} for i, d in enumerate(GIORNI_CALO)})
    assert check_drop([{"region": "toscana", "events": 100, "source_events": {"scandicci": 0}}], soli_due, DATA_OGGI)[0] == []


def gruppo(zeroed, active, net="217.73.228.0/24"):
    return [{"region": "marche", "events": 100, "zeroed_groups": [{"region": "marche", "net": net, "zeroed": zeroed, "active": active}]}]


def test_gruppo_di_fonti_azzerate_sulla_stessa_rete_avvisa_con_i_nomi():
    msgs, _ = check_drop(gruppo(["Camerino", "Cingoli", "Morrovalle", "Petriolo"], 6), storico({}), DATA_OGGI)
    assert len(msgs) == 1 and "217.73.228.0/24" in msgs[0] and "4 fonti su 6" in msgs[0] and "Camerino" in msgs[0]
    assert len(check_drop(gruppo(list("ABCDEFGHI"), 9), storico({}), DATA_OGGI)[0]) == 1  # il 21/12: 9 su 9


def test_gruppo_sotto_il_numero_o_sotto_la_quota_non_avvisa():
    assert check_drop(gruppo(["A", "B", "C"], 3), storico({}), DATA_OGGI)[0] == []  # meno di ZERO_GROUP_MIN
    assert check_drop(gruppo(["A", "B", "C", "D"], 20), storico({}), DATA_OGGI)[0] == []  # 4 su 20: sotto la quota


def test_storico_aggiornato_potato_e_idempotente():
    h, st = sorgenti(7)
    for d in range(1, DROP_HISTORY_DAYS + 2):
        h["days"][f"2026-10-{d:02d}"] = {"regions": {"toscana": 1}, "sources": {}}
    _, new = check_drop(st, h, DATA_OGGI)
    assert "2026-10-01" not in new["days"] and len(new["days"]) == DROP_HISTORY_DAYS
    assert new["days"][DATA_OGGI]["sources"]["toscana/scandicci"] == 7 and new["days"][DATA_OGGI]["regions"]["toscana"] == 100
    _, again = check_drop(st, new, DATA_OGGI)  # la stessa run due volte: stesso risultato, oggi non entra nella media
    assert again["days"][DATA_OGGI] == new["days"][DATA_OGGI]


# Fonti saltate e calo (import #100 del 30/11: FVG 30 contro 46,7 con 3 fonti saltate; Umbria 27 contro 34,5)

def fvg(eventi, saltate, valore=46.7, storia=None):
    h = storico({d: {"regions": {"friuli-venezia-giulia": round(valore)}, "sources": storia or {}} for d in GIORNI_CALO})
    return h, [{"region": "friuli-venezia-giulia", "events": eventi, "skipped_sources": saltate}]


def saltata(nome, prima, regional=False, regione="friuli-venezia-giulia"):
    return {"source": nome, "city": nome.title(), "region": regione, "error": "ConnectTimeout", "before": prima, "regional": regional}


def test_calo_spiegato_dalle_fonti_saltate_non_avvisa_ma_segnala():
    h, st = fvg(30, [saltata("remanzacco", 10), saltata("talmassons", 2), saltata("rive-d-arcano", 1)])
    spiegati: list[str] = []
    msgs, new = check_drop(st, h, DATA_OGGI, spiegati)
    assert msgs == [] and len(spiegati) == 1
    assert "friuli-venezia-giulia" in spiegati[0] and "13" in spiegati[0] and "43" in spiegati[0] and "spiegato" in spiegati[0]
    assert new["days"][DATA_OGGI]["regions"]["friuli-venezia-giulia"] == 43  # nello storico gli eventi visibili, non solo gli estratti


def test_calo_reale_non_compensato_avvisa_anche_con_fonti_saltate():
    h, st = fvg(28, [saltata("talmassons", 2)])  # 28 + 2 = 30 contro 47: il calo c'è davvero
    spiegati: list[str] = []
    msgs, _ = check_drop(st, h, DATA_OGGI, spiegati)
    assert len(msgs) == 1 and spiegati == [] and "sarebbero 30" in msgs[0]


def test_senza_fonti_saltate_il_calo_avvisa_come_prima():
    h, st = fvg(30, [])
    assert len(check_drop(st, h, DATA_OGGI)[0]) == 1


def test_compensazione_usa_lo_storico_della_fonte_prima_di_ieri_del_comune():
    h, st = fvg(30, [saltata("remanzacco", 1)], storia={"friuli-venezia-giulia/remanzacco": 14})
    spiegati: list[str] = []
    msgs, _ = check_drop(st, h, DATA_OGGI, spiegati)
    assert msgs == [] and "44" in spiegati[0]  # 14 dallo storico, non l'1 di «ieri» del comune


def test_fonte_regionale_saltata_senza_storico_non_compensa_col_totale_della_regione():
    h, st = fvg(30, [saltata("ticketmaster-friuli-venezia-giulia", 2450, regional=True)])
    spiegati: list[str] = []
    msgs, _ = check_drop(st, h, DATA_OGGI, spiegati)
    assert len(msgs) == 1 and spiegati == []  # 2450 è il totale della regione: non spiega nulla


def test_fonte_regionale_saltata_con_storico_compensa_col_suo_valore():
    h, st = fvg(30, [saltata("ert", 999, regional=True)], storia={"friuli-venezia-giulia/ert": 15})
    spiegati: list[str] = []
    assert check_drop(st, h, DATA_OGGI, spiegati)[0] == [] and "45" in spiegati[0]


def test_fonte_saltata_di_un_altra_regione_non_compensa():
    h, st = fvg(30, [saltata("remanzacco", 13, regione="veneto")])
    assert len(check_drop(st, h, DATA_OGGI)[0]) == 1


def test_regione_piccola_umbria_sotto_la_soglia_assoluta_non_avvisa():
    h = storico({d: {"regions": {"umbria": 34 if i % 2 else 35}} for i, d in enumerate(GIORNI_CALO)})  # media ~34,5
    assert check_drop([{"region": "umbria", "events": 27}], h, DATA_OGGI)[0] == []  # -22% ma solo -7,5 eventi


def test_soglia_assoluta_non_nasconde_un_calo_grande():
    h = storico({d: {"regions": {"umbria": 35}} for d in GIORNI_CALO})
    assert len(check_drop([{"region": "umbria", "events": 20}], h, DATA_OGGI)[0]) == 1  # -43%, -15 eventi


def test_il_minimo_copre_la_riconciliazione_con_i_bundle():
    assert read_floor(244) >= 635  # Calabria: 1,95 letture per evento + 154 bundle (run 51284681566)


def test_riepilogo_del_mac_totali_riuscite_fallite_e_giro_interrotto():
    doc = {"names": ["a", "b", "c"], "seconds": 125.4, "done": False, "deadline": True,
           "results": {"a": {"events": 7, "error": None}, "b": {"events": 0, "error": "PermissionError: /Users/x/f", "crash": "PermissionError"}}}
    text = mac_summary(doc)
    assert "3 fonti in elenco, 1 riuscite, 1 fallite, 1 senza esito, 7 eventi grezzi; durata almeno 2 min 5 s." in text
    assert "Scadenza dei 45 minuti" in text and "interrotto" in text and "Senza esito: `c`." in text
    assert "| `b` | `PermissionError` |" in text and "| `a` | 7 |" in text and "/Users/" not in text


def test_riepilogo_del_mac_neutralizza_il_testo_dei_siti():
    bad = "a|b`c<img src=x> [x](http://e) @tizio ::error::no\u202e\u200b\nseconda riga"
    text = mac_summary({"names": [bad], "seconds": 1, "done": True, "deadline": False, "results": {bad: {"events": 0, "error": bad}}})
    cell = "`a/b'c<img src=x> [x](http://e) @tizio : error: no`"
    assert f"| {cell} | {cell} |" in text and "seconda" not in text


def test_riepilogo_del_mac_senza_esiti_o_illeggibili(monkeypatch, tmp_path):
    out = tmp_path / "s.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(out))
    (tmp_path / "rotto.json").write_text("[1]", encoding="utf-8")
    for name in ("manca.json", "rotto.json"):
        assert main(["mac-summary", str(tmp_path / name)]) == 0
    assert out.read_text(encoding="utf-8").count("Nessun dato") == 2
