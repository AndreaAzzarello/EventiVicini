# Importer

Il codice è in `tools/importer/`. Legge gli eventi pubblici dei comuni e li scrive nella collezione `events`.

### Come funziona

1. **Adapter per fonte**: ogni fonte attiva ha un adapter per il suo CMS. Plone (`adapters/plone.py`) legge la API paginata (`++api++/@search`), con una richiesta al secondo. WordPress "Design Comuni Italia" (`adapters/wordpress.py`, CMS `wordpress-dci`) legge `/wp-json/wp/v2/eventi` con una sola richiesta; se l'endpoint manca cerca la route eventi nell'indice `/wp-json/`. Cesena, Ravenna e Serramazzoni non espongono eventi via REST: zero eventi e un avviso. Design Comuni Italia senza API (CMS `design_comuni_html`) legge l'HTML: vedi la sezione seguente.
2. **Normalizzazione** (`mapping.py`): categoria dalla tipologia o dal titolo (parole chiave italiane: kids, food, sport, music, market, culture), prezzo dal testo, fuso `Europe/Rome`, prossima occorrenza per gli eventi ricorrenti, orario reale dal campo `orari` quando quello inserito è fittizio. Si importano gli eventi in corso o che iniziano entro 60 giorni (`--horizon-days`).
3. **Coordinate**: dal campo geolocalizzato della fonte. Se la fonte è fuori dalla provincia del comune, quelle coordinate vengono scartate. Altrimenti Nominatim sugli indirizzi, con comune e provincia nella query (es. "via X, Modena") e il riquadro della provincia come filtro. Se nessun indirizzo si trova, si usa il centro del comune con `approxLocation=true`: la webapp lo mostra come "Luogo da confermare". Cache in `geocache.json`, anche per i "non trovato".
4. **Località su ogni evento**: `enrich()` in `geo.py` scrive `geohash` (precisione 10, stesso algoritmo di `geofire-common`), `city`, `citySlug`, `province` e `region`. Il reverse geocoding è cachato a circa 100 metri. Se Nominatim non risponde, vale la località della fonte.
5. **Id e deduplica**: l'id è l'hash SHA-1 di `sourceUrl` (20 caratteri), quindi lo stesso evento aggiorna lo stesso documento. Due siti che pubblicano lo stesso evento si uniscono con la chiave titolo normalizzato (minuscole, senza accenti né punteggiatura) + giorno + comune.
6. **Scrittura dei soli cambiamenti**: ogni evento ha `contentHash` (sha256 dei campi normalizzati, senza `updatedAt` e campi di servizio) e `importRegion` (regione del registro). All'inizio dell'import una sola query di proiezione (`select`) legge id, `contentHash`, `removedAt`, `missingRuns` e pochi altri campi degli eventi `scraper` delle regioni in elaborazione. Si scrivono, in batch da 400, solo i documenti nuovi o con hash diverso (e quelli da ripristinare dopo un `removedAt`). `createdAt` si conserva. Gli eventi con `source: "manual"` (modificati a mano dall'admin) non vengono mai sovrascritti. A fine import il log riporta letture, scritti, invariati, nascosti. **Se le scritture stimate superano `--max-writes` (15.000) o le letture `--max-reads` (40.000) l'import si ferma prima di scrivere gli eventi** (codice di uscita 2). Nel workflow il budget di scritture si divide tra i job per regione: vedi [quote](quote-firestore.md). A eventi scritti, i bundle che non stanno nel resto del tetto si saltano senza errore (con un `::warning` se avevano rimozioni o se è finito il budget di scritture); copertura e statistiche si contano ma non si limitano.

   **Manifest locale**: per non rileggere ogni giorno tutti gli eventi, il confronto parte da `tools/importer/manifests/<regione>.json` (id → campi della proiezione), salvato nella cache di GitHub Actions insieme a `geocache.json`. La lettura di proiezione da Firestore (riconciliazione) avviene solo se il manifest manca, ha più di 8 giorni, non coincide col `token` del documento `importState/<regione>` (scritto prima e dopo ogni import: un run interrotto o una cache persa lasciano un segnaposto) oppure con `--reconcile` (input `reconcile` del workflow). **Scaglionamento**: ogni regione si riconcilia in un giorno fisso della settimana (`ci_report.reconcile_days`, assegnazione deterministica bilanciata per fonti attive) e il budget di letture del job è proporzionale al peso della regione, ×7 nel suo giorno; `python ci_report.py simulate` stampa le quote per giorno (report in `tools/importer/reports/copertura_ondata3.md`). Nel confronto da manifest si rileggono solo gli eventi `manual` e gli id non presenti (nuovi). Se un documento è sparito (`NotFound`), l'import rifà il giro con la riconciliazione completa. Le scritture sono idempotenti, quindi il fallback non crea duplicati né cancellazioni. Il riepilogo indica per regione la fonte del confronto (`manifest` o `firestore`) e le letture effettive.
7. **Scadenza e pulizia**: vedi "Pulizia automatica" qui sotto.
8. **Eventi spariti dalla fonte**: un evento `scraper` che non compare più nella lista di una fonte letta con successo (e inizia entro l'orizzonte) riceve `missingRuns`. Al 2° import consecutivo senza l'evento riceve `removedAt`: la webapp lo nasconde (`web/src/lib/server/firestore.ts`), non lo cancella. Se la fonte non risponde, il conteggio non cambia.

Le fonti sono scaricate in parallelo (4 worker, `WORKERS` in `run.py`); geocoding e scrittura restano in sequenza.

### Ticketmaster (concerti e spettacoli): `adapters/ticketmaster.py`
Discovery API v2, solo Italia, eventi entro 60 giorni, **senza affiliazione**. La fonte esiste solo se `TICKETMASTER_API_KEY` è impostata (secret GitHub; in locale `$env:TICKETMASTER_API_KEY`, mai nel repository né nei log): senza chiave né l'import né i test cambiano. Una fonte per regione (`ticketmaster-<regione>`), regionale: nella deduplica vince quella comunale e prende il `ticketUrl`. Il recupero è nazionale, una volta per processo, a finestre di 7 giorni (si dividono se superano i 1.000 risultati), 2 richieste al secondo, al massimo 300 chiamate per giro (quota Ticketmaster: 5.000 al giorno, 5 al secondo); ogni job della matrice lo ripete, circa 25-30 chiamate a regione. Il comune è quello del luogo (nome e sigla in `web/src/lib/data/comuni.json`, altrimenti il più vicino entro 15 km); senza coordinate: centro del comune, `approxLocation`. `source` resta `scraper`; la webapp riconosce Ticketmaster dall'host di `sourceUrl`.
Termini (letti il 30/10/2026): nessun logo o dicitura obbligatori (e nessun diritto sui marchi: solo il nome in testo); contenuti conservati solo "for reasonable periods" (qui: finché futuri e restituiti dall'API, poi `cleanup.py`); se Ticketmaster chiede di togliere un contenuto, rimuoverlo entro 24 ore (dall'admin); vietato ricavarne ricavi (quindi niente affiliazione né pubblicità); la privacy deve dichiarare i terzi.

Dry-run delle sole fonti Ticketmaster: `python run.py --dry-run --solo-ticketmaster [--regione X]`. Eventi fuori vendita (`offsale`): restano, con il tag `offsale`, e il dettaglio mostra "Biglietti non in vendita" al posto del pulsante.
**Lavoro futuro**: le serie con molte date nella stessa sede (residency: Mengoni 26 date, Einaudi 17) sono una card per data; da raggruppare in una card "più date" con l'elenco nel dettaglio (campo serie nel modello, regole, `bundles.FIELDS`, lista, mappa, dettaglio). Le mostre a biglietto giornaliero sono già unite (`merge_daily`).

### Open Data Hub Alto Adige / Südtirol: `adapters/opendatahub.py`

Un evento annullato in tutte le date va tra gli esclusi (`_excluded`): se è già pubblicato si nasconde al primo import.
API JSON regionale (`tourism.opendatahub.com/v1/Event`), solo record con licenza CC0 o CC-BY dichiarata nel record, 1 richiesta al secondo. Il comune è quello italiano di `LocationInfo.MunicipalityInfo`. Fonte regionale: nella deduplica vince quella comunale.
**Sito dell'organizzatore (`infoUrl`, #74)**: `sourceUrl` è l'API JSON, quindi il dettaglio rimandava solo al portale. `_info_url(ContactInfos)` prende il primo `Url` valido nell'ordine italiano, tedesco, inglese. Valido = `http://` o `https://` con host, senza spazi né a capo, al massimo 500 caratteri (gli stessi limiti di `optUrl` nelle regole; http ammesso come per `ticketUrl` e `sourceUrl`, perché è un link in uscita e la CSP non lo tocca). Una lingua con un `Url` non valido non blocca le altre. La chiave `infoUrl` si scrive **solo se non è vuota**: un evento senza sito mantiene lo stesso `contentHash` e non si riscrive. Ne segue che solo gli eventi ODH con un sito cambiano hash (scritture una tantum: circa 1065 in Trentino-Alto Adige, più i nuovi eventi del giorno, sotto `--max-writes`; misura del dry-run del 08/12/2026: 1065 eventi con `infoUrl` su 2198); gli altri adapter non producono la chiave. Nessuna richiesta al sito dell'organizzatore: è solo un link. Campo opzionale nelle regole (`eventOptionalKeys` in `parity.json`), in coda a `FIELDS` dei bundle (la scheda sovrapposta riceve l'evento dalla riga del bundle). La deduplica non lo copia sul vincitore (`keep_ticket` passa solo il link d'acquisto): se ODH perde contro una fonte comunale, vale la pagina del Comune. Rilascio: prima `deploy:rules`, poi il merge; l'importer lo scrive al primo import dopo il merge.

### Statistiche mensili: `stats/{regione}_{AAAA-MM}`

Ogni import scrive, per ogni regione elaborata, un documento del mese corrente (ora di Roma) con `events` (eventi attivi nel mese), `comuni` (comuni con almeno un evento), `upcoming` (eventi in corso o futuri oggi entro l'orizzonte, senza unione degli id: scende quando gli eventi finiscono), `cities` (le prime 10 città per eventi) e `name`. L'import vede solo eventi in corso o futuri, quindi il documento conserva anche gli id già contati nei giorni precedenti (campo `ids`, per comune) e li unisce a quelli del giorno: un evento finito a metà mese resta nel totale. Costo: 1 lettura e 1 scrittura per regione al giorno, contate in `reads`/`writes` delle statistiche dell'import. Non si scrivono con `--dry-run` né con `--source`. Il log ha una riga per regione (`Statistiche <regione> <mese>: …`).

La webapp li legge con una `batchGet` a maschera (esclude `ids`) per `/regione/[slug]` (mese corrente e precedente, 2 letture, cache 5 minuti) e con una query client-side per `/admin/statistiche` (solo il mese corrente: totale del mese, `upcoming` e `updatedAt`; niente variazione, perché i primi mesi di raccolta sono parziali). Se il mese corrente non ha dati non si mostra nulla; se manca il precedente si mostra solo il numero del mese. Il confronto è perciò disponibile dal secondo mese di raccolta.

### Adapter HTML `design_comuni_html`

Per i siti Design Comuni Italia senza API degli eventi (`adapters/design_comuni_html.py`). Analisi e fixture: `reports/design_comuni_analisi.md`, `tests/fixtures/html/`.

- **Lista**: `url_eventi` del registro, poi `/vivere-il-comune/eventi/`, `/novita/eventi/`, `/eventi/`, `/evento/`; paginazione `rel=next` (al massimo 5 pagine). Le liste caricate via AJAX ("Carica altri risultati") non si seguono: la sitemap dichiarata in `robots.txt` integra la lista quando mancano eventi.
- **Liste ASP.NET del Trentino-Alto Adige** (#85; 37 fonti con 2-10 pagine, 26 ferme a 6 eventi): la lista è un form `aspnetForm` e i link di pagina sono `javascript:void(0)`; `filter.js` copia `data-filterValue` (pagina da 0) nell'input `pager-<id>` e invia il form. L'adapter fa la stessa POST (`Fetcher.post`: robots.txt, 1 richiesta al secondo per host, limiti per IP/subnet come per le GET) per le pagine 2..5 (tetto `max_pages`), con `__VIEWSTATE` dell'ultima risposta e senza i campi `<select>`; si ferma alla prima pagina senza link nuovi o con errore, tenendo la prima. I link `veranstaltung.aspx?detailonr=<n>` sono accettati; l'id dell'evento viene dal `canonical` della pagina (senza canonical l'URL perde i parametri di navigazione e resta `?detailonr=<n>`: nessun doppione con l'URL «bello»). Le sitemap di queste fonti (sitemapindex) contengono solo pagine di navigazione: la regola «sitemap senza URL evento, saltata 7 giorni» resta com'è.
- **Riletture dei dettagli futuri (solo liste ASP.NET)**: un dettaglio futuro già noto si rilegge dalla rete un giorno su 3 (`detailmemo.in_reread_slot`: `sha1(url) % 3` sull'ordinale del giorno); negli altri due l'evento si ricostruisce dal corpo già in `.httpcache` con le stesse funzioni (`parse_detail` → `_event`), senza richieste. **Ritardo massimo: 2 giorni** per una modifica fatta sulla pagina di dettaglio (orario, luogo, titolo) di un evento già noto; un evento nuovo o tolto dalla lista si vede lo stesso giorno. Senza corpo in cache (cache scaduta, dry-run, primo giro) si legge come prima. Un test (`test_evento_dalla_cache_identico_a_quello_letto_dalla_rete`) verifica che l'evento ricostruito dalla cache sia identico a quello letto dalla rete.
- **Dettaglio**, in ordine di priorità: JSON-LD `schema.org/Event`, microdata, link "Aggiungi al calendario" (Google Calendar), `.point-list` e Dal/Al, testo libero.
- **Limite**: al massimo 40 richieste di dettaglio per comune a ogni import (`MAX_DETAILS`). Il tetto vale per le richieste, non per i candidati (#81).
- **Dettagli di eventi finiti** (`detailmemo.py`, `.httpcache/_ended.json`: url → fine dell'evento, salvato dalla stessa cache di Actions per regione): si saltano i dettagli con fine anteriore a mezzanotte (Europe/Rome) di oggi − 2 giorni. Eccezioni: il 5% riletto ogni giorno a rotazione (`sha1(url) % 20` sull'ordinale del giorno: stessa data, stesso insieme; tutti in 20 giorni), i link della lista con data leggibile non passata, le pagine mai lette. I posti liberati vanno ai dettagli non ancora noti: quelli entro le prime 40 posizioni sempre, quelli della coda della sitemap al massimo 5 al giorno per fonte (`TAIL_PER_DAY`). La memoria decide solo cosa saltare: se manca (cache scaduta, dry-run, primo giro) si legge di più, mai di meno. Una sitemap senza URL sotto il percorso eventi (per esempio un sitemapindex) si salta per 7 giorni se la lista ha dato link. Un evento saltato perché finito non conta come sparito dalla fonte (`stale_updates` considera solo eventi non ancora finiti).
- **Log**: per fonte `dettagli saltati (finiti): N, riletti a rotazione: M, coda da esplorare: K` (più `, dettagli dalla cache: C` per le liste ASP.NET) e `lista ASP.NET, pagine lette N di M`; per regione `Dettagli (<regione>): …`. Finché «coda da esplorare» è > 0 la memoria non è completa.
- **Indirizzi**: si richiedono solo indirizzi pubblici, anche a ogni rimando (`fetch.public_only`).
- **Cortesia**: `robots.txt` prima di ogni richiesta, 1 richiesta al secondo per host, retry con backoff, cache ETag/Last-Modified in `tools/importer/.httpcache` (risposta 304 senza riscaricare).
- **Limiti**: i feed `.ics` non sono letti. Drupal, Joomla, Halley e Maggioli non sono nei campioni analizzati.

### Comandi

```powershell
cd tools\importer
python -m venv .venv
.venv\Scripts\activate            # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python -m pytest -q tests

python run.py --dry-run                 # stampa, non scrive, non servono credenziali
python run.py --dry-run --source modena # una sola fonte (nome = slug del comune)
python run.py --dry-run --regione lombardia --dump lombardia.json   # una regione, eventi in un file JSON
python run.py --regione veneto          # scrive su Firestore solo gli eventi cambiati di una regione
python run.py --stats-out stats.json    # statistiche dell'import (letture, scritture, invariati)
python run.py --max-geocode 1500        # richieste nuove a Nominatim per giro (default 3000)
python run.py --horizon-days 30         # orizzonte diverso (default 60)
python cleanup.py --dry-run             # conta cosa verrebbe eliminato
python cleanup.py                       # elimina eventi e proposte scaduti (al massimo 15.000 al giorno)
python geocode.py --clean               # ripulisce geocache.json, senza chiamare Nominatim
python misura_rete.py <id del run>      # richieste e attese per regione, IP e fornitore dal log di un import (gh); con due id: confronto prima/dopo
python copertura.py                     # reports/copertura_er.md: stima su campione (1 pagina, sitemap, max 10 dettagli per comune), senza geocoding e senza scrivere
python copertura.py --no-estimate       # solo i conteggi del registro
```

`requirements.txt` è un lock con hash (Windows, Linux, macOS; Python 3.11+): le versioni si cambiano in `requirements.in`, poi `uv pip compile requirements.in --universal --generate-hashes --python-version 3.11 -o requirements.txt`.

Le credenziali per la scrittura arrivano solo da variabili d'ambiente (vedi [variabili d'ambiente](architettura.md#variabili-dambiente)). Con `GOOGLE_APPLICATION_CREDENTIALS` il file sta fuori dal repository. `.gitignore` esclude i file `*serviceAccount*.json` e `*-firebase-adminsdk-*.json`.

**`geocode.py --clean`** toglie da `geocache.json` i "non trovato" (si riprovano alla prossima esecuzione) e i risultati fuori dal riquadro della provincia nominata nella query. Serve dopo aver corretto un riquadro o una query.

**`seed_demo.py`** carica 10 eventi demo con id `demo-01`…`demo-10`; con `--delete` li rimuove. Funziona **solo con l'emulatore Firestore**: `FIRESTORE_EMULATOR_HOST` deve essere impostato su `127.0.0.1`, `localhost` o `[::1]`, altrimenti lo script si ferma con un errore. Usa il progetto `demo-eventi` e non legge le credenziali, quindi non può scrivere sul progetto reale. Con l'emulatore avviato (`npm run emulators`, da `web/`):

```powershell
$env:FIRESTORE_EMULATOR_HOST = "127.0.0.1:8080"
python seed_demo.py
```

### GitHub Action

`.github/workflows/import-events.yml`:

- Esecuzione ogni giorno alle **08:17 UTC**, cioè 09:17 in Italia con l'ora solare e 10:17 con l'ora legale (senza `timezone`). L'avvio puntuale è il Cron Trigger di un Worker Cloudflare gratuito (`scheduler/`, `17 8 * * *`) che lancia il workflow con `workflow_dispatch` e `auto=true`; il cron di GitHub (`17 10 * * *`) è una riserva e un job `guard` salta l'avvio se nel **giorno d'import** (dalle 08:17 alle 08:17 UTC, contato sull'ora di avvio effettiva del run e non sulla creazione) c'è già un import completo (vedi `scheduler/README.md`). Un avvio `schedule` prima delle 08:17 UTC salta se l'import del giorno d'import precedente c'è (l'import deve venire dopo il Mac delle 06:45); se manca, il Worker non è partito e la riserva fa l'import con un `::warning`. Lanci manuali senza `auto` invariati. **Un cambio per il Worker:** un `auto=true` lanciato a mano prima delle 08:17 UTC salta se l'import di ieri c'è (prima valeva «oggi UTC»); per forzare, lancio senza `auto`. L'avvio si legge dal job `guard` (`started_at`), non da `run_started_at`, che un re-run sposta in avanti (13/12: avviato 01:59, re-run 15:15). Il 14/12/2026 le riserve di GitHub arrivavano di notte (01:54 UTC, con avvio anche alle 15:15), contavano come «import di oggi» e il Worker delle 08:17 saltava. `avviso-calo`, la media a 7 giorni e `health.json` non dipendono dall'ora del run, solo dalla data (Roma per il calo, UTC per i giorni a zero). 08:17 UTC è sempre dopo il reset: 09:17 in Italia con l'ora solare, 10:17 con l'ora legale. Va dopo il reset della quota Firestore (mezzanotte del Pacifico = 07:00 o 08:00 UTC, 08:00/09:00 in Italia): così l'import non intacca le letture del giorno prima.
- Avvio manuale: **Actions → Import eventi → Run workflow**, con le opzioni `dry_run` e `regione` (slug, per esempio `lombardia`).
- Job `plan`: gira `pytest` (escluso il test di parità della tabella licenze, bloccante solo in CI) e `ci_report.py matrix`, che elenca le regioni con almeno una fonte attiva e divide le soglie di quota tra i job.
- Job `import`: **una matrice per regione**, 4 in parallelo (`max-parallel: 4`), timeout 330 minuti (limite GitHub 360). Ogni job ha `NOMINATIM_INTERVAL=4`, cioè 0,25 richieste al secondo: quattro job insieme restano a 1 richiesta al secondo in tutto, come chiede la policy di Nominatim. `geocache.json` e `.httpcache` sono salvati con `actions/cache` **per regione** (chiave `importer-<regione>-<run>`). Il ripristino sta nel job `stato` (senza segreti), che passa i file a `import` come artifact; lo stesso fanno `stato-pulizia` e `cleanup`.
- Job `cleanup`: gira dopo gli import, anche se una regione è fallita, ed esegue `cleanup.py`.
- Un solo riepilogo in `GITHUB_STEP_SUMMARY` (job `cleanup`): eventi per regione, letture, scritture, invariati, richieste di geocoding, e le quote Spark usate.
- Durata: i repository pubblici hanno minuti gratuiti sui runner standard; il limite di GitHub per job è 6 ore. Il tempo dominante sono le richieste ai siti dei comuni (1 al secondo per host) e il geocoding (vedi [quote-firestore.md](quote-firestore.md)).
- Il dry-run limita il geocoding a 20 richieste nuove per regione (`--max-geocode 20`) e `Geocoder(strict=True)` applica il budget anche alle richieste «essenziali» (centro del comune): nulla di ciò che chiede a Nominatim si salverebbe. Gli eventi senza posizione in cache restano senza coordinate, quindi il conteggio del dry-run può essere un po' più basso di un import vero.
- Concorrenza: gruppo `import-events`, senza annullare l'esecuzione in corso.
- Secret richiesto: **`FIREBASE_SERVICE_ACCOUNT`** (Settings → Secrets and variables → Actions). Il valore è l'intero JSON della chiave del service account.

Per generare la chiave: Console Firebase → Impostazioni progetto → Account di servizio → Firebase Admin SDK → Genera nuova chiave privata. Il file va spostato fuori dal repository. Per revocarla: Google Cloud Console → IAM → Account di servizio → scheda Chiavi → elimina la chiave, poi aggiorna il secret.

### Fonti che non rispondono
- A fine giro le fonti che non hanno risposto (timeout, `robots.txt` non raggiungibile) si **riprovano una volta** dopo 5 minuti (`--retry-wait`, 0 = subito, -1 = mai). L'esito è nella tabella per comune.
- Lista eventi vuota (Design Comuni) ma con almeno 3 dettagli noti non ancora finiti sullo stesso host nella memoria dei dettagli (`detailmemo.pending`, `PENDING_MIN`): errore «lista vuota ma N eventi noti non ancora finiti», quindi secondo tentativo e, se fallisce ancora, eventi di ieri tenuti. Sotto soglia o senza memoria (nessuna cache) resta «ok, 0 eventi». La memoria vive nella cache di Actions: il dry-run locale non la esercita.
- Una fonte che resta muta **non azzera il comune**: `coverage/{regione}` mantiene i dati di ieri (`coverage_doc(previous, failed)`, una lettura per regione interessata) e i suoi eventi restano in Firestore (non vengono nascosti, vedi `ok_hosts`).
- **Scala per host** (`unreachable.py`): un host che non si connette si ricorda tra un run e l'altro (`unreachable.json`, nella cache di Actions) e si riprova dopo 1, 3, 7 giorni (poi ogni 7). Il parcheggio si applica solo ai siti dei Comuni, non alle fonti regionali.
- **Cluster di rete** (`clusters.py`, `netcluster.py`): molti siti dei Comuni stanno sullo stesso hosting e smettono di rispondere insieme (il 7/11/2026 tutte le 91 fonti su 93.56.55.0/24 dal runner, mentre da un PC italiano rispondevano). Per ogni subnet (/24 IPv4, /48 IPv6) con almeno **5 fonti** nel giro si provano **2 sentinelle** su host diversi (si preferiscono host senza fallimenti e con l'ultimo successo più recente). Se nessuna si connette il resto della subnet **non si tenta e non si parcheggia**: la scala dei singoli host non avanza e la voce `net:<subnet>` in `unreachable.json` ricorda da quando è giù. Alla prima sentinella che risponde la voce sparisce e si azzerano i parcheggi degli host del gruppo (anche, per lo stato di prima, se almeno 5 erano fermi); pochi host morti in una subnet sana tengono la loro scala. In `health.json` resta la durata di ogni interruzione.
- **Fonti dal Mac mini** (`scarica.py`, `sources/mac-mini.txt`, #54): le fonti che il runner GitHub non raggiunge le scarica il Mac mini (IP di casa) e l'importer le rilegge dall'artifact `fonti-mac`, rivalidate da `adapters/filesource.py`. Il job `import` scarica l'**ultimo artifact `fonti-mac` non scaduto** prodotto da un run su `main` del repo (`ci_report.py mac-artifact`, dall'elenco degli artifact: un fork con un branch `main` non vale), non quello dell'ultimo run riuscito: la riserva di `scarica-fonti.yml` salta il job `scarica` ma il run risulta `success` senza artifact (14/12/2026 il download falliva ogni giorno). **Guard del Mac** (`ci_report.py mac-guard`, stessa logica della finestra dell'import): il giorno del Mac va dalle 06:45 alle 06:45 UTC (`MAC_UTC`, cron «45 6 * * *» del Worker). Conta solo un run in cui `scarica` è riuscito o in corso (uno che l'ha saltato o fallito no); l'avvio si legge dal job `guard`. Il cron di GitHub (07:30) salta se la finestra ha già un giro; una riserva prima delle 06:45 guarda la finestra di ieri e, se manca, parte con `::warning` «Worker del Mac non partito alle 06:45 di ieri». Worker e lanci manuali partono sempre, senza interrogare GitHub; se GitHub non risponde alla riserva, il giro parte (meglio un doppio giro che un giorno senza dati). Il 15/12/2026 una riserva delle 03:53 UTC (run 49458670494) fece un giro intero e poi il Worker delle 06:45 (49481988722) un secondo (circa 40 minuti del Mac). Se non c'è un artifact valido l'import prosegue e il `::warning` dice la causa (nessun artifact, scaduti, solo altri branch o fork, GitHub non risponde, download non riuscito). Nell'elenco una riga `net:<subnet>` (per esempio `net:93.56.55.0/24`) porta sul Mac **tutte** le fonti comunali non regionali il cui host sta in quella subnet: i nomi si ricavano solo dal DNS (`scarica.expand`), sia in `scarica.py` sia in `run.py` (limitato alla `--regione`), quindi scaricare e rileggere usano lo stesso elenco. Il 01/12/2026 la subnet 93.56.55.0/24 (Fastweb-Boxxapps, circa 111 fonti) risultava giù dai runner ma raggiungibile da casa. Le fonti dell'elenco non fanno sentinelle né parcheggi; senza file valido restano in errore come un sito muto (gli eventi non si nascondono). Se anche il Mac non si connette (6 connessioni fallite di fila nella stessa subnet) il resto della subnet non si tenta. Per tornare al runner basta togliere la riga `net:`. Il download ha una scadenza totale di 45 minuti (`scarica.DEADLINE`, #145): oltre non parte nessuna nuova richiesta di download e le fonti restanti vanno in errore; le subnet `net:` si leggono nell'ordine delle righe, quindi l'ultima aggiunta è la prima a saltare. Dal 02/01/2027 c'è anche `net:217.64.201.0/24` (61 fonti su un solo IP, ConnectTimeout dal runner dal 24/12/2026). Con `--state` il Mac tiene la memoria dei dettagli finiti (#81) in `<state>/memo/_ended.json` e la salva subito dopo il download, prima del controllo delle pagine sparite: senza, ogni giro rilegge gli eventi passati (solo la memoria, non i corpi HTTP). Lo step scade a 52 minuti e il job a 60; l'artifact si carica anche allo scadere, tranne se il run è annullato o il download non è partito (checkout o pip falliti: sul runner può restare la cartella del giro prima). Se nessuna fonte riesce `scarica.py` svuota la cartella e non si carica nulla: resta valido l'artifact di ieri. Dopo l'upload lo step **Riepilogo** scrive nel riepilogo del run fonti riuscite e fallite, eventi grezzi, durata ed eventuale scadenza (`scarica.py --report` + `ci_report.py mac-summary`), anche se lo scaricamento è fallito o interrotto; di un errore imprevisto mostra solo il tipo, il messaggio resta nel log.
- **Limiti per IP e subnet** (`NetGate`, condiviso da tutti i `Fetcher`): al massimo 1 richiesta al secondo per IP (`--ip-interval`, anche con host diversi sullo stesso IP), 2 richieste in volo per subnet (`--subnet-concurrency`) e una pausa di 60 secondi della subnet dopo 3 timeout di connessione consecutivi. Le fonti si scaricano a rotazione per subnet, così i 4 worker non si concentrano su un solo fornitore. Nel workflow l'input `ip_interval` (vuoto = 1,0) permette di confrontare due valori con due dry-run. Il log finale (`Rete: …`) e `--stats-out` riportano l'attesa totale per i limiti e il picco di richieste al minuto per IP.
- **Salute delle fonti** (`health.json`, in una cache a parte, `importer-health-<regione>-<run>`: l'elenco dei percorsi della cache principale non va cambiato, altrimenti le cache già salvate non si ripristinano più): `lastOkAt`, `lastEventsAt`, `firstSeenAt` (primo import in cui la fonte compare, non si sposta), serie di fallimenti, ultimo errore e ultime interruzioni di rete. Come `unreachable.json` **non si salva nel dry-run** (ticket #16): il passo di cache del dry-run è solo di ripristino e `run.persist_state` non scrive nulla con `--dry-run`.
- Il riepilogo del workflow elenca le fonti saltate (comune, regione, eventi di ieri, errore) e il job emette un'annotazione `::warning` se sono **più del 5%** delle fonti o se salta un comune con **più di 50 eventi** (una fonte regionale vale il totale della regione). Il job resta verde: l'avviso compare in cima alla pagina dell'esecuzione.

### Metriche di copertura

Il riepilogo del job `cleanup` ha una sezione **Copertura** per regione (`ci_report.coverage_report`, dati da `run.coverage_metrics`, nessuna lettura Firestore in più):

| metrica | significato |
|---|---|
| eventi oggi | estratti in questo import (la colonna «eventi» della prima tabella) |
| eventi visibili | eventi dei comuni nel documento `coverage`, compresi quelli che le fonti saltate lasciano in Firestore. È una **stima**: il numero di una fonte ferma resta quello dell'ultimo giorno in cui ha risposto |
| comuni con eventi | comuni del documento `coverage` con almeno un evento, su quelli noti |
| fonti, in errore, parcheggiate, in cluster | stato delle fonti del giro |
| ultimo successo più vecchio | età in giorni del `lastOkAt` più vecchio, e quante fonti non sono mai riuscite |

Se una subnet è giù compare anche l'elenco dei cluster non raggiungibili, con la data di inizio. Confrontando due giorni si guarda **eventi visibili**: gli «eventi oggi» calano quando le fonti saltano, anche se i loro eventi restano in Firestore.

**Dimensione del bundle `coverage`** (#173, `ci_report.coverage_size_report`): una riga con byte e percentuale del limite di 900.000 (`bundles.MAX_COVERAGE`), la più grande tra i job. Da metà del limite c'è un `::warning` (ridurre i campi); oltre il limite l'avviso nomina le regioni la cui copertura non si è aggiornata: le liste si rileggono comunque, ma per quelle ricerca dei luoghi e pagine regione restano quelle di prima. Con `--source` la copertura non si calcola e la riga manca. Stima del 23/12/2026, dai CSV del registro e non dalla produzione: circa 150.000 byte oggi, circa 800.000 con tutti i comuni italiani.

**Fonti attive senza eventi da 4 settimane** (#35, `sourcehealth.idle`, `run.idle_sources`, `ci_report.idle_report`): sezione del riepilogo, **solo informativa** (mai rosso, nessun effetto su `check-drop`). Una fonte comunale compare se l'ultimo successo è entro 7 giorni e l'ultimo evento è più vecchio di 28 giorni; se non ne ha mai avuti conta `firstSeenAt`, quindi le fonti mai produttive emergono solo 28 giorni dopo il primo import con questa regola. Le fonti regionali (ERT, Firenze, Open Data Hub, Ticketmaster) restano fuori. Per declassarne una: `python activate.py --declassa <nome>[,<nome>]` (vedi «Attivazione automatica»).

### Filtro anti-avvisi: anni nel titolo (`relevance.py`)

Un titolo con un anno passato («Natale 2023») è un'edizione vecchia la cui data, scritta senza anno, l'adapter ha portato al prossimo: si scarta come «edizione passata». Non ogni «20xx» è un anno (#88):

- **Stagioni**: «2026/27», «2026-27», «2026/2027» valgono per l'anno più alto (2027): «Avvento in Musica 2026/27» con inizio nel 2027 non è passato.
- **Anni di vita**: un intervallo che parte dal Novecento («1936-2020») non conta.
- **Finestra di 10 anni** (`PAST_EDITION_YEARS`): conta solo un anno non più vecchio di 10 anni rispetto all'inizio dell'evento. Motivo: un numero come «2000» in «Merano 2000» (il comprensorio) o «Scuola Sci 2000» è un nome, e una soglia sull'anno non lo distingue da un'edizione del 2000. Le edizioni davvero scadute che il filtro deve prendere sono quelle dell'anno prima o poco prima («Natale 2025», «Epifania 2024»): dieci anni le coprono con ampio margine.
- **Soglia arbitraria, caso limite noto**: dieci è una scelta, non un dato. Un titolo con un anno più vecchio di 10 anni («Sagra del 2014») **resta visibile** anche se è un'edizione scaduta; è il prezzo accettato per non nascondere eventi veri. Se comparissero casi reali, si abbassa o alza la costante e si aggiunge il titolo ai test.
- Un anno futuro o uguale a quello di inizio non esclude mai. Le altre esclusioni (sedute, avvisi, titoli generici…) non cambiano.

### Regione a zero eventi: rilettura e «regione tenuta» (`run.py`, `hold_zero_regions`)

Un Comune può rispondere 200 con la lista vuota (Molise, 27 e 28/11). Prima questo faceva uscire il job con 1 («Nessun evento raccolto»). Ora, quando la **somma degli eventi di una regione** è 0 (non basta una lista vuota: i Comuni senza eventi non rallentano) e ieri ne aveva, o non si sa:

1. **Rilettura**, una volta, dopo `--reread-wait` secondi (60; `-1` la disattiva), delle sole fonti della regione che avevano risposto, **senza cache** (`fetch.FRESH`: niente `If-None-Match`/`If-Modified-Since`, `Cache-Control: no-cache`). Se recupera, l'import prosegue normalmente (`reread: recuperata` nelle statistiche).
2. Se resta a zero la regione si **«tiene»**: le sue fonti hanno `error` e `held`, quindi valgono come fonti saltate. Gli eventi di ieri restano in Firestore (nessun `removedAt`, nessuna cancellazione per assenza: gli host non sono tra gli `ok_hosts`), la copertura di ieri è riusata, le statistiche del mese e la parte di sitemap della regione non si riscrivono. Il job esce 0; il riepilogo mostra la sezione «Regioni a zero eventi» con un `::warning` (giallo). Gli eventi finiti decadono comunque con `cleanup.py`, alla scadenza di `endTime`.
3. Si tiene per meno di `HOLD_DAYS` (3) giorni consecutivi. Dal 3° giorno, o se la regione non ha mai avuto eventi (registro `regions` di `health.json`; se manca, un solo `coverage/{regione}` letto da Firestore, mai nel dry-run), la regione non si tiene più. L'uscita dipende dalle fonti (`run.zero_outcome`): se **almeno una ha un errore** (rete, HTTP, adapter, robots non raggiungibile, host parcheggiato o subnet giù, tempo esaurito, dati del Mac assenti o non freschi, o nessun esito) si torna a exit 1 e al ritento qui sotto; se **tutte rispondono senza eventi futuri** (Molise: Montelongo e Provvidenti, siti vivi senza eventi) c'è un `::warning title=Import: regione a zero eventi` ed **exit 0**, senza ritento e senza scritture (come con l'exit 1). Il job non è più rosso ogni giorno per un dato vero, e i guasti reali restano rossi. **Rischio da conoscere:** una regione mai avuta, o a zero da `HOLD_DAYS` giorni, con un adapter rotto che restituisce lista vuota senza errore, ora mostra solo l'annotazione gialla (ogni giorno) e non un job rosso. Nessun'altra rete la copre: l'uscita avviene prima di scrivere `stats-*.json`, quindi la regione manca dal riepilogo, dalla «Copertura» e da `check-drop`, che comunque esclude le regioni tenute. Il segnale è il warning giornaliero: controllarlo, e se è un guasto vero correggere o disattivare la fonte. Con l'exit 0 le cache del job (`health.json`, host irraggiungibili) si salvano; prima, con il job rosso, no. Il conteggio è per data (`zeroSince`), quindi il ritento nello stesso giorno non lo fa avanzare.

Le regioni tenute non entrano nello storico di «Nessun calo oltre soglia» (uno 0 abbasserebbe le medie e l'avviso raddoppierebbe quello giallo). Non coperto: il guasto di una sola fonte in una regione con altre fonti attive (resta l'avviso per fonte di `check-drop`).

Prova senza import reale (dry-run, `forza_sempre` vale anche qui): `-f dry_run=true -f regione=molise -f forza_zero=molise` scarta gli eventi di Molise al primo giro e la rilettura li recupera (job verde, «rilettura recuperata»); con `-f forza_sempre=true` scarta anche la rilettura e la regione si «tiene» (job verde, sezione gialla).

### Ritento automatico, ultima rete (`ci_report.py retry`)

Il ritento è la rete di sicurezza per ciò che non è una «regione tenuta» (configurazione errata, eccezioni, regione mai avuta o a zero da 3 giorni). Il passo «Importer» di ogni job della matrice è `python ci_report.py retry python run.py …`. Se `run.py` esce con **1** (nessun evento raccolto con almeno una fonte in errore, o fonti non valide: l'uscita avviene prima di ogni scrittura su Firestore, quindi il ritento non raddoppia le scritture) il comando riparte **una sola volta** dopo `RETRY_WAIT` secondi (300). Con **2** (quota Firestore) o con un timeout non si ritenta. Il job diventa rosso, e arriva l'email di GitHub, solo se fallisce anche il ritento: l'annotazione ha il formato di `avviso-calo` (`::error title=Import non riuscito::<regione>: …`). Cache, `cleanup`, `guard` e `concurrency` non cambiano: è un solo job, quindi nessun secondo `cleanup` e nessun secondo import completo.

Prova senza import reale (dry-run): `gh workflow run import-events.yml --ref <branch> -f dry_run=true -f regione=molise -f forza_errore=molise` fa fallire apposta il primo tentativo di Molise (il ritento deve passare e il job restare verde); con `-f forza_sempre=true` fallisce anche il ritento e compare l'avviso. Gli input contano solo con il dry-run.

### Avviso di calo (`ci_report.py check-drop`, #89)

Un import verde con molti meno eventi non manda email. Dopo sitemap e pulizia, il job `cleanup` aggiorna lo storico e confronta oggi con la **media dei 7 giorni precedenti** (la media assorbe il calo del fine settimana, −10% circa). Se c'è un calo parte il job `avviso-calo`, che **fallisce**: GitHub manda la sua email standard e l'errore elenca regione o fonte, valore di oggi e media. Gli eventi sono già scritti e le cache già salvate (il passo di controllo esce sempre 0): il calo non blocca nulla.

Soglie, tutte in `ci_report.py` (costanti `DROP_*`, un solo punto):

| costante | valore | significato |
|---|---|---|
| `DROP_WINDOW` | 7 giorni | giorni precedenti che fanno la media; oggi non ne fa parte (rilanciare lo stesso giorno dà lo stesso esito) |
| `DROP_MIN_DAYS` | 3 | storico minimo: prima l'avviso tace (anche dopo un cache miss) |
| `DROP_REGION_PCT` | 20% | una regione con più del 20% di eventi in meno della media avvisa |
| `DROP_REGION_MIN_AVG` | 30 | sotto questa media il numero è rumore (Molise, Basilicata) |
| `DROP_REGION_MIN_DELTA` | 10 | oltre al 20% servono almeno 10 eventi in meno: in una regione piccola il 20% sono pochi eventi (Umbria 30/11: 27 contro 34,5, −7,5, nessun errore: scadenze fisiologiche) |
| `DROP_SOURCE_MIN` | 10 | una fonte con almeno 10 eventi in almeno `DROP_MIN_DAYS` giorni della finestra (uno zero isolato non la zittisce) che oggi ha risposto con 0 eventi |
| `ZERO_GROUP_MIN` | 4 | fonti attive della stessa rete (subnet /24) a 0 eventi senza errore nello stesso giorno: avviso rosso con i nomi (caso Macerata, 21/12/2026: fonti piccole, nessuna sopra `DROP_SOURCE_MIN`). «Attiva» = eventi negli ultimi 7 giorni (`run.ACTIVE_DAYS`, da `health.json`); «azzerata» = a zero oggi con eventi negli ultimi 2 giorni (`run.ZERO_RECENT_DAYS`), così una fine stagionale non fa gruppo per giorni |
| (rumore noto) | | la regola per fonte (`DROP_MIN_DAYS`) dà rosso per circa 5 giorni consecutivi a una fonte da 10 o più eventi che finisce davvero (stagionale), finché nella finestra restano 3 giorni a 10 o più. Da rivalutare dopo il 6/01/2027 |
| `ZERO_GROUP_SHARE` | 50% | e almeno questa quota delle fonti attive di quella rete: la fine degli eventi natalizi azzera fonti sparse su molti hosting, non quasi tutte quelle di uno solo |
| `DROP_HISTORY_DAYS` | 14 | storico conservato |

**Fonti saltate.** Agli eventi di oggi della regione si sommano quelli delle fonti saltate (restano in Firestore, quindi sono ancora visibili): ultimo valore nello storico della fonte, altrimenti gli eventi di ieri del comune; una fonte regionale senza storico vale 0 (il suo «ieri» è il totale della regione). Se il calo sparisce con quella somma è **spiegato dalle fonti saltate**: il job `avviso-calo` non parte e resta solo un avviso giallo (`::warning title=Calo spiegato da fonti saltate`) con il riepilogo; se il calo resta, avviso rosso come prima (import #100: Friuli-Venezia-Giulia 30 + 13 = 43 contro 46,7, spiegato). Nello storico la regione si salva con gli eventi visibili (oggi + fonti saltate).

Una fonte in errore non avvisa qui: c'è già l'avviso delle fonti saltate. La fonte a zero vale solo se ha risposto (`source_events` in `--stats-out`: solo fonti senza errore). Lo storico (`calo.json`, per giorno: eventi per regione e per fonte, solo fonti con almeno 5 eventi in un giorno) sta in una cache a parte (`importer-calo-<run>`), senza toccare `sizes.json` né le altre. Il dry-run non lancia `cleanup`, quindi non aggiorna né controlla. Il primo giorno dopo il rilascio e a cache persa l'avviso tace per almeno 3 giorni.

### Pulizia automatica

`cleanup.py` gira ogni giorno dopo l'import. Le query usano solo indici a campo singolo, con proiezione dei campi.

| cosa | quando si elimina |
|---|---|
| eventi `scraper` | finiti da più di 7 giorni |
| eventi con `removedAt` | da più di 30 giorni |
| eventi `manual` e `user` | finiti da più di 30 giorni |
| proposte rifiutate | `reviewedAt` da più di 90 giorni |
| proposte approvate | `reviewedAt` da più di 30 giorni |

Le cancellazioni sono a lotti da 400 e non superano `--max-deletes` (15.000 al giorno, la quota Spark è 20.000): il resto passa al giorno dopo. Le proposte `pending` non si toccano mai.

### Registro delle fonti: `sources/<regione>.csv`

Un file per regione (`emilia-romagna.csv`, `lombardia.csv`, …). `registry.read_rows()` li legge tutti; `write_rows()` li riscrive divisi per regione. Il file è in UTF-8 con BOM, separatore `;`, si apre in Excel. Colonne:

`regione;provincia;comune;codice_istat;sito;url_eventi;cms;fornitore;stato;licenza;robots_ok;note`

`fornitore` è la piattaforma riconosciuta da `detect_cms.py` (WordPress, Drupal, ComWeb, ASP.NET, ecc.), vuota se non si capisce. Compare nel riepilogo `--report` e in `copertura.py`.

Stati (colonna `stato`):

| stato | significato |
|---|---|
| `da_verificare` | riga nuova o dubbia. Gli script la analizzano, ma non è attiva. |
| `candidato` | CMS supportato, robots.txt consente l'accesso e la licenza è aperta. Serve la tua conferma. |
| `escluso` | robots.txt vieta l'accesso, oppure la licenza è restrittiva (NC/ND, riservata). |
| `attivo` | l'importer legge questa fonte. Lo imposta `activate.py` con la regola automatica (vedi sotto) o tu a mano. |
| `manuale` | gestita a mano. Gli script automatici non la toccano mai. |
| `sospeso` | fermata per licenza o richiesta del titolare. Gli script automatici non la toccano e non ne leggono il sito; solo `activate.py --riprendi` la riapre. |

Stato al momento della stesura (da `comuni.csv`, 330 comuni): 4 `attivo` (Formigine, Mirandola, Modena, Sassuolo, tutti Plone), 23 `candidato`, 274 `da_verificare`, 29 `escluso`. Per CMS: 52 `plone`, 21 `wordpress-dci`, 237 `altro`, 20 `irraggiungibile`.

**`build_registry.py`** genera o aggiorna il registro dagli open data:

- comuni da ISTAT, "Elenco dei comuni italiani" (CC BY 4.0);
- siti istituzionali da IndicePA, "Amministrazioni" (CC-BY 4.0).

Si indica `--regione <nome>` (ripetibile) oppure `--tutte`; senza argomenti dà errore. Le righe `attivo`, `manuale` e `sospeso` non vengono toccate. Le altre aggiornano regione, provincia, comune e sito. I comuni nuovi entrano come `da_verificare`. Se il sito cambia, il rilevamento precedente viene azzerato.

**Siti alternativi: `siti_alternativi.csv`** (in `tools/importer/`, non in `sources/`: `read_rows()` e gli altri script leggono ogni `*.csv` di quella cartella). Per i comuni il cui sito in IndicePA non risponde, è sbagliato o manca, ma di cui si è trovato il dominio giusto. Colonne: `codice_istat;comune;sito;verifica` (separatore `;`, UTF-8). `verifica` dice come si è controllato: codice fiscale dell'ente trovato nella home e uguale a quello di IndicePA, e la data.

- `build_registry.merge` usa il sito alternativo **prima** di quello di IndicePA, quindi un giro di `build_registry.py` non rimette il sito vecchio. Se il sito della riga è già quello alternativo, i campi rilevati restano.
- `detect_cms.py` lo applica alle sole righe selezionate da `--regione` o `--comune`. Il sito cambiato azzera cms, fornitore, pagina eventi, licenza e robots, e lo stato torna `da_verificare`: la riga entra quindi nel giro senza `--force`. In `note` resta il sito precedente, finché `detect_cms` non scrive le sue note.
- Le righe `attivo`, `manuale` e `sospeso` non si toccano (per le attive c'è `fix_rows.py`).
- Come aggiungere una riga: trova il dominio, controlla che nella home ci sia il codice fiscale dell'ente (IndicePA, colonna `cf`), controlla licenza e robots come per ogni fonte, poi scrivi la riga e lancia `detect_cms.py --regione X --comune Y`. Mai domini non verificati: un nome simile non basta (omonimie, comuni fusi).

**`detect_cms.py`** visita i siti del registro:

- Rispetta `robots.txt` prima di ogni richiesta. Se il robots.txt non è raggiungibile (errore 5xx o rete), non visita nulla.
- Al massimo 1 richiesta al secondo per sito. User-Agent identificativo (`EventiVicini-importer/1.0`).
- Riconosce il CMS: `plone` (design-comuni-plone), `wordpress-dci` (design-comuni-italia o design-comuni-wordpress), `design_comuni_html` (modello Design Comuni dai marcatori dell'HTML, senza API) oppure `altro`.
- Cerca la pagina eventi e la pagina delle note legali, e ricava la licenza dal loro testo (o dal piè di pagina, come ripiego).
- Non tocca mai le righe `attivo`, `manuale` o `sospeso`. Non attiva nessuna fonte: al massimo propone `candidato`.

```powershell
cd tools\importer
python detect_cms.py                  # righe non ancora analizzate
python detect_cms.py --comune Modena  # una riga (ripetibile)
python detect_cms.py --force          # rianalizza anche le righe già fatte
python detect_cms.py --report         # solo il riepilogo, senza visitare nulla
python detect_cms.py --regione lombardia --regione veneto   # solo queste regioni
```

Usa la cache HTTP (`.httpcache`, risposte 304) e, a fine giro, riprova una volta i siti `irraggiungibili`.

Fonti del registro: solo licenza dei contenuti CC0 o CC-BY, senza NC, ND, SA né clausole che limitano il riuso (anche «senza fini di lucro»). Le fonti con API propria seguono i termini della loro sezione. Mai testate giornalistiche o siti commerciali. Unica eccezione alla clausola non commerciale: l'autorizzazione scritta del Comune.

**Autorizzazioni scritte** (`tools/importer/autorizzazioni.csv`): per aggiungerne una, una riga `codice_istat;comune;licenza;data;canale;immagini` (repo pubblico: niente persone, email o testo del messaggio; `immagini` = `si` solo se l'autorizzazione le cita). Poi `activate.py --riprendi <istat>` se è `sospeso` (se la nota ha `conflitto`, anche `licenses.py --comune "Nome" --out reports/licenze_nome.md`) e `activate.py --istat <istat>`.

**Clausole non commerciali (#163):** le 82 fonti con la clausola su tutti i contenuti sono sospese, salvo quelle poi autorizzate per iscritto (`autorizzazioni.csv`). Restano attive 47 fonti con la clausola nel paragrafo dei file scaricabili (45, modello MEM) o solo su quei file (2). Modena, Mirandola, Formigine e Sassuolo sono state sospese (#127) perché le note legali non dichiarano alcuna licenza CC sui contenuti e limitano il riuso ai fini non di lucro; Modena e Mirandola hanno anche una frase di riuso ex art. 7 D.Lgs. 33/2013, in contrasto e senza licenza.

### Comuni per la ricerca: `build_comuni.py`
Genera `web/src/lib/data/comuni.json` (tutti i comuni: nome, nome nell'altra lingua, sigla, centro, popolazione, slug degli omonimi con la sigla). Elenco e nomi bilingui da ISTAT (CC BY 4.0); coordinate e popolazione da Wikidata (CC0, una query SPARQL), uniti per codice ISTAT e, dove i codici non coincidono (Sardegna dopo la riforma), per nome. `python build_comuni.py` usa la cache in `.httpcache/`, `--refresh` riscarica. Il test (`tests/test_build_comuni.py`) verifica il numero di comuni, gli slug unici e che ogni centro cada nel riquadro della sua provincia (per la Sardegna, in quello dell'isola). Il sito carica il file solo al primo uso della barra di ricerca.

### Licenze: `licenses.py`

`python licenses.py` verifica la licenza dei contenuti dei siti candidati (più Modena, Formigine, Sassuolo e Mirandola). Cerca le pagine di note legali e privacy, estrae la frase sulla licenza e scrive `reports/licenze_er.md`. Legge il `robots.txt` con `protego`, con 1 richiesta al secondo per sito. Aggiorna le colonne `licenza` e `note` dei CSV, mai `stato`; non riscrive le righe `attivo`, `manuale` e `sospeso`; una riga `sospeso` si legge in rete solo se nominata con `--comune`; `--no-csv` non tocca i CSV. `--regione` limita a una regione. La nota comincia con `licenza[attivare|da|escludere]` (la raccomandazione) e, se il sito contiene "esclusiva proprietà", "tutti i diritti riservati" o un riuso limitato ai fini non di lucro (solo in italiano), con `conflitto`: `activate.py` legge questi marcatori. Le etichette `CC-BY-NC` e `CC-BY-ND` sono distinte. Le licenze "non chiara" o "non trovata" vanno lette a mano. Per tutti i comuni con un CMS: `python licenses.py --cms design_comuni_html --out reports/licenze_design_comuni.md` (non solo i candidati).

`python licenses.py --clausole` elenca le fonti `attivo` con una clausola non commerciale (#163): rilegge solo la pagina citata nelle note del registro (robots.txt, 1 richiesta al secondo per host e per IP), non scrive i CSV e produce `reports/clausole_non_commerciali.md`. Ogni fonte risulta `presente` (con frase e pagina), `assente` (solo se la pagina contiene ancora la licenza aperta) o `non verificabile` (con il motivo). Gli esiti stanno in `.httpcache/clausole_nc.jsonl`: interrotto e rilanciato riprende da dove era, ritentando solo gli errori passeggeri; per rifare tutto si cancella quel file. `--comune` e `--regione` limitano le fonti lette.

### Licenza nel dettaglio: `build_source_licenses.py`

Il dettaglio dell'evento nomina la licenza (obbligo CC-BY) leggendo l'host del `sourceUrl` in `web/src/lib/data/fonti-licenze.ts`, senza un campo nuovo nell'evento. Il file si genera dai CSV, solo per le fonti con `stato` = `attivo` e licenza `CC-BY-4.0` o `CC-BY-3.0`: `python build_source_licenses.py` da `tools/importer`. Dove la licenza è `non trovata` o `non-chiara` il sito non scrive nulla. La tabella si rigenera da sola nel ricontrollo settimanale (stesso commit e stessa PR dei CSV); rilancialo a mano solo se modifichi i CSV a mano (o con `activate.py` in locale). `tests/test_source_licenses.py` e `fonti-licenze.test.ts` falliscono se il file è rimasto indietro: bloccano le PR (CI), non l'import.

### Attivazione automatica: `activate.py`

Regola approvata, applicata a tutte le righe `da_verificare` e `candidato` (mai a `manuale`, `escluso`, `attivo` e `sospeso`; per nome ci sono `--declassa`, `--sospendi` e `--riprendi`, vedi sotto). Una riga diventa `attivo` **solo se**:

- a) esiste un adapter per il suo CMS (`plone`, `wordpress-dci`, `design_comuni_html`);
- b) `licenses.py` ha trovato la licenza dei **contenuti** (formula AGID sulle note legali): CC0 o CC-BY, senza NC, ND, SA, "esclusiva proprietà" o "tutti i diritti riservati";
- c) il `robots.txt` permette i percorsi usati (colonna `robots_ok` e controllo di `licenses.py`);
- d) il dry-run del comune produce almeno 1 evento futuro valido: titolo, date e coordinate dentro la provincia (se la fonte non dà le coordinate vale il centro del comune, una richiesta a Nominatim per comune);
- e) la pagina legale citata nelle note, riletta in quel momento (solo per chi ha passato a–d), contiene ancora la licenza aperta e nessuna clausola restrittiva o non commerciale. Robots.txt, 1 richiesta al secondo per host e per IP. La clausola non commerciale non conta per i comuni in `autorizzazioni.csv`.

Se la condizione e) fallisce, il motivo in `note` è `clausola non commerciale nelle note legali (pagina)`, `clausola restrittiva nelle note legali (pagina)` oppure `note legali non verificabili (motivo: pagina)` (errore, robots.txt, rimando ad altro host, licenza non più presente o diversa da CC0/CC-BY, o la pagina è la home del sito). Le righe non verificabili si riprovano a ogni ricontrollo settimanale. Qualunque clausola blocca (salvo autorizzazione scritta), anche quella sui soli file scaricabili (#163): il codice guarda una frase alla volta e non distingue, quindi quei casi si valutano e si attivano a mano (`Select-String -Path sources\*.csv -Pattern "clausola non commerciale nelle note legali"`). Limiti: le clausole non commerciali si riconoscono solo in italiano e si legge solo la pagina citata nella nota.

Le altre restano `da_verificare` con il motivo all'inizio della colonna `note` (`attivazione: …`). Ordine dei comandi per una regione nuova:

```powershell
python build_registry.py --regione Lombardia
python detect_cms.py --regione lombardia
python licenses.py --regione lombardia --out reports/licenze_lombardia.md
python activate.py --regione lombardia --dry-run   # tabella senza scrivere
python activate.py --regione lombardia
```

**Declassamento esplicito** (`--declassa nome[,nome]`, nome = comune in minuscolo con trattini): porta le righe `attivo` indicate a `da_verificare` con la nota `attivazione: dry-run: nessun evento futuro valido (declassata AAAA-MM-GG) | …`, che il ricontrollo settimanale riconosce e riattiva quando tornano eventi. Solo registro: nessuna richiesta di rete; non si combina con `--regione`, `--tutte`, `--only-reason`; `--dry-run` stampa senza scrivere. **Tutto o niente**: se un nome è sconosciuto, non attivo, ambiguo (stesso comune in più regioni) o la riga non passa `check` (per esempio attivata a mano, senza `licenza[attivare]`: non tornerebbe attiva da sola; l'errore non vede le clausole delle pagine legali, quindi una fonte con clausola, anche sui soli file scaricabili, una volta declassata non si riattiva da sola) l'errore elenca tutti i rifiutati con il motivo e non scrive nulla. Dopo il declassamento: `python build_source_licenses.py` (parità tabella-CSV).

**Sospensione** (`--sospendi nome[,nome] --motivo "..."`): per licenza o richiesta del titolare. Porta le righe `attivo`, `da_verificare`, `candidato` o `sospeso` (per correggere il motivo) allo stato `sospeso` con la nota `attivazione: <motivo> (sospesa AAAA-MM-GG) | …`; la colonna `licenza` non cambia. `escluso` e `manuale` sono rifiutate. Il nome è il comune o il codice ISTAT (necessario per gli omonimi). Tutto o niente, `--dry-run`, nessuna rete; il motivo è obbligatorio e senza `|`. Dopo: `python build_source_licenses.py`. Se la fonte è in `sources/mac-mini.txt`, toglila a mano.

**Ripresa** (`--riprendi nome[,nome]`): da `sospeso` a `da_verificare`, mai direttamente `attivo`, e toglie il motivo. Poi `python licenses.py --comune "Nome" --out reports/licenze_nome.md` per rileggere le note legali e `python activate.py --regione <regione>` (prima con `--dry-run`; valuta tutta la regione).

Limiti della sospensione:

- ERT, Calabria Straordinaria, Firenze open data e Ticketmaster sono fonti definite nel codice: `--sospendi` non le ferma.
- Vale per comune, non per sito: se più comuni condividono un sito (Caines e Rifiano) vanno sospesi insieme.
- Ferma la lettura, non toglie gli eventi già pubblicati: vedi sotto.

**Rimozione degli eventi pubblicati** (`rimuovi_fonte.py`, su richiesta del titolare). Ordine obbligato:

1. `python activate.py --sospendi <nome> --motivo "..."`, poi `python build_source_licenses.py`; se la fonte è in `sources/mac-mini.txt`, toglila a mano.
2. Porta il registro su `main` (l'import legge i CSV da lì) e controlla che nessun import sia in corso: un import che ha già raccolto quegli eventi li rimetterebbe nelle liste, e `weekend` e `sm_*` non sono protetti dalle scritture contemporanee.
3. `python rimuovi_fonte.py <nome>` elenca gli eventi senza scrivere; `--apply` li rimuove. Servono le credenziali del service account anche per il solo elenco.
4. Lancia «Import eventi» per la regione: aggiorna la copertura e le parti della sitemap in cache. Finché non è passato, il job `cleanup` può rimettere gli eventi in sitemap e «weekend». Anche le pagine taglio della città si ricalcolano solo con quell'import.

Cosa fa `--apply`: mette `removedAt` agli eventi `scraper` con `sourceUrl` sul sito della fonte, li toglie dai bundle, da `weekend` e dalle pagine `sm_*`, poi aggiorna la `version`. Gli eventi `manual` e `user` e quelli di altri siti (anche doppioni da fonti regionali) si elencano soltanto. Il nome è il comune o il codice ISTAT; `--apply` richiede lo stato `sospeso` e, se il sito è condiviso, tutte le righe che lo usano sospese.

Un documento assente, con una parte mancante o illeggibile non si riscrive né si cancella (per `sm_*` non si tocca nessuna pagina): lo script esce con 1 e lo nomina. Si rilancia; se l'errore resta, import di tutte le regioni da Actions e poi di nuovo lo script. Un `g_`, `c_` o `sitemap` illeggibile (JSON rotto) va prima eliminato dalla console Firebase, perché l'import si fermerebbe nel leggerlo.

Limiti: pagine e liste si aggiornano entro circa 1 ora, la sitemap entro 12; un evento che ha cambiato cella può restare nel vecchio bundle fino alla fine; dopo `--riprendi` il primo import va lanciato con `reconcile`, altrimenti gli eventi restano nascosti fino a 8 giorni. Costo: circa una lettura per evento della fonte e del comune, più qualche decina; una scrittura per evento, più qualche decina.

### Ricontrollo settimanale: `recheck-sources.yml`

**Dal Mac mini** (#206, `activate.py --tutte --dal-mac`). Ogni mercoledì alle 10:00 UTC, o a mano con l'input `mac` (con `dry_run` per la sola prova), solo da `main`. Il job `mac` gira sul runner self-hosted senza segreti e consegna `sources/` come artifact; tabella, commit e PR li fanno gli stessi job `recheck` e `pubblica`, sul ramo `bot/ricontrollo-mac`.

- Righe: `da_verificare` con licenza aperta respinte come «fonte non raggiungibile», quelle delle subnet `net:` con un motivo di dry-run o con note legali non verificabili, e quelle marcate «(dal Mac)», che così restano in selezione anche se il motivo cambia. Fuori: clausole restrittive, HTTP 401/403/451, «request … denied», robots.txt. `attivo` e `sospeso` non si toccano.
- Blocchi: un quarto delle righe a settimana (codice ISTAT % 4), quindi ognuna torna circa ogni 4 settimane.
- Tetto: si attiva finché il giro giornaliero stimato del Mac resta entro `scarica.MAC_MAX_MIN` (25 minuti; secondi per CMS in `scarica.MAC_SECONDS`), prima le fonti meno costose. Le altre restano invariate e il riepilogo, con un `::warning`, dice quante sono e quali. Lo stesso per un comune omonimo di una fonte già attiva.
- Una fonte attivata fuori dalle subnet `net:` viene aggiunta a `sources/mac-mini.txt`, altrimenti l'import la cercherebbe dal runner.
- Il job rifiuta di partire tra le 04:30 e le 07:30 UTC (il Mac serve a `scarica-fonti`) e scade a 120 minuti: oltre non si pubblica nulla. Se la PR del blocco precedente è ancora aperta viene sostituita o chiusa: le sue righe tornano dopo 4 settimane.

Molti comuni sono respinti con "nessun evento futuro valido" solo perché in quel momento non avevano eventi (fuori stagione). Ogni **domenica alle 22:00 UTC** (23:00 in Italia con l'ora solare, 00:00 del lunedì con l'ora legale) il workflow riesegue `activate.py --tutte --only-reason "nessun evento futuro valido"`: rivaluta solo le righe `da_verificare` respinte per quel motivo e attiva quelle che ora rispettano **tutte** le condizioni a–d (le condizioni a–c sono quelle già registrate nel CSV; il dry-run si rifà e, per chi lo supera, si rilegge la pagina legale, condizione e). Riprende anche le righe con le note legali non verificabili.

Il workflow passa `--salta-subnet-mac`: le righe il cui sito sta in una subnet `net:` di `sources/mac-mini.txt` non si rivalutano dal runner, che non le raggiunge (diventerebbero «non raggiungibile» e uscirebbero dai giri successivi). Le riprende il ricontrollo dal Mac (sotto), insieme a quelle già respinte dal Mac (motivo che finisce con «(dal Mac)»), che il flag salta anch'esse. `activate.py --istat <codice>` (ripetibile) valuta solo le righe indicate; `detect_cms.py` e `activate.py` rispettano 1 richiesta al secondo anche per IP.

- Riepilogo in `GITHUB_STEP_SUMMARY`: per regione, comuni rivalutati, attivati (con i nomi) e ancora respinti.
- Se qualcosa cambia, il workflow rigenera `web/src/lib/data/fonti-licenze.ts` e fa un solo commit di `tools/importer/sources/*.csv` e della tabella ("Ricontrollo settimanale: attivate N fonti…", o "tabella licenze rigenerata dai CSV" se cambia solo la tabella). Non spinge su `main` (#49): il commit va sul ramo fisso `bot/ricontrollo-fonti` e il workflow apre una pull request verso `main`. Il ramo è fisso (non datato) perché il repo non cancella i rami dopo il merge: c'è al massimo un ramo e una PR alla volta.
- Flusso, in tre job. Job `verifica`: prova `RECHECK_PAT` prima del ricontrollo, per non perdere 2 ore. Job `recheck`: ricontrollo, commit, rebase su `origin/main`, tabella e parità; il commit esce come bundle git (artifact di un giorno). Job `pubblica` (runner nuovo): controlla che il commit sia uno solo sopra `main` e modifichi solo `tools/importer/sources/*.csv` e la tabella (nei CSV solo `stato` e `note` di righe già presenti: `controlla_csv.py`, preso da `main`), poi push del ramo, PR, attesa dei check `web`, `rules` e `importer` sul commit esatto (al massimo 28 minuti) e `gh pr merge --auto --squash` legato a quel commit. L'import del lunedì mattina (08:17 UTC) trova le nuove fonti già attive se la PR si è unita; altrimenti le trova alla run successiva.
- Idempotenza: senza modifiche non nasce né ramo né PR; se la PR della settimana scorsa è ancora aperta (per esempio CI rossa) viene chiusa con un commento e il ramo cancellato, perché contiene CSV superati. Con modifiche e una PR già aperta, il ramo viene sostituito (force-push) e la PR aggiornata: la nuova PR rivaluta tutto da `main`, non somma. Conflitto nel rebase o push fallito: `::error`, nessun push parziale, nessuna PR.
- CI rossa o attesa scaduta: la PR resta aperta e visibile, nessun merge. Si guardano i check nella PR e si unisce a mano, o si rilancia il workflow.
- Token: `GITHUB_TOKEN` è in sola lettura (`contents`, `pull-requests`, `checks`). Il segreto `RECHECK_PAT` (fine-grained PAT, solo questo repo, permessi Contents e Pull requests in lettura e scrittura) serve per push del ramo, create/edit/close della PR e merge: una PR o un push fatti con `GITHUB_TOKEN` non avvierebbero `ci.yml` e l'auto-merge non partirebbe. Il confine di sicurezza è il job, non lo step: il codice di terzi (`pip`, `activate.py`, HTML dei siti) gira solo nel job `recheck`, che non ha il PAT. Il PAT sta nei job `verifica` (senza checkout) e `pubblica`, dove non gira codice di terzi e il commit è limitato ai file ammessi.
- Scadenza e rinnovo: il PAT dura un anno; promemoria a calendario il 23/11/2027 alle 09:30 (ora italiana). Si crea su GitHub (Settings → Developer settings → Fine-grained tokens, solo questo repo) e si salva con `gh secret set RECHECK_PAT` (incolla il valore quando richiesto, non scriverlo nel comando). Se è scaduto, il workflow si ferma subito con `::error` («RECHECK_PAT scaduto…»). La verifica iniziale prova che il token è valido; il permesso di scrittura lo prova il push nel job `pubblica`.
- Rischio del primo giro (senza ruleset su `main`): `gh pr merge --auto` su una PR già unibile la unisce subito, senza aspettare i check. Per questo il workflow aspetta lui i tre check prima di chiamare il merge. Dopo il primo giro riuscito si attiva il ruleset (PR obbligatoria e check `web`, `rules`, `importer`, senza eccezioni per il bot).
- Avvio manuale: Actions → Ricontrollo fonti → Run workflow (con `dry_run` rigenera tabella e parità ma non crea ramo né PR, e il log lo dice). Stessa cosa in locale: `python activate.py --tutte --only-reason "nessun evento futuro valido" --dry-run`.
- Durata stimata 1-2 ore con circa 1.000 comuni (12 in parallelo, 1 richiesta al secondo per sito), più al massimo 28 minuti di attesa della CI; timeout del job 240 minuti. La PR del bot avvia `ci.yml` perché creata con il PAT; il merge su `main` avvia a sua volta CI e deploy Cloudflare.

### Attivare una fonte a mano

1. Verifica a mano la pagina eventi, le note legali e il `robots.txt`: licenza CC0 o CC-BY sui contenuti e nessuna clausola non commerciale, altrimenti la fonte non si attiva, nemmeno a mano (salvo autorizzazione scritta del Comune, vedi sopra).
2. Controlla che il CMS sia `plone`, `wordpress-dci` o `design_comuni_html`. L'importer legge solo i CMS con un adapter: una riga con un altro CMS viene saltata con un avviso.
3. Nel CSV imposta `stato` a `attivo` e compila le note con la verifica fatta.
4. Prova con `python run.py --dry-run --source <slug>`. Lo slug è il nome del comune in minuscolo con trattini (es. `modena`).

### Immagini solo https (`https_image`, `clean_images` in `mapping.py`)
Prima del `contentHash` (`run.py`, subito dopo `clean_texts`) ogni evento di ogni adapter passa da `clean_images`: `imageUrl`, `imageMiniUrl` e `imagePreviewUrl` diventano https (`http://x` e `//host/x` → `https://…`; `javascript:`, `data:`, `ftp:` e percorsi relativi → vuoti). Il motivo: la CSP del sito ha `img-src https:`, quindi un'immagine http non si è mai vista; se l'host serve anche https ora compare, altrimenti la card ripiega sul motivo di categoria. Nessuna richiesta di verifica ai siti. Il log riporta per fonte «N immagini http portate a https» e il totale: si legge anche con `--dry-run` (non legge Firestore) e dice quanti eventi cambiano `contentHash`, cioè quante scritture una tantum costa (tetto `--max-writes`). `ticketUrl` e `sourceUrl` non si toccano: sono link in uscita (la CSP non li blocca), `sourceUrl` è la chiave dell'id e serve all'attribuzione CC-BY. Lato web lo stesso controllo è `safeImageUrl` (`event.ts`), usato in `fromData` anche per i dati già scritti con http.

### Schema evento: file di parità

Lo schema dell'evento è scritto a mano in tre posti: l'importer (`mapping.py`, `geo.py`, adapter), il web (`web/src/lib/event.ts`) e le regole (`firebase/firestore.rules`). Il file `docs/schema/parity.json` li tiene allineati: elenca categorie, tipi di prezzo, valori di `source`, campi comuni (`eventKeys`), campi opzionali (`eventOptionalKeys`), campi scritti solo dall'importer (`importerOnlyKeys`), `HASH_SKIP`, tag «bambini» e una tabella di casi per `slugify` (almeno 20, identici in Python e TypeScript). Non è letto dal codice dell'app: lo leggono solo i test, e quelli dello schema (sotto) falliscono se uno dei tre posti cambia e gli altri no.

| Test | Comando | Cosa confronta |
|---|---|---|
| `tools/importer/tests/test_schema_parity.py` | `python -m pytest -q tests` (da `tools/importer/`) | categorie e prezzi che l'importer può produrre, campi di un evento reale (fixture Plone + `enrich`), `HASH_SKIP`, `slugify` |
| `web/src/lib/schema-parity.test.ts` | `npm test` (da `web/`) | `CATEGORIES`, `PRICE_TYPES`, `EVENT_KEYS`, campi di `fromData`, `slugify`, `isForKids` |
| `firebase/test/parity.test.js` | `npm test` (da `firebase/`, Java 21) | testo di `firestore.rules` (`eventKeys()`, categorie, prezzi, `source`, `hasOnly`) e comportamento sull'emulatore |

Come aggiornarlo:
1. **Nuova categoria o tipo di prezzo**: aggiungila nello stesso commit a `parity.json`, `CATEGORIES`/`PRICE_TYPES` in `event.ts` (con l'etichetta), alle liste `d.category in [...]` / `d.priceType in [...]` di `firestore.rules` e al punto dell'importer che la produce (`CATEGORY_BY_TYPE`, `KEYWORDS`, adapter). Poi i tre comandi della tabella.
2. **Nuovo campo dell'evento**: `parity.json` (`eventKeys`, oppure `eventOptionalKeys` se facoltativo), `EventInput` e `EVENT_KEY_MAP` in `event.ts` (`npm run check` ricorda di tenerli uguali), `eventKeys()` o `hasOnly(...)` in `firestore.rules`, l'adapter o `run.py` che lo scrive. Se il campo cambia a ogni giro e non fa parte del contenuto, aggiungilo anche a `HASH_SKIP` e a `hashSkip`.
3. **Campo scritto solo dall'importer** (Admin SDK, senza passare dalle regole): mettilo in `importerOnlyKeys`. Oggi `imageMiniUrl` e `imagePreviewUrl` (scale Plone con hash, #95; `saveEvent` non li riscrive, quindi un evento modificato a mano torna alla derivazione dall'`imageUrl`). Non è più così per `cityAlt` (nome nell'altra lingua dei comuni bilingui) è un campo opzionale ammesso dalle regole (stringa fino a 80 caratteri, #46) e `saveEvent` lo conserva finché il comune non cambia.
4. **Nuovo caso di `slugify`**: aggiungi `{ "in": ..., "out": ... }` calcolando `out` con `geo.slugify` (Python); se TypeScript dà un risultato diverso, il test web fallisce e va allineata l'implementazione.

I test delle regole estraggono le liste dal testo con espressioni regolari: se riscrivi la forma di `eventKeys()` o dei controlli `in [...]` e un'espressione non trova più nulla, il test fallisce con un messaggio esplicito (aggiornala), non passa in silenzio.

Lo stesso file ha `tagliCases`: i casi delle pagine taglio (ADR 0006), letti da `tools/importer/tests/test_sitemap.py` e da `web/src/lib/server/tagli.parity.test.ts`. Coprono soglia, derivazione di «bambini» e «gratis», eventi lunghi, weekend e tetto di 100 eventi.

### Aggiungere un adapter per un nuovo CMS

L'interfaccia è in `adapters/base.py`, un `Protocol` con gli attributi `name`, `city`, `province`, `region`, `viewbox` e il metodo `events(client, now, horizon_days)`. Il metodo restituisce dict nel modello dell'app, con almeno: `id`, `title`, `shortDescription`, `category`, `priceType`, `startTime`, `endTime` (ms), `venueName`, `address`, `lat`, `lng` (`None` se da geocodificare), `imageUrl`, `ticketUrl`, `tags`, `source` (`"scraper"`), `sourceUrl` e `_geocode` (indirizzi da provare con Nominatim, in ordine).

Passi:

1. Crea `adapters/<cms>.py` con una classe che implementa l'interfaccia ed eredita `RowSource` (`adapters/base.py`). Imposta `id` (ad esempio `mapping.event_id(sourceUrl)`): `run.py` lo richiede. La docstring di `base.py` dice "senza id", ma `write()` usa `ev["id"]`.
2. In `adapters/__init__.py` aggiungi il valore `cms` del CSV e la classe in `CMS_ADAPTERS` (lo legge anche `activate.py`): `load_sources()` costruisce l'adapter con `cls.from_row(riga, **campi_comuni)`. Se servono altre colonne del CSV (come `url_eventi` per `design_comuni_html`), sovrascrivi `from_row` nella classe: niente `if` in `load_sources()`.
3. Scrivi un test con una fixture salvata, in `tests/`.

`mapping.to_event()` è specifico per il formato Plone. Un nuovo adapter non lo riusa: produce il suo dict. Geocoding, località, geohash, deduplica e scrittura restano in `run.py`.

**Stato attuale:** adapter per Plone (`plone`), WordPress Design Comuni Italia (`wordpress-dci`) e Design Comuni HTML senza API (`design_comuni_html`). Gli altri CMS non sono importabili.
