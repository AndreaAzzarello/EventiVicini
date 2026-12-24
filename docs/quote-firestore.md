# Quote e letture Firestore

Quote del piano Spark al giorno: 50.000 letture, 20.000 scritture, 20.000 cancellazioni, 1 GB.

### Misure sull'emulatore (`npm run test:reads`, dati di seed)

A freddo (cache vuota). «Reali» = massimo con dati veri (somma dei `limit` delle query). Il test fallisce se una rotta supera il suo budget. Gira in CI a ogni PR e a ogni push su `main` (job `reads` di `.github/workflows/ci.yml`, #135); è obbligatorio per il merge (ruleset di `main`). Se diventa rosso si corregge la rotta: il limite si alza solo con un motivo scritto accanto.

Colonne «dopo (bundle)» e «richieste» rimisurate il 2026-12-22. Non rimisurati: la colonna «prima (query)» (2026-10-29 o precedente, testo già nel README al commit 8c8beb3) e `/sitemap.xml` con `bundles/sm_index`, ricavato dal codice perché il seed non lo crea.

| rotta | prima (query): seed / reali al massimo | dopo (bundle): letture | richieste |
|---|---|---|---|
| `/` senza luogo | 4 / 4 | 2 (copertura + weekend) | 2 |
| `/?luogo=modena` (25 km) | 11 / 504 | 11 (1 copertura + 10 celle) | 2 |
| `/?luogo=bologna&r=100` | 20 / 1.504 | 84 (celle) | 2 |
| `/?luogo=sconosciuto` | 6 / 124 | 3 (copertura + città + weekend) | 3 |
| `/api/events` (stessa chiave della home) | 7 / 500 | 11 | 2 |
| `/api/places` | 4 / 4 | 1 | 1 |
| `/citta/modena` | 4 / 201 | 2 (copertura + città) | 2 |
| `/citta/modena/bambini`, `/gratis`, `/weekend` | - | 2 (stessa voce di cache di `/citta/modena`: dopo la pagina, 0) | 2 |
| `/citta/modena/calendario.ics` | - | 2 (stessa voce di cache di `/citta/modena`: dopo la pagina, 0) | 2 |
| `/regione/emilia-romagna` | 3 / 3 | 3 | 2 |
| `/eventi/[slug]` | 1 / 1 | 1 | 1 |
| `/sitemap.xml` | 14 / 504 | 1 con `bundles/sm_index`, 3 senza | 1 o 3 |
| ripetizione, o stessa cella ~5 km | 0 | 0 | 0 |

Con i bundle le letture non dipendono più dal numero di eventi ma dalle celle (28×19 km) che toccano il cerchio: la home a 25 km ne legge 9-10 (più la copertura), 50 km circa 25, 100 km circa 85. Quest'ultima è l'unico caso lontano da «≤ 10»: costa una volta ogni 3 ore per punto della griglia, poi zero. Una cella con molti eventi si divide in più documenti (700 KB l'uno) e conta una lettura per documento.

**Bundle** (`tools/importer/bundles.py`, collezione `bundles`): a fine import l'importer scrive `g_<geohash4>` (celle), `c_<città>`, `sitemap` (i 500 eventi che finiscono prima) e `coverage` (tutte le regioni); il job `cleanup` scrive `sm_*` (XML della sitemap) e `weekend` (sotto). Le righe degli eventi contengono i campi di card, mappa e fonte (`infoUrl`, `source`, `sourceUrl`, `ticketUrl`; dei tag solo `kids`, `family`, `offsale` e `mostra`), non la descrizione. I bundle `g_`, `c_`, `sitemap` e `coverage` ripartono da quello già scritto (un import parziale non cancella le altre regioni) e si riscrivono solo se l'hash cambia. Se un altro job li ha cambiati nel frattempo si rileggono solo quelli in conflitto (una lettura per documento, al massimo 4 riletture per bundle); senza conflitti nessuna lettura o scrittura in più (#170). `rimuovi_fonte.py` rilegge una volta anche un bundle a più parti non integro, prima di dichiararlo rotto. La webapp li usa se esiste `bundles/coverage`; finché manca ripiega sulle query come prima. «Questo weekend» della home (#22): `bundles/weekend` (finestra ven 18:00 – dom 23:59 in ora italiana, fino a 2 eventi per città, 60 per regione, 200 in tutto, per finestra (la domenica sono due), uniti dalle parti `sitemap-<regione>.json`, nessuna scrittura concorrente). La home senza luogo lo legge con la stessa cache a 3 ore e la chiave `weekend:<version>`: 1 lettura per versione o per 3 ore, nessuna in più per le altre pagine. Scrittura: al più 1 al giorno, solo se l'hash cambia. Bundle assente (prima del primo import) = nessuna fascia. Limiti: gli eventi creati o approvati dall'admin entrano al prossimo import (al massimo 24 ore); la ricerca testuale non vede la descrizione degli eventi; un evento che cambia cella resta anche in quella vecchia fino alla fine.

**Scritture dei bundle, tutta Italia (stima, non misurata).** Circa 650 celle con eventi e fino a 3.000 città: nel giorno peggiore (tutti i bundle cambiano) 650-800 + 3.000 ≈ 3.800 scritture, più `sitemap` (se cambia) e `coverage`, che ogni job regionale aggiorna (almeno la `version`); in un giorno tipico solo i bundle con eventi nuovi o scaduti, 1.000-2.000. L'importer le conta nel tetto `--max-writes` (eventi inclusi; 15.000 di default, nel workflow ogni job regionale riceve `15.000 × (eventi + 150) / somma`, con gli eventi dell'ultimo import, quindi la somma dei tetti non supera 15.000 (#172); coperture, statistiche, `sm_*` e `weekend` restano fuori, meno di 100 al giorno) e, se non bastano, salta i bundle che non ci stanno (prima passano quelli con rimozioni, poi `sitemap`, celle, città). Documenti totali circa 4.000; peso circa 300 byte per evento e 12 MB per 40.000 eventi attivi: stima precedente all'aggiunta di `imageMiniUrl`, `imagePreviewUrl`, `infoUrl`, `source` e `sourceUrl`, e ogni evento sta sia in un `g_` sia in un `c_`.

**Regione oltre il tetto di scritture (#172).** Se la stima degli eventi supera il tetto del job, l'import della regione esce con 2 senza scrivere, con un `::error` che la nomina; se a non starci sono solo i bundle, si saltano con un `::warning`. Può ripetersi ai prossimi import, perché le dimensioni per regione si aggiornano solo a import riuscito. Si sblocca, dopo aver controllato la causa e le letture e scritture già fatte oggi (riepilogo dell'ultimo run), con un lancio manuale del workflow con `regione=<slug>`: un solo job ha tutto il budget di 15.000. Vale anche per una regione nuova e per la cache delle dimensioni persa (parti uguali, 750 con 20 regioni).

**Letture dei bundle e tetto `--max-reads` (#171).** Ogni bundle toccato costa una lettura, anche se invariato: nei run 51284681566 (23/12/2026) e 51008796943 (22/12) sono state 1.302 su 2.292 e 1.323 su 2.682 del riepilogo (circa metà), senza parti `~k` né riletture. Il tetto del job li comprende: quelli che non ci stanno non si leggono né si scrivono (prima chi ha rimozioni, poi `sitemap`, celle, città), senza far fallire l'import; con rimozioni c'è un `::warning` per nome. Le parti `~k` si contano ma non si troncano. La copertura (`write_coverage`, 1-5 letture) e le statistiche mensili si contano ma non si limitano. Nel workflow il minimo per regione è `eventi × 2,5 + 50` (`ci_report.read_floor`): in riconciliazione servono circa 1,95 letture per evento più i bundle. Se la somma dei minimi supera 40.000 (oltre circa 15.600 eventi; oggi 4.780) si torna alla sola proporzione in fonti. Se il manifest non rispecchia Firestore il secondo giro riparte con il tetto intero.

**Cache a due livelli** (`lib/server/firestore.ts`): memoria dell'isolate e Cache API di Cloudflare (per data center, vale anche tra isolate e deploy). Liste 3 ore, evento/copertura 1 ora, sitemap 12 ore. Le chiavi delle liste portano la `version` di `bundles/coverage` (scritta dall'importer a ogni giro dopo i bundle delle liste; seguono le statistiche): dopo un import le liste si rileggono comunque, e il TTL protegge solo da modifiche fuori import. **Mai in cache liste incomplete** (parte `~k` di un bundle mancante, query longRunning fallita, lista vuota mentre la copertura dice che lì ci sono eventi): né memo né Cache API, risposta `no-store`. Una cella senza bundle è normale (nessun evento) e si memorizza. Scaduta la freschezza si rilegge; se Firestore risponde 429 (quota esaurita) o è giù si serve l'ultima copia (fino a 2 giorni) e per 10 minuti non lo si richiama. Home e `/api/events` interrogano lo stesso punto della griglia di ~5 km, quindi condividono la chiave. Le pagine HTML restano a 5 minuti all'edge (vedi il punto 7 del deploy): costano zero letture perché i dati sono già in cache.

Limite noto: la Cache API è per data center, non globale. Rischio non verificato: il tempo di CPU del Worker (10 ms nel piano gratuito) per leggere in JSON le celle più dense di Roma e Milano.

### Import a regime (dry-run di Emilia-Romagna, Lombardia, Veneto, Toscana)

Valori del 2026-10-27 (commit 9a0009b), precedenti a bundle e manifest: eventi dal dry-run; letture e scritture ricavate dal conteggio, perché il dry-run non legge né scrive Firestore.

| regione | comuni attivi | eventi | 1° import: letture / scritture | 2° giorno: letture / scritture |
|---|---|---|---|---|
| Emilia-Romagna | 66 | 505 | 506 / 506 | 506 / 1 |
| Lombardia | 255 | 1.405 | 1.406 / 1.406 | 1.407 / 1 |
| Veneto | 157 | 738 | 739 / 739 | 739 / 1 |
| Toscana | 54 | 220 | 221 / 221 | 221 / 1 |
| **Totale** | **532** | **2.868** | **2.872 / 2.872** | **2.873 / 4** |

Oggi il confronto parte dal manifest locale: tutti gli eventi della regione si rileggono solo in riconciliazione (un giorno fisso della settimana, o manifest assente, vecchio o non coerente). Un giorno normale legge `importState`, `stats`, `bundles/coverage`, gli eventi manuali, gli id non trovati nel manifest e tutti i bundle toccati dagli eventi raccolti, anche invariati. Le scritture minime sono `coverage/{regione}`, `bundles/coverage` e `stats`, più 2 su `importState` quando qualcosa cambia o a ogni riconciliazione; in più gli eventi nuovi o modificati (stima: 7% al giorno, `TURNOVER` in `ci_report.py`) e i bundle cambiati. Prima dei bundle la stima era sotto il 10% della quota di letture e sotto il 5% di scritture e cancellazioni, pulizia compresa: non rimisurata. Il primo import di una regione grande va fatto a tappe (vedi `FINAL_REPORT.md`).

### Stima dalle formule (traffico)

Stima ricavata dal codice (`web/src/lib/server/firestore.ts`, `cache.ts`, `geo.ts`, `api/events`).

Le formule di questa parte valgono per il ripiego sulle query, cioè finché manca `bundles/coverage`; con i bundle vale il conto per celle più sotto.

**Come si legge una ricerca per raggio.** `eventsNear(centro, km)` chiama `radiusBounds`, che usa `geohashQueryBounds` di `geofire-common`. Questa funzione genera 9 punti (centro, quattro lati, quattro angoli) e li trasforma in intervalli di geohash, poi rimuove i duplicati. Per ogni intervallo le query sono due, quindi da 2 a 18: entrambe con `where geohash in [inizio, fine]` e `endTime >= ora`, una limitata a `PER_CELL_LIMIT = 150` documenti e una ai soli eventi `longRunning` (limite 100).

**Formula per una cache miss:**

```
letture_miss(eventsNear) = somma su Q query di max(1, documenti_restituiti)
                         ~= eventi futuri nei riquadri di geohash  (+ 1 per ogni query vuota)
```

Dove `Q` è il numero di query (da 2 a 18, due per intervallo dopo deduplica). Il `max(1, …)` segue l'ipotesi del codice: una query vuota costa comunque una lettura.

**Cache.** Più livelli:

- **Memoria dell'isolate e Cache API** (per data center): liste 3 ore, evento e copertura 1 ora, sitemap 12 ore. Chiavi: `near:version:lat,lng,km` (home e `/api/events`), `city:version:slug:limit`, `weekend:version`, `upcoming:n`, `event:id`. In memoria al massimo circa 300 voci, via la più vecchia.
- **Cache HTTP delle pagine**: `public, max-age=60, s-maxage=300, stale-while-revalidate=60` (`HTML_CACHE`) su home, città, regione ed evento.
- **Cache HTTP del feed `/citta/<slug>/calendario.ics`**: `public, max-age=3600, s-maxage=3600` (l'URL è fisso, senza `v`); `no-store` se la lista è incompleta.
- **Cache HTTP di `/api/events`**: `max-age=60, s-maxage=300, stale-while-revalidate=600` (`no-store` se la lista è incompleta; gli errori sono 5xx e non si memorizzano). Il browser aggiunge `v=<version dei dati>` all'URL, così bordo e browser cambiano voce a ogni import e il conteggio dell'HTML coincide con la lista. Le coordinate sono arrotondate a 0,05° (circa 5 km), quindi molti utenti condividono la stessa chiave.
- **Cache HTTP di `/api/citta/<slug>` e di `/citta/<slug>`**: come `/api/events` (`API_CACHE` e `HTML_CACHE`, `no-store` se la lista è incompleta). La pagina porta la `version` dei dati e «Mostra altri» chiede `/api/citta/<slug>?v=<version>`. Un import con `--source` riscrive i bundle delle liste e aggiorna solo `version` su `bundles/coverage` (1 scrittura), così la webapp non serve la lista vecchia fino a 3 ore.

**Visita con cache hit: 0 letture.** Entro la freschezza della voce non si legge Firestore. Lo stesso vale per la cache HTTP dell'edge, se Cloudflare la applica alle risposte SSR (da verificare in produzione).

**Visita con cache miss.** Con i bundle una lista per raggio costa una lettura per cella (più le eventuali parti), una città una lettura, il dettaglio di un evento una lettura per id (`getEvent`).

**Ordine di grandezza.** Vedi il conto per chiavi attive in fondo. Il costo scala con le chiavi attive per finestra, non con le visite; i limiti più probabili sono le quote Cloudflare (richieste e CPU del piano gratuito, da verificare nella documentazione).

**Incertezze:**

- Il numero di eventi nei riquadri non è misurato: dipende dai dati importati.
- Il numero di intervalli dopo deduplica (da 1 a 9) non è misurato.
- Non è verificato se Firestore addebita una lettura per query vuota (il codice lo assume).
- Non è verificato il comportamento della cache HTTP dell'edge di Cloudflare per le risposte SSR.
- Il ciclo di vita degli isolate (quanto restano caldi) è deciso da Cloudflare.
- Per misurare davvero: usare la console Firebase (uso delle letture) o aggiungere un log di `readCount` (oggi non esiste).

**Impatto di `FRESH.list` (6 h → 3 h) e della versione nella chiave.** Una miss costa le celle del cerchio (con il margine di 4 km: r10 ≈ 4-6, r25 ≈ 10-12, r50 ≈ 24-29, r100 ≈ 84 letture). Al massimo una miss per chiave attiva, data center e finestra di 3 h, più una per chiave a ogni cambio di versione. La versione cambia a ogni job regionale, quindi più volte per import (la copertura resta in cache 1 h, quindi i cambi ravvicinati valgono una sola rilettura). Caso pessimo con 30 chiavi sempre attive (media 20 letture) e 2 data center: 6 h ≈ 4.800, 3 h ≈ 9.600 letture al giorno. La stima non conta le riletture dovute ai cambi di versione, che avvengono anche con un solo import al giorno. Sotto la quota di 50.000; da confrontare con la console Firebase dopo il rilascio. Le liste incomplete non memorizzate costano a ogni richiesta tutte le letture della lista (le celle del cerchio), ma solo finché i dati sono davvero a metà.
