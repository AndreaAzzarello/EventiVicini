# Schema dei dati

Le collezioni Firestore del progetto `appeventi-1e860`, i campi di ciascuna, chi scrive e chi legge. Il flusso che le produce e le usa è in [flusso-app.md](flusso-app.md). Il riassunto dei permessi è in [architettura.md](architettura.md#regole-firestore), il testo delle regole in `firebase/firestore.rules`. I termini sono quelli di [GLOSSARY.md](GLOSSARY.md).

## Chi scrive e chi legge

- **Importer** (`tools/importer/`): scrive con l'Admin SDK, che non passa dalle regole. Per questo i campi che scrive solo lui non compaiono nelle regole.
- **Worker** (`web/src/lib/server/firestore.ts`): legge via REST con un account di servizio di sola lettura, che salta le regole. Non scrive mai.
- **Browser**: usa l'SDK con le regole. Scrive profilo, preferiti, proposte e segnalazioni. L'admin gestisce anche gli eventi.
- Date e orari degli eventi sono interi in millisecondi dall'epoca. I campi `createdAt`, `reviewedAt` e `decidedAt` dei documenti scritti dal browser sono timestamp del server.

| Collezione | Id | Scrive | Legge |
|---|---|---|---|
| `events` | SHA-1 di `sourceUrl` (importer, 20 caratteri) o id automatico | importer; admin dal browser | Worker; admin |
| `submissions` | automatico | utente (crea e ritira); admin (decide) | autore; admin |
| `reports` | `AAAAMMGG_0…199` (giorno UTC) | chiunque (crea); admin (decide) | admin |
| `users/{uid}` | uid di Firebase Auth | proprietario; admin solo `pendingCount` | proprietario |
| `users/{uid}/favorites/{eventId}` | id dell'evento | proprietario | proprietario |
| `limits/{uid}` | uid | proprietario | proprietario |
| `coverage/{regione}` | slug della regione | importer | Worker (ripiego senza bundle); admin |
| `stats/{regione}_{AAAA-MM}` | regione e mese | importer | Worker; admin |
| `bundles/{nome}` | vedi sotto | importer | Worker; admin |
| `importState/{regione}` | slug della regione | importer | importer |

`importState` non ha regole dedicate: ricade nel «tutto il resto è chiuso». Lo usa solo l'importer.

## Relazioni

```mermaid
erDiagram
    USERS ||--o{ FAVORITES : "ha"
    USERS ||--o| LIMITS : "ha contatori"
    USERS ||--o{ SUBMISSIONS : "propone"
    SUBMISSIONS |o--o| EVENTS : "approvata diventa"
    EVENTS ||--o{ REPORTS : "riceve"
    EVENTS ||--o{ FAVORITES : "salvato in"

    USERS {
        string name
        string city
        map homePlace
        int pendingCount
        string lastSubmissionId
    }
    FAVORITES {
        string eventId
        int addedAt
    }
    LIMITS {
        int favCount
        int favChanges
        timestamp favAt
        string lastFavId
    }
    SUBMISSIONS {
        string ownerId
        string status
        string eventId
        string sourceUrl
    }
    EVENTS {
        string title
        string citySlug
        string geohash
        string source
        string contentHash
    }
    REPORTS {
        string eventId
        string reason
        string status
        string decision
    }
```

I legami sono per id, senza chiavi esterne: Firestore non le impone. Le regole controllano a mano solo alcuni legami: `reports.eventId` deve esistere in `events`, e una proposta approvata deve avere un `eventId` che esiste.

- **Proposta → evento**: all'approvazione `approve` (`web/src/lib/admin.ts`) crea un evento nuovo con un id automatico, non riusa quello della proposta. L'evento non porta l'autore: l'uid resta solo nella proposta.
- **Preferito → evento**: l'id del documento è l'id dell'evento. Se l'evento sparisce, il preferito resta e il browser non lo trova più.
- **Segnalazione → evento**: con `removed` l'evento si cancella nello stesso batch. La segnalazione resta fino alla pulizia.

```mermaid
erDiagram
    EVENTS ||--o{ BUNDLES : "righe compatte in"
    EVENTS }o--o| COVERAGE : "citta contate in"
    EVENTS }o--o| STATS : "contati nel mese"
    IMPORTSTATE ||--|| COVERAGE : "stessa regione"

    BUNDLES {
        string json
        string hash
        int parts
        int n
        int version
    }
    COVERAGE {
        string name
        int updatedAt
        list comuni
    }
    STATS {
        string region
        string month
        int events
        int comuni
    }
    IMPORTSTATE {
        string token
        int savedAt
    }
```

## Il tipo evento

Il tipo è `Event` in `web/src/lib/event.ts`. I campi modificabili da form sono `EventInput`, e le regole li chiamano `eventKeys()`. Lo stesso elenco è in `docs/schema/parity.json`, controllato da tre test (vedi [importer.md](importer.md#schema-evento-file-di-parità)).

### Campi comuni a eventi e proposte

| Campo | Tipo | Significato e origine |
|---|---|---|
| `title` | stringa, 1-200 | titolo. Dall'adapter, dal form o dall'admin |
| `shortDescription` | stringa, 0-1000 | descrizione breve |
| `category` | `music`, `food`, `sport`, `culture`, `kids`, `market`, `other` | `CATEGORIES`. Per gli eventi importati la sceglie `mapping.py` dal tipo o dal titolo |
| `priceType` | `free`, `low`, `premium`, `unknown` | `PRICE_TYPES`. Per gli importati dal testo della fonte. `unknown` rimanda al sito del venditore |
| `startTime`, `endTime` | intero, ms | inizio e fine, con `endTime >= startTime`. Per le fonti, in fuso `Europe/Rome` |
| `venueName` | stringa, 0-200 | nome del luogo |
| `address` | stringa, 1-300 | indirizzo |
| `lat`, `lng` | numeri | coordinate. Da fonte, Nominatim o centro del comune; mai `0, 0` |
| `imageUrl` | stringa, vuota o link `http(s)` fino a 500 | per gli importati solo https (`clean_images`). `safeImageUrl` lo riporta a https in lettura |
| `ticketUrl` | stringa, vuota o link `http(s)` | link d'acquisto. Per Ticketmaster lo porta l'adapter, o l'evento comunale che lo prende dalla deduplica |
| `tags` | lista, al massimo 10 di 1-30 caratteri | i tag che la webapp usa sono `kids`, `family` (bambini), `offsale` (biglietti fuori vendita), `mostra` |
| `geohash` | stringa, 5-12 | geohash della posizione, precisione 10 per gli importati. Serve a celle e query |
| `city`, `citySlug` | stringa, 1-80 | comune e suo slug (`slugify`, uguale in Python e TypeScript) |
| `province` | stringa, 0-4 | sigla, per esempio `MO` |
| `region` | stringa, 0-40 | regione |

### Campi solo degli eventi

| Campo | Tipo | Significato e origine |
|---|---|---|
| `source` | `manual`, `scraper`, `user` | obbligatorio. `scraper` dall'importer, `user` da una proposta approvata, `manual` dall'admin. Un evento importato toccato dall'admin diventa `manual` e l'importer non lo sovrascrive più |
| `sourceUrl` | link `http(s)` | pagina dell'evento sulla fonte. Per `user`, il link facoltativo della proposta (solo https). Per gli importati è la chiave dell'id |
| `approxLocation` | booleano | `true`: posizione approssimata al centro del comune. La webapp scrive «Luogo da confermare» |
| `locality` | stringa, 0-80 | frazione, solo da mostrare. `city` resta il comune |
| `cityAlt` | stringa, 0-80 | nome nell'altra lingua dei comuni bilingui (Bozen, Aoste) |
| `longRunning` | booleano | dura più di 14 giorni (`LONG_RUNNING_DAYS`). `fromData` lo ricalcola dalle date |
| `createdAt`, `updatedAt` | intero, ms | scritti dall'importer e da `saveEvent`. `createdAt` si conserva negli aggiornamenti |
| `infoUrl` | testo, link http(s), max 500 | sito dell'organizzatore (#74), scritto solo dall'adapter Open Data Hub da `ContactInfos.Url` (it, de, en). Assente, mai vuoto, se la fonte non lo dà: così il `contentHash` degli altri eventi non cambia. Regole: `optUrl`, come `ticketUrl`. `fromData` lo filtra con `safeUrl`, la scheda evento lo mostra come «Sito dell'organizzatore» (link in uscita, `rel="noopener noreferrer nofollow"`), `saveEvent` lo conserva. Nei bundle sta in `FIELDS` prima di `source` e `sourceUrl` |

### Campi scritti solo dall'importer

Non passano dalle regole (Admin SDK).

| Campo | Significato |
|---|---|
| `contentHash` | impronta dei campi del contenuto. Se non cambia, il documento non si riscrive. Sono esclusi `id`, `createdAt`, `updatedAt`, `contentHash`, `missingRuns`, `removedAt` e `importRegion` (`HASH_SKIP` in `mapping.py`) |
| `importRegion` | slug della regione del registro che ha prodotto l'evento |
| `missingRuns` | quanti giri consecutivi l'evento non è comparso nella fonte |
| `removedAt` | ms. Al secondo giro senza l'evento: il Worker lo nasconde (`visible` in `firestore.ts`), `cleanup.py` lo cancella dopo 30 giorni |
| `imageMiniUrl`, `imagePreviewUrl` | scale Plone con l'hash nell'URL, solo per le miniature. `saveEvent` non le riscrive |

Le regole ammettono per `events` esattamente `eventKeys()` più `source`, `sourceUrl`, `approxLocation`, `locality`, `cityAlt`, `longRunning`, `createdAt`, `updatedAt`, `contentHash`, `importRegion`, `missingRuns`, `removedAt` e `infoUrl`. `imageMiniUrl` e `imagePreviewUrl` non ci sono: un `setDoc` dal browser che li includesse verrebbe respinto, ma `saveEvent` non li scrive mai.

`fromData` (`event.ts`) applica i default in lettura: categoria `other`, prezzo `unknown`, `source` `manual`. Ignora i campi interni, come il vecchio `submittedBy`.

### Id e URL

- Importati: `event_id(sourceUrl)` in `mapping.py`, SHA-1 di `sourceUrl` ridotto a 20 caratteri. Lo stesso evento riletto aggiorna lo stesso documento.
- Admin e approvazioni: id automatico di Firestore.
- Pagina dell'evento: `/eventi/<titolo-slug>-<id>` (`eventPath`). L'id sta dopo l'ultimo trattino (`idFromSlug`). Gli id sono ammessi se corrispondono a `[A-Za-z0-9_]{1,64}`.

### La fonte mostrata nel dettaglio

La fonte non è un campo: `eventSource(e)` in `event.ts` la ricava da `source` e `sourceUrl`. La licenza non è un campo dell'evento. Si ricava dall'host di `sourceUrl` con una tabella generata, `web/src/lib/data/fonti-licenze.ts`. La produce `tools/importer/build_source_licenses.py` dai CSV del registro, solo per le fonti con `stato` = `attivo` e licenza `CC-BY-4.0` o `CC-BY-3.0`. I test `fonti-licenze.test.ts` e `test_source_licenses.py` falliscono se la tabella è rimasta indietro.

```mermaid
flowchart TD
    s{"source"}
    u["user con link: host del link, nota, rel ugc"]
    un["user senza link: testo Segnalato da un utente"]
    nu["senza sourceUrl: Redazione di Eventi Vicini"]
    h{"host di sourceUrl"}
    tm["Ticketmaster, senza licenza"]
    reg["Fonti regionali: nome della fonte e licenza fissa"]
    com["host comune.nome.…: Comune di Nome"]
    alt["altro host: il nome è l'host"]
    lic{"host nella tabella delle licenze?"}
    cc["con licenza CC BY e link"]
    nolic["senza licenza: mai una supposta"]

    s -- "user" --> u
    s -- "user" --> un
    s -- "manual o scraper, senza sourceUrl" --> nu
    s -- "manual o scraper, con sourceUrl" --> h
    h --> tm
    h --> reg
    h --> com
    h --> alt
    com --> lic
    alt --> lic
    lic -- "si" --> cc
    lic -- "no" --> nolic
```

Le fonti regionali con nome e licenza fissi in `eventSource` sono Open Data Hub Alto Adige (CC0), Emilia Romagna Turismo, Calabria Straordinaria e Comune di Firenze (CC BY 4.0). Per i `user` il diagramma mostra i due casi, con e senza link (`normalizeLink`); `eventSource` non guarda `sourceUrl` per gli eventi `manual` e `scraper` senza link. Tutti gli altri host, con nome «Comune di X» o con il nome dell'host, passano dalla tabella.

## Altre collezioni

### `submissions`

| Campo | Tipo | Note |
|---|---|---|
| campi comuni | come sopra | tutti obbligatori, con gli stessi limiti degli eventi |
| `sourceUrl` | stringa, vuota o link https | facoltativo, fino a 500 |
| `ownerId` | stringa | uguale all'uid di chi scrive |
| `status` | `pending`, `approved`, `rejected` | alla creazione solo `pending` |
| `createdAt` | timestamp | deve essere il tempo del server |
| `rejectReason` | stringa, 3-500 | solo se rifiutata |
| `reviewedAt` | timestamp | all'approvazione o al rifiuto |
| `eventId` | stringa | solo se approvata: l'evento creato, che deve esistere nello stesso batch |

### `reports`

L'id è `AAAAMMGG_n` con `n` da 0 a 199 (giorno UTC): un id usato non si riscrive, quindi al massimo 200 segnalazioni al giorno.

| Campo | Tipo | Note |
|---|---|---|
| `eventId` | stringa | evento esistente al momento dell'invio |
| `reason` | `illegal`, `misleading`, `personal`, `other` | elenco chiuso |
| `text` | stringa, 10-1000 | spiegazione motivata (DSA, art. 16) |
| `email` | stringa, vuota o email valida | facoltativa |
| `status` | `open`, `removed`, `dismissed` | alla creazione solo `open` |
| `createdAt` | timestamp | tempo del server |
| `decision` | stringa, 3-500 | motivazione, obbligatoria alla decisione |
| `decidedAt` | timestamp | alla decisione |

### `users/{uid}`

| Campo | Tipo | Note |
|---|---|---|
| `name` | stringa, 0-80 | nome visualizzato |
| `city` | stringa, 0-80 | modificabile in `/account` |
| `homePlace` | mappa | zona scelta: `label` (1-80), `lat`, `lng`, e facoltativi `slug` e `region`. Mai la posizione esatta del dispositivo |
| `createdAt` | timestamp | tempo del server |
| `pendingCount` | intero, 0-5 | proposte in attesa. Cambia nello stesso batch della proposta |
| `lastSubmissionId` | stringa | l'unica proposta del batch che cambia il contatore |

`users/{uid}/favorites/{eventId}` ha un solo campo, `addedAt` (ms, non nel futuro oltre un giorno). Un preferito si crea o si toglie, non si aggiorna.

### `limits/{uid}`

Contatori dei preferiti, separati dal profilo perché cancellare e ricreare il profilo non li azzeri (vedi i commenti in `firestore.rules`).

| Campo | Tipo | Note |
|---|---|---|
| `favCount` | intero | preferiti in `favorites`. Massimo 200 |
| `favChanges` | intero | modifiche del giorno UTC di `favAt`. Massimo 100 |
| `favAt` | timestamp | ultima modifica |
| `lastFavId` | stringa | l'unico preferito del batch, per il confronto tra le regole |

Chi è nato prima di `limits` ha i contatori nel profilo: valgono finché `limits/{uid}` non esiste.

### `coverage/{regione}`

Scritto da `coverage_doc` in `tools/importer/run.py`.

| Campo | Tipo | Note |
|---|---|---|
| `name` | stringa | nome della regione |
| `updatedAt` | intero, ms | ora dell'import |
| `comuni` | lista | per comune: `name`, `slug`, `province`, `lat`, `lng` (4 decimali), `events` e, se bilingue, `alt` |

Contiene i comuni delle fonti attive e le città con eventi di oggi, anche senza fonte comunale. Se una fonte non risponde restano i dati di ieri. La webapp legge normalmente il bundle `coverage`, che raccoglie tutte le regioni, e ricade su questi documenti solo se il bundle non esiste.

### `stats/{regione}_{AAAA-MM}`

Scritto da `month_stats_doc` in `run.py`, una scrittura al giorno per regione.

| Campo | Tipo | Note |
|---|---|---|
| `region`, `name`, `month` | stringhe | slug, nome e mese (`2026-12`, ora di Roma) |
| `events` | intero | eventi attivi nel mese, uniti agli id già contati nei giorni scorsi |
| `comuni` | intero | comuni con almeno un evento |
| `upcoming` | intero | eventi in corso o futuri entro l'orizzonte, fotografia di oggi |
| `cities` | lista | le prime 10 città: `slug`, `name`, `n` |
| `names`, `ids` | mappe | slug → nome, e slug → id degli eventi contati. Il Worker non li legge (maschera sui campi) |
| `updatedAt` | intero, ms | |

### `importState/{regione}`

Documento `{token, savedAt}` (`tools/importer/manifest.py`). L'importer scrive un segnaposto prima dell'import e un token nuovo dopo. Se il token del manifest locale non coincide, l'import rilegge tutto da Firestore.

## Regole di sicurezza in sintesi

Il testo è in `firebase/firestore.rules`, i motivi in [architettura.md](architettura.md#regole-firestore). Qui solo chi può cosa.

| Collezione | Lettura | Scrittura |
|---|---|---|
| `events` | admin | admin, con campi, tipi e limiti validati |
| `submissions` | admin e autore | l'utente crea come `pending` (con `pendingCount` +1, massimo 5) e ritira. L'admin decide una volta sola |
| `reports` | admin | chiunque crea come `open`. L'admin decide una volta sola, con motivazione, e cancella solo le già decise |
| `users/{uid}` | proprietario | proprietario su pochi campi. L'admin solo `pendingCount` −1 |
| `users/{uid}/favorites` | proprietario | crea o toglie, con i contatori di `limits` nello stesso batch |
| `limits/{uid}` | proprietario | proprietario, con tetto 200 e 100 modifiche al giorno. Non si cancella |
| `coverage`, `stats`, `bundles` | admin | nessun client |
| tutto il resto | nessuno | nessuno |

L'admin è l'email fissa di `isAdmin()`, con email verificata, ripetuta in `web/src/lib/config.ts` (`ADMIN_EMAIL`).

Limiti noti:

- La lettura pubblica degli eventi non esiste: la fa solo il Worker con l'account di servizio. Senza il segreto `FIREBASE_READER_SA` prova con la chiave web, che le regole rifiutano (403) (vedi [architettura.md](architettura.md#variabili-dambiente)).
- Le segnalazioni sono aperte a chiunque: contro gli abusi ci sono la validazione delle regole, il freno nel browser (`ev:reported`) e App Check con Cloudflare Turnstile, con enforcement su Firestore dal 10 novembre 2026 secondo [sicurezza-prossimi-passi.md](sicurezza-prossimi-passi.md). Lo stato attuale dell'enforcement va riletto nella console Firebase.
- I campi che scrive l'importer (`contentHash`, `missingRuns`, `removedAt`, `imageMiniUrl`…) non sono validati dalle regole, perché l'Admin SDK le salta: il controllo è nel codice dell'importer.
- I legami tra documenti (`eventId`, `ownerId`) sono controllati dalle regole solo in alcuni punti (vedi «Relazioni»).
- Il commento in testa a `firestore.rules` rimanda al README per il modello dati, ma la sezione ora è in `docs/architettura.md`.

## Bundle, coverage e versione

I bundle sono liste di eventi già pronte. Il Worker legge un documento per cella o città invece di una query. Li scrivono `tools/importer/bundles.py` e, nel job `cleanup`, `weekend.py` e `sitemap.py`; `web/src/lib/server/bundles.ts` li interpreta. `FIELDS` deve essere identico nei due file (lo controlla `tests/test_bundles.py`).

### Nomi

| Nome | Contenuto | Usato da |
|---|---|---|
| `g_<geohash4>` | eventi non finiti di una cella di circa 28×19-20 km alle latitudini italiane | home, mappa, `/api/events` |
| `c_<citySlug>` | eventi non finiti di una città | `/citta/<slug>`, `/api/citta/<slug>` |
| `sitemap` | i 500 eventi che finiscono prima | `upcomingEvents` (`/sitemap.xml`, solo se manca `sm_index`) |
| `weekend` | candidati di «Questo weekend» | home senza luogo |
| `coverage` | copertura di tutte le regioni, più `version` | home, città, regione, ricerca del luogo, `/api/events` (per raggio), `/api/citta`, `/api/places`, `/sitemap.xml` senza `sm_index` |
| `sm_index`, `sm_luoghi`, `sm_eventi_<n>` | pagine della sitemap in XML con il segnaposto `{{BASE}}`; `sm_luoghi` comprende le pagine taglio indicizzabili | `/sitemap.xml` e le sue pagine |

### Formato

- I bundle scritti da `write_bucket` (`g_`, `c_`, `sitemap`, `coverage`, `weekend`) sono `{json, hash, parts, n, updatedAt}`. `json` è un testo JSON. Nei bundle degli eventi è una lista di righe, ognuna con i valori di `FIELDS` nell'ordine: `id`, `title`, `startTime`, `endTime`, `category`, `priceType`, `venueName`, `address`, `locality`, `city`, `citySlug`, `cityAlt`, `province`, `region`, `lat`, `lng`, `imageUrl`, `tags`, `longRunning`, `approxLocation`, `imageMiniUrl`, `imagePreviewUrl`, `infoUrl`, `source`, `sourceUrl`, `ticketUrl`. Le pagine della sitemap (`sitemap.py`) hanno gli stessi campi del documento, con `parts` 1 e `n` il numero di `<loc>`; `json` contiene l'XML.
- I nuovi campi si aggiungono in coda: le righe già scritte sono più corte e il Worker le legge lo stesso, con i campi vuoti (`rowToEvent`).
- `tags` contiene solo `kids`, `family`, `offsale` e `mostra` (`WEB_TAGS` in `bundles.py`): gli altri tag stanno solo nel documento in `events`.
- Link mancanti: con `source` vuoto o riga corta (scritta prima di `source`) il Worker segna `sourceUnknown` e il pannello mostra «vedi pagina completa». Con `sourceUrl` vuoto o scartato (non `http(s)`) si legge «Redazione di Eventi Vicini», o «Segnalato da un utente e approvato dalla redazione» per `source` `user`, senza link; per `user` il link deve essere `https`. Senza `infoUrl` manca il sito dell'organizzatore. Il bundle porta `ticketUrl` (ultima colonna) e i tag `offsale` e `mostra` (badge «Mostra» sugli eventi lunghi), quindi la scheda sovrapposta, che usa la riga della lista, mostra il pulsante dei biglietti o «Biglietti non in vendita»; le righe scritte prima non li hanno fino al primo import che riscrive il bundle. La descrizione non è nel bundle: si legge nella pagina dell'evento, che usa il documento in `events`.
- Oltre 700.000 byte di JSON il bundle continua in `<nome>~1`, `<nome>~2` e così via. La testa dichiara `parts`. Il Worker concatena le parti e, se ne manca una, marca la lista come incompleta e non la memorizza.
- `hash` è lo SHA-1 troncato del contenuto: un bundle si riscrive solo se l'hash cambia.
- Ordine di scrittura di un bundle: prima le parti `~k`, poi la testa, per ultime le cancellazioni delle parti in più. Chi legge la testa trova sempre le sue parti. Per `g_`, `c_`, `sitemap` e `coverage` la testa si scrive solo se il suo `update_time` è ancora quello letto (o se è ancora assente), nello stesso commit delle parti: due job insieme non si sovrascrivono (#170). `weekend` e `sm_*` non hanno questa condizione: li scrive il solo job `cleanup`.
- Il bundle `coverage` ha in più `version`: i millisecondi dell'ultimo giro. `updatedAt` cambia solo quando cambia il contenuto, mentre `version` cambia a ogni giro, anche con la copertura identica (in quel caso `bump_version` scrive solo `version`). Il suo `json` è la lista delle regioni con `slug`, `name` e `comuni`. Sopra 900.000 byte il contenuto non si scrive (#173): resta la copertura precedente, ma `version` si aggiorna lo stesso, così le liste si rileggono; ricerca dei luoghi e pagine regione restano quelle di prima per le regioni il cui aggiornamento porterebbe il bundle oltre il limite (ogni job unisce la sua al bundle già scritto). Il riepilogo di Actions mostra la dimensione e avvisa da metà del limite ([importer.md](importer.md#metriche-di-copertura)). La webapp usa i documenti `coverage/{regione}` solo se il bundle non è mai esistito.
- Un evento è nel bundle `g_` della cella dei primi 4 caratteri del suo `geohash` e nel bundle `c_` del suo `citySlug`. Un evento che cambia cella resta anche nella vecchia fino alla fine (la webapp deduplica per id).

### Come la versione invalida la cache

```mermaid
flowchart LR
    imp["Fine di un import"]
    ver["bundles/coverage: version = ora dell'import"]
    key["Worker: chiavi near:version e city:version"]
    page["Pagina HTML con la version"]
    api["Browser: /api/events e /api/citta con v=version"]
    edge["Cache del bordo e del browser: URL nuovo, voce nuova"]

    imp --> ver --> key
    ver --> page --> api --> edge
```

- La versione si scrive dopo i bundle delle liste (le statistiche vengono ancora dopo), quindi una versione nuova è visibile solo a liste complete.
- Un import parziale con `--source` non scrive la copertura: `bump_version` scrive solo `version` con un merge.
- Le liste incomplete (parte mancante, query fallita, lista vuota dove la copertura dice che ci sono eventi) non entrano in nessuna cache e escono con `no-store`.
- Resta il tempo massimo di 3 ore per le liste (`FRESH.list`), che copre le modifiche fatte dall'admin fuori dall'import.
- Il codice è in `web/src/lib/server/firestore.ts` (`coverageBundle`, `cached`) e `tools/importer/bundles.py` (`write_coverage`, `bump_version`). Introdotta con la PR #103.

## Da verificare

- **`users.city`**: il profilo nasce con `city` vuota e `web/src/routes/account/+page.svelte` la salva (`city.trim().slice(0, 80)`). Non ho trovato dove la webapp la usi dopo.
- **Segnaposto di `importState`**: i campi `{token, savedAt}` vengono dal commento di `manifest.py`. Non ho letto come il segnaposto sia fatto.
- **`stats` e l'admin**: `listStats` in `admin.ts` interroga `where('month', 'in', …)` dal browser. Le regole danno la lettura all'admin, ma non ho verificato che serva un indice.
- **Comune per `eventSource`**: il nome «Comune di X» si ricava dall'host con `comune\.([a-z-]+)\.`. Per gli altri host (`example.it`) si mostra l'host. Non ho verificato quanti host attivi ricadano nel secondo caso.
