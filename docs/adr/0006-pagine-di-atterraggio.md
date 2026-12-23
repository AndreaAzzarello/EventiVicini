# 0006 — Pagine di atterraggio per città: un taglio è un filtro fisso

Data: 2026-12-23

## Contesto
Le famiglie cercano «eventi con bambini a Modena questo weekend» o «eventi gratis a Bologna» (#21). Le combinazioni di filtri erano varianti della pagina città, non pagine indicizzabili.

## Decisione
- `/citta/<slug>/bambini|gratis|weekend`: stessa load, stesso componente e stessa lista (quindi stessa voce di cache, +0 letture) della pagina città; la tabella è `web/src/lib/tagli.ts`, il matcher `web/src/params/taglio.ts`.
- Il filtro del taglio vince sull'URL; i filtri extra si sommano. Si torna alla pagina città solo se l'utente toglie o cambia il filtro del taglio: in `weekend` il filtro è la data; in `bambini` e `gratis` cambiare data aggiunge un filtro e si resta nel taglio.
- Indicizzabile con almeno 3 eventi nel taglio e almeno 3 della città fuori dal taglio, senza mostre e rassegne lunghe; altrimenti `noindex`. La seconda condizione evita il doppione della pagina città. Con lista incompleta non si deduce `noindex`.
- «Weekend» è quello del chip: sabato e domenica (non da venerdì 18:00 come la fascia della home). Indicizzabile se supera la soglia il weekend corrente o il successivo.
- JSON-LD: solo `BreadcrumbList` (anche sulla pagina città). `Event` resta sulla pagina del singolo evento.
- Link verso un taglio solo se la sua pagina è indicizzabile.

## Alternative scartate
Parametro opzionale sulla rotta città (sposta file e route id); tre cartelle statiche (codice triplicato); categorie come tagli (pagine sottili, per ora); testi generati; `ItemList` o `Event` sugli elenchi; finestra del weekend da venerdì sera.

## Conseguenze e limiti
- La lista città ha il tetto di 100 eventi: nelle città dense un taglio può perderne.
- La soglia 3 non è misurata sui dati veri.
- La sitemap le elenca (`tools/importer/sitemap.py`, job `cleanup`) con la stessa regola, applicata alle righe dei bundle `c_<slug>` che il job `import` ha già in memoria: nessuna lettura in più. Casi comuni a importer e web: `tagliCases` in `docs/schema/parity.json`. Chi cambia la regola in `tagli.ts` cambia anche `sitemap.py`.
- La sitemap è una foto del `cleanup` (più 12 ore di cache): tra un import e l'altro una pagina può cambiare stato.
- Restano fuori dalla sitemap i tagli di una città il cui bundle è stato saltato, o senza eventi nel giro dell'importer.
- A parità di giorno e ora il web ordina i titoli con `localeCompare('it')`, l'importer con lo slug: può contare solo al 100° posto.
- Oltre 900.000 byte `sm_luoghi` esce senza tagli, con un `::warning`: a quel punto va diviso in più pagine.
