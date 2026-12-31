# Flusso dell'app

Come funziona Eventi Vicini, dalle fonti comunali alla pagina nel browser. I campi dei dati sono in [schema-dati.md](schema-dati.md). Componenti, cartelle, variabili d'ambiente e riassunto dei permessi sono in [architettura.md](architettura.md). I termini sono quelli di [GLOSSARY.md](GLOSSARY.md).

## Panoramica

Ogni giorno l'importer Python legge gli eventi pubblici dai siti dei comuni e da alcune fonti regionali. Li normalizza e li geocodifica, poi li scrive in Firestore nella collezione `events`. Nello stesso giro scrive le liste precalcolate (`bundles`), la copertura per regione (`coverage`) e le statistiche (`stats`).

Il sito è un'app SvelteKit su Cloudflare Pages. Il Worker legge Firestore via REST con un account di servizio di sola lettura (`web/src/lib/server/firestore.ts`, `web/src/lib/server/gauth.ts`) e disegna le pagine sul server. Le pagine pubbliche non leggono mai gli eventi direttamente da Firestore. Il browser usa l'SDK Firebase solo per login, preferiti, proposte, segnalazioni e area admin (l'admin legge e scrive `events` dal browser) (`web/src/lib/firebase/client.ts`, caricato su richiesta).

```mermaid
flowchart LR
    fonti["Siti dei comuni e fonti regionali"]
    mac["Mac mini: scarica-fonti.yml"]
    imp["Importer Python su GitHub Actions"]
    nom["Nominatim OSM"]
    fs[("Firestore: events")]
    der[("Firestore: bundles, coverage, stats")]
    fsu[("Firestore: users, submissions, reports")]
    wk["Worker SvelteKit su Cloudflare Pages"]
    br["Browser"]
    auth["Firebase Auth"]
    osm["Tile OpenStreetMap"]

    fonti --> imp
    fonti --> mac
    mac -- "artifact fonti-mac" --> imp
    imp <--> nom
    imp -- "Admin SDK" --> fs
    imp -- "Admin SDK" --> der
    der -- "REST, sola lettura" --> wk
    fs -- "REST, sola lettura" --> wk
    wk -- "HTML e JSON" --> br
    wk -- "proxy /api/geocode" --> nom
    br -- "SDK: login" --> auth
    br -- "SDK: preferiti, proposte, segnalazioni" --> fsu
    br -- "SDK: area admin" --> fs
    br --> osm
```

## Importer

Codice in `tools/importer/`, guida completa in [importer.md](importer.md). Qui c'è solo il percorso dei dati.

### Dalla fonte all'evento

1. **Registro delle fonti**: `tools/importer/sources/<regione>.csv`. L'importer legge solo le righe con `stato` = `attivo` (`registry.py`, `adapters/__init__.py`).
2. **Adapter per CMS** (`adapters/`): Plone (`plone.py`), WordPress Design Comuni Italia (`wordpress.py`), HTML Design Comuni (`design_comuni_html.py`) e le fonti regionali (per esempio `ert.py`, `ticketmaster.py`). Ogni adapter restituisce dict nel modello dell'app, con `source: "scraper"` e `sourceUrl`.
3. **Normalizzazione** (`mapping.py`): categoria, prezzo, fuso `Europe/Rome`, testi puliti (`clean_texts` in `run.py`) e immagini solo https (`clean_images`).
4. **Coordinate**: quelle della fonte se cadono nella provincia. Altrimenti Nominatim con cache (`geocode.py`, `geocache.json`). In ultimo il centro del comune con `approxLocation: true` (`locate` in `run.py`).
5. **Località**: `enrich()` in `geo.py` scrive `geohash`, `city`, `citySlug`, `province` e `region`.
6. **Deduplica e id**: l'id è lo SHA-1 di `sourceUrl`, 20 caratteri (`mapping.event_id`). Due fonti con lo stesso evento (stesso titolo normalizzato, giorno e comune) diventano uno solo, e vince la fonte comunale (`collect` in `run.py`).
7. **Impronta**: `contentHash` sui campi del contenuto, esclusi quelli di `HASH_SKIP` (`mapping.py`).

```mermaid
flowchart TD
    csv["sources/regione.csv, righe attive"]
    load["load_sources: un adapter per fonte"]
    ad["Adapter: plone, wordpress-dci, design_comuni_html, regionali"]
    map["mapping.py: categoria, prezzo, date"]
    clean["clean_texts e clean_images"]
    loc["locate: coordinate della fonte o Nominatim"]
    enr["geo.enrich: geohash, city, citySlug, province, region"]
    dedup["Deduplica: titolo, giorno, comune"]
    hash["id = SHA-1 di sourceUrl, contentHash"]

    csv --> load --> ad --> map --> clean --> loc --> enr --> dedup --> hash
```

### Scrittura su Firestore

1. **Confronto**: l'importer parte dal manifest locale (`manifest.py`, `manifests/<regione>.json`, nella cache di Actions). Rilegge da Firestore solo se il manifest manca, è vecchio o non coincide con il `token` di `importState/<regione>`.
2. **Solo i cambiamenti**: `plan_writes` in `run.py` sceglie i documenti nuovi o con `contentHash` diverso. Gli eventi `manual` non si sovrascrivono mai. Se le scritture stimate superano `--max-writes` (15.000), o le letture `--max-reads` (40.000), l'import si ferma prima di scrivere gli eventi; poi i bundle che non stanno nel resto del tetto si saltano.
3. **Spariti dalla fonte**: `missingRuns` sale di uno a ogni giro senza l'evento. Al secondo giro arriva `removedAt` e il Worker lo nasconde (`visible` in `firestore.ts`).
4. **Bundle delle liste**: `bundles.write_events` aggiorna `g_<geohash4>`, `c_<citySlug>` e `sitemap`, partendo dai bundle già scritti. I job regionali scrivono anche bundle in comune (`sitemap`, celle di confine, ogni cella o città con un evento `manual` o `user`): la scrittura vale solo se il bundle non è cambiato dalla lettura, altrimenti si rilegge e si riunisce, fino a 5 tentativi (#170). Dopo il quinto il bundle si salta con un avviso nel log; se aveva rimozioni, con un errore nel log e un `::warning` in Actions, perché gli eventi tolti possono restare in lista fino alla loro fine.
5. **Copertura**: `write_coverage` scrive `coverage/<regione>` e il bundle `coverage`, con il campo `version`; il bundle, comune a tutte le regioni, segue la stessa regola dei tentativi (esauriti, si aggiorna solo `version`); lo stesso se supera 900.000 byte, con un avviso nel riepilogo di Actions. Avviene dopo la scrittura degli eventi e dei bundle delle liste.
6. **Statistiche**: `write_month_stats` scrive `stats/<regione>_<AAAA-MM>`, dopo la copertura. Né la copertura né le statistiche si scrivono con `--source`.
7. **Parti per il job `cleanup`**: con `--sitemap-out` ogni regione scrive un file con le righe della sitemap, i candidati del weekend e le righe dei bundle `c_<città>` per le pagine taglio (riprese dalla scrittura dei bundle, senza letture in più).

```mermaid
flowchart TD
    ev["Eventi raccolti e deduplicati"]
    man["Manifest locale e importState"]
    plan["plan_writes: nuovi o con hash diverso"]
    events[("events")]
    bun[("bundles: g_, c_, sitemap")]
    stats[("stats/regione_mese")]
    cov[("coverage/regione e bundles/coverage con version")]
    part["File di parte: sitemap e weekend"]

    ev --> plan
    man --> plan
    plan -- "solo i cambiati" --> events
    plan -- "righe compatte" --> bun
    ev -- "conteggi del mese" --> stats
    ev -- "comuni e conteggi" --> cov
    ev --> part
```

Le scritture avvengono in quest'ordine: `events` e bundle delle liste, copertura con `version`, statistiche. La `version` nuova esce dopo i bundle delle liste, così è visibile solo a liste complete.

### Quando e dove gira

- **Scaricamento dal Mac mini** (`.github/workflows/scarica-fonti.yml`): il job `scarica` gira sul runner self-hosted del Mac mini. Legge le fonti che il runner GitHub non raggiunge (`sources/mac-mini.txt`, `scarica.py`) e pubblica l'artifact `fonti-mac`. Non ha segreti e non accede a Firestore. Parte alle 06:45 UTC, con il cron di GitHub alle 07:30 come riserva.
- **Ricontrollo dal Mac** (`.github/workflows/recheck-sources.yml`, mercoledì 10:00 UTC): rivaluta dal Mac le fonti che il runner non raggiunge e apre una PR. Vedi [importer.md](importer.md).
- **Import** (`.github/workflows/import-events.yml`): parte alle 08:17 UTC, dopo il reset della quota Firestore. L'avvio puntuale viene dal Cron Trigger del Worker `scheduler/` (`scheduler/wrangler.toml`), che chiama `workflow_dispatch` con `auto=true`. Il cron di GitHub alle 10:17 è la riserva, e il job `guard` evita il doppio import: salta ogni avvio automatico se nel giorno d'import (08:17-08:17 UTC) c'è già un import completo, e una riserva che parte prima delle 08:17 UTC (arrivano anche di notte) salta sempre se l'import di ieri c'è, così l'import usa i dati freschi del Mac.
- Job in ordine: `guard`, `plan` (pytest e matrice delle regioni), `import` (una regione per job, 4 in parallelo, che rilegge l'artifact `fonti-mac`), `cleanup` (`cleanup.py`, riepilogo, `sitemap.py build` che scrive anche il bundle `weekend`, controllo del calo) e `avviso-calo`.

```mermaid
flowchart LR
    sch["Worker scheduler: 06:45 e 08:17 UTC"]
    gh["Cron GitHub di riserva"]
    mac["scarica-fonti.yml su Mac mini"]
    art["Artifact fonti-mac"]
    guard["guard"]
    plan["plan: pytest e matrice"]
    imp["import: una regione per job"]
    cl["cleanup: pulizia, sitemap, weekend"]
    drop["avviso-calo"]

    sch --> mac
    sch --> guard
    gh --> guard
    mac --> art
    guard --> plan --> imp
    art --> imp
    imp --> cl
    cl -- "se c'è un calo" --> drop
```

### Versione dei dati e cache

- `bundles/coverage.version` cambia a ogni giro, anche se la copertura è identica, e si scrive dopo i bundle delle liste (`write_coverage` in `bundles.py`).
- Gli import parziali con `--source` non riscrivono la copertura. Chiamano `bump_version`, che scrive solo `version`.
- Il Worker mette la versione nelle chiavi di cache delle liste (`near:<version>:…`, `city:<version>:…`, `weekend:<version>`, in `firestore.ts`). Dopo un import le liste si rileggono.
- La pagina passa la versione al browser. Il browser la aggiunge come `?v=` a `/api/events` e `/api/citta/<slug>`: l'URL cambia, quindi cambia anche la voce nella cache del bordo e in quella del browser. Il server ignora `v`.

Dettagli sul formato in [schema-dati.md](schema-dati.md#bundle-coverage-e-versione).

## Una visita

### Caricamento della pagina (SSR)

1. Il browser chiede `/?luogo=<slug>` oppure `/?nome=…&lat=…&lng=…`. Le altre pagine pubbliche sono `/citta/<slug>`, `/regione/<slug>` ed `/eventi/<titolo>-<id>`.
2. Il Worker legge la copertura (`coverage()`, cioè il bundle `coverage`) e ricava il luogo dall'URL (`placeFromParams` in `web/src/lib/places.ts`, `comuneBySlug`). Senza raggio nell'URL, se non trova eventi vicini allarga il raggio con un redirect 307.
3. `eventsAround` porta il centro sulla griglia di circa 5 km (`snapCoord` in `geo.ts`) e legge i bundle delle celle `g_*` attorno (`cellsAround` in `server/bundles.ts`). Prima del primo import, senza bundle, ricade sulle query per geohash nella collezione `events`.
4. Le letture passano da due livelli di cache: la memoria dell'isolate e la Cache API del data center (`cached` in `firestore.ts`, 3 ore per le liste). Se Firestore risponde 429 si serve l'ultima copia.
5. Nell'HTML vanno le prime 12 card già filtrate, con totale e conteggi per sezione, e la `version` dei dati (`web/src/routes/+page.server.ts`). Le pagine complete hanno `HTML_CACHE`, quelle parziali o con errori `no-store` (`web/src/lib/server/cache.ts`).

### Dopo l'idratazione

- Se l'HTML era parziale, il browser scarica la lista completa da `/api/events?lat=&lng=&r=&v=` (`load` in `web/src/routes/+page.svelte`). La pagina città fa lo stesso con `/api/citta/<slug>?v=` per «Mostra altri».
- Risposte complete: `API_CACHE` (`public, max-age=60, s-maxage=300, stale-while-revalidate=600`). Liste che possono essere parziali: `no-store` (`web/src/routes/api/events/+server.ts`, `web/src/routes/api/citta/[slug]/+server.ts`).
- Pagine taglio `/citta/<slug>/bambini|gratis|weekend` (ADR 0006): la stessa `load` e lo stesso componente della pagina città, con il filtro del taglio applicato sul server e nel browser; `noindex` sotto soglia (`web/src/lib/tagli.ts`).
- Feed iCal: `web/src/routes/citta/[slug]/calendario.ics/+server.ts` usa la stessa lista di `/citta/<slug>` e `buildCityIcs` (`web/src/lib/ics.ts`); cosa entra è in `inFeed` (ADR 0005: niente proposte degli utenti, Ticketmaster o fonti senza licenza, anche se l'evento è stato modificato dall'admin). Lista vuota e incompleta o Firestore in errore: 503.
- Filtri e vista restano nell'URL con `replaceState` (`syncUrl`), senza nuove voci nella cronologia: `quando`, `dal`/`al`, `r` e `vista=mappa`.

### Ricerca del luogo

- La barra di ricerca carica `web/src/lib/data/comuni.json` al primo uso (`comuni.svelte.ts`) e i comuni coperti da `/api/places` (`coverage.svelte.ts`).
- Gli indirizzi e le località passano da `/api/geocode`, un proxy verso Nominatim con User-Agent identificativo e al massimo 1 richiesta al secondo per isolate. L'IP dell'utente non arriva a Nominatim (`web/src/routes/api/geocode/+server.ts`).
- Cosa entra nell'URL (`placeToParams` in `places.ts`):
  - un comune coperto: solo lo slug (`luogo=`);
  - un'altra località: nome e coordinate arrotondate a 2 decimali (circa 1 km);
  - la posizione del dispositivo (`exact: true`): mai. Resta in `localStorage` (`ev:place`) e la pagina usa lo slug del comune coperto più vicino, se c'è (`choosePlace` e `locate` in `+page.svelte`).

### Lista, mappa e scheda dell'evento

- Lista (`EventList.svelte`) e mappa (`EventsMap.svelte`, Leaflet con tile OSM) usano gli stessi eventi già in memoria.
- Un clic su una card apre la scheda sovrapposta con shallow routing: `openEvent` in `web/src/lib/eventPanel.ts` chiama `pushState` con l'URL dell'evento e l'evento nello stato. `EventPanel.svelte` mostra `EventDetail.svelte` senza richieste al server. «Indietro» chiude la scheda. Decisione: [ADR 0003](adr/0003-scheda-evento-sovrapposta.md).
- Aprire `/eventi/<titolo>-<id>` direttamente fa SSR con `getEvent` (`web/src/routes/eventi/[slug]/+page.server.ts`), una lettura del documento in cache.
- Sulla mappa, il clic su un pin o un cluster apre `MapSheet.svelte`. Nel layout largo (`WIDE` in `lib/motion.ts`: da 960 px, o da 940 se alto almeno 500) è un popover ancorato al marker, altrimenti un pannello dal basso. Decisione: [ADR 0004](adr/0004-anteprima-mappa-ancorata.md).

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Worker
    participant C as Cache isolate e data center
    participant F as Firestore REST

    B->>W: GET /?luogo=modena
    W->>C: bundles/coverage
    C-->>W: copertura e version, oppure miss
    W->>F: lettura su miss
    W->>C: chiave near:version:centro:km
    C-->>W: lista, oppure miss
    W->>F: batchGet dei bundle g_ delle celle
    W-->>B: HTML con 12 card e version
    B->>W: GET /api/events?lat&lng&r&v=version
    W->>C: stessa chiave near:
    W-->>B: JSON completo con API_CACHE
    B->>B: clic su una card, pushState e scheda sovrapposta
```

## Utente con account

### Accesso

- Due metodi (`web/src/lib/auth.ts`, pagina `/accedi`): link via email (`sendSignInLinkToEmail`, poi `signInWithEmailLink`) e Google (`signInWithPopup`). L'indirizzo per completare il link resta in `localStorage` finché serve.
- L'SDK Firebase si carica solo se c'era già una sessione o se l'utente sceglie di accedere (`session.resume()` e `session.start()` in `web/src/lib/session.svelte.ts`).
- Al primo accesso `ensureProfile` crea `users/{uid}` con `name`, `city` vuota, `createdAt` e `pendingCount: 0`.

### Profilo

- `name` e `city`: modificabili dall'utente in `/account`.
- `homePlace`: la zona scelta, sincronizzata tra i dispositivi (`HomePlace` in `session.svelte.ts`). Contiene `label`, `lat`, `lng` ed eventualmente `slug` e `region`. Le coordinate sono quelle del luogo scelto: il centro del comune coperto, o una località arrotondata a 2 decimali. Con la posizione del dispositivo nel profilo va solo il comune coperto più vicino, mai le coordinate esatte (`choosePlace` in `+page.svelte`).

### Preferiti e limiti giornalieri

- Senza account i preferiti restano in `localStorage` (`ev:favorites`). Il browser li legge da `/api/events?ids=` (al massimo 25 per richiesta).
- Con l'account ogni modifica è un batch con un solo preferito (`users/{uid}/favorites/{eventId}`) più i contatori in `limits/{uid}` (`Favorites.#change` in `session.svelte.ts`). Le regole controllano: al massimo 200 preferiti e 100 modifiche per giorno UTC.
- Al login i preferiti locali si uniscono a quelli dell'account. Quelli che oggi non entrano restano in `localStorage` e si caricano nei giorni seguenti, prima gli eventi più vicini nel tempo (`web/src/lib/favLimits.ts`).
- «Elimina account e dati» (`deleteAccountAndData` in `auth.ts`): toglie proposte, preferiti e profilo, porta `limits/{uid}.favCount` a 0 ed elimina l'account. `limits/{uid}` lo toglie poi `cleanup.py`.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as Firebase Auth
    participant F as Firestore

    B->>A: sendSignInLinkToEmail
    A-->>B: email con il link
    B->>A: signInWithEmailLink
    A-->>B: utente autenticato
    B->>F: getDoc users/uid, setDoc se manca
    B->>F: getDocs favorites e getDoc limits/uid
    B->>F: batch con favorites/eventId e limits/uid
    F-->>B: ok, oppure permission-denied oltre i limiti
```

## Proposte e moderazione

1. **Invio** (`/proponi`, `submitEvent` in `web/src/lib/submissions.ts`): una transazione crea `submissions/{id}` con `status: "pending"` e porta `users/{uid}.pendingCount` a +1 (`lastSubmissionId` = id della proposta). Al massimo 5 proposte in attesa (`MAX_PENDING`). Il link alla fonte è facoltativo, solo https, e il server non lo scarica mai: lavora solo sul testo. Nel dettaglio dell'evento è un link con `rel="ugc nofollow"`.
2. **Ritiro** (`withdraw`): l'autore cancella la proposta. Se è `pending`, nello stesso batch libera il posto nel contatore.
3. **Moderazione** (`/admin/proposte`, `web/src/lib/admin.ts`):
   - `approve`: in un batch crea un documento in `events` con i campi di `EVENT_KEYS`, `source: "user"` e `sourceUrl`, senza l'autore. Imposta la proposta a `approved` con `eventId` e `reviewedAt`, e toglie uno da `pendingCount`.
   - `reject`: imposta `rejected` con `rejectReason` (3-500 caratteri) e `reviewedAt`, e toglie uno da `pendingCount`.
4. **Pubblicazione**: la pagina dell'evento è online subito. Liste e mappa leggono i bundle, quindi l'evento compare dal prossimo import (`LISTING_NOTE` in `event.ts`). Lo stesso vale per gli eventi creati o modificati dall'admin (`saveEvent`: un evento importato e toccato a mano diventa `manual`).
5. **Pulizia** (`cleanup.py`): proposte rifiutate dopo 90 giorni da `reviewedAt`, approvate dopo 30. Le `pending` non si toccano mai.

## Segnalazioni (DSA)

1. **Invio** (`ReportDialog.svelte`, `sendReport` in `web/src/lib/reports.ts`): chiunque, anche senza account, crea `reports/{AAAAMMGG_n}` (al massimo 200 al giorno: su uno slot occupato il client ne prova un altro, poi invita a scrivere via email) con `eventId`, `reason`, `text`, `email` facoltativa e `status: "open"`. Lo stesso dispositivo non segnala due volte lo stesso evento (`ev:reported` in `localStorage`: un freno leggero, non una difesa).
2. **Decisione** (`/admin/segnalazioni`, `decideReport` in `admin.ts`): l'admin decide una sola volta, sempre con una motivazione (`decision`). Con `removed` l'evento si cancella nello stesso batch, con `dismissed` resta. Decisione: [ADR 0002](adr/0002-segnalazioni-create-only.md).
3. **Pulizia**: le segnalazioni chiuse si cancellano 180 giorni dopo `decidedAt` (`cleanup.py`).

```mermaid
stateDiagram-v2
    [*] --> pending: invio con pendingCount +1
    pending --> approved: admin crea l'evento
    pending --> rejected: admin con motivo
    pending --> ritirata: l'autore la cancella
    approved --> [*]: cleanup dopo 30 giorni
    rejected --> [*]: cleanup dopo 90 giorni
    ritirata --> [*]
```

```mermaid
stateDiagram-v2
    [*] --> open: chiunque segnala
    open --> removed: admin motiva e cancella l'evento
    open --> dismissed: admin motiva e tiene l'evento
    removed --> [*]: cleanup dopo 180 giorni
    dismissed --> [*]: cleanup dopo 180 giorni
```

## Da verificare

- **Riserva dello scaricamento dal Mac mini**: il commento in testa a `scarica-fonti.yml` parla di un job `guard` che salta la riserva delle 07:30. L'import delle 08:17 non aspetta l'artifact del giorno: legge l'ultimo non scaduto prodotto su `main` (`ci_report.py mac-artifact`, dall'elenco degli artifact), anche se i run successivi non ne hanno.
- **Cache delle statistiche di `/regione`**: [importer.md](importer.md) dice «cache 5 minuti», ma `monthStats` in `firestore.ts` usa `FRESH.one` (1 ora) in memoria e nella Cache API. Va chiarito quale delle due fonti aggiornare.
- **Commenti non allineati**: il docstring di `tools/importer/bundles.py` dice «lettura pubblica» per `bundles`, mentre le regole permettono la lettura solo all'admin. Il commento di `firestore.rules` elenca solo `g_`, `c_`, `sitemap` e `coverage`, e non `weekend` né `sm_*`.
