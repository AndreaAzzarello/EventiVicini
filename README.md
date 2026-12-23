<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-orizzontale-scuro.svg">
    <img src="docs/brand/logo-orizzontale-chiaro.svg" width="360" alt="Eventi Vicini">
  </picture>
</p>

<p align="center"><b>L'agenda degli eventi pubblici vicino a te</b></p>

<p align="center">
  <a href="https://github.com/AndreaAzzarello/EventiVicini/actions/workflows/ci.yml"><img src="https://github.com/AndreaAzzarello/EventiVicini/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://eventi-vicini.pages.dev"><img src="https://img.shields.io/badge/deploy-Cloudflare%20Pages-F38020" alt="Deploy: Cloudflare Pages"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licenza-MIT-blue.svg" alt="Licenza: MIT"></a>
</p>

<p align="center"><a href="https://eventi-vicini.pages.dev"><b>→ Apri Eventi Vicini</b></a></p>

Eventi Vicini è un'agenda **gratuita** degli eventi pubblici italiani: sagre, mostre, concerti, mercati, attività per bambini. Mostra cosa succede oggi, stasera e nel fine settimana nel tuo comune e intorno a te, in lista o su mappa. È pensata per chi cerca qualcosa da fare senza account, senza pubblicità e senza cookie di profilazione. Gli eventi arrivano dai siti dei comuni, dai portali turistici regionali, da Ticketmaster (concerti e spettacoli) e dagli utenti, **ogni evento rimanda alla sua fonte**, e il progetto non costa nulla da mantenere (Firebase Spark, Cloudflare Pages gratuito).

*In English: Eventi Vicini is a free agenda of public events across Italy (festivals, exhibitions, concerts, markets, kids' activities). It collects events daily from municipal websites and open data that allow reuse (CC-BY/CC0), shows them as a list or on a map, has no ads and no profiling cookies, and always links back to the original source. SvelteKit on Cloudflare Pages, Firebase Firestore, a Python importer on GitHub Actions. Code under MIT; event data stays under each source's license.*

**Indice:** [Schermate](#schermate) · [Funzioni](#funzioni) · [Come funziona](#come-funziona) · [Copertura](#copertura) · [Privacy](#privacy) · [Sviluppo](#sviluppo) · [Struttura](#struttura) · [Limiti noti](#limiti-noti) · [Sicurezza](#sicurezza) · [Crediti](#crediti) · [Licenza](#licenza)

<a id="schermate"></a>
## Schermate

Dati di prova dell'emulatore locale (seed), nessun dato reale. Le immagini seguono il tema chiaro o scuro di chi legge.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/home-desktop-scuro.png">
  <img src="docs/screenshots/home-desktop-chiaro.png" alt="Home su desktop: a sinistra la lista degli eventi di Modena divisa per tempo, a destra la mappa con pin per categoria e gruppi numerati">
</picture>

| Scheda evento su desktop | Anteprima della mappa |
|---|---|
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/scheda-desktop-scuro.png"><img src="docs/screenshots/scheda-desktop-chiaro.png" alt="La scheda dell'evento aperta come pannello a destra, sopra la mappa; la lista resta visibile"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/anteprima-mappa-desktop-scuro.png"><img src="docs/screenshots/anteprima-mappa-desktop-chiaro.png" alt="Anteprima ancorata a un gruppo di eventi sulla mappa, con freccia verso il segnaposto e l'elenco degli eventi"></picture> |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/scheda-telefono-scuro.png">
    <img src="docs/screenshots/scheda-telefono-chiaro.png" width="300" alt="Su telefono la scheda dell'evento sale dal basso e copre quasi tutto lo schermo">
  </picture>
</p>

<a id="funzioni"></a>
## Funzioni

- **Lista per tempo**: Oggi, Stasera, Prossimi giorni, Questo weekend, Più avanti, In corso (mostre e rassegne lunghe). Filtri di data (Oggi, Stasera, Domani, Weekend, Prossimi 7 giorni, Scegli date), gratis, bambini e categorie, tutti nell'URL.
- **Lista e mappa affiancate** da 1024 px in home, pagine città e regione: lista in una colonna da 380 px, mappa fissa accanto.
- **Scheda evento sul posto**: un clic su una card apre l'evento senza lasciare lista e mappa. Da 960 px è un pannello a destra, su telefono un pannello che sale dal basso; «Indietro» la chiude. L'evento è già in memoria, quindi si apre senza richieste né letture in più. Il link diretto apre la pagina intera.
- **Mappa** con pin pieni nel colore della categoria e gruppi numerati. Da 960 px l'anteprima di un pin o di un gruppo è ancorata al segnaposto, con una freccia; sotto resta il pannello in basso. Lista e mappa si evidenziano a vicenda e si usano anche da tastiera.
- **Mappa dell'Italia** da 1024 px per scegliere il luogo: una bolla per regione con il numero di eventi, poi i comuni; la stessa mappa sta nella pagina di ogni regione.
- **Ricerca unificata** di eventi e luoghi (tutti i circa 7.900 comuni italiani, anche senza eventi, con nomi bilingui). Gli omonimi si distinguono con una seconda riga con provincia e regione. Il luogo sta nell'URL, quindi i link si condividono.
- **Questo weekend**: nella home senza luogo, una fascia con eventi del fine settimana in regioni diverse.
- **Pagine per comune e per regione**, bilingui dove serve (Bolzano / Bozen).
- **Preferiti, proposte e segnalazioni** con account facoltativo (Google o link via email): puoi proporre un evento, anche trovato sui social, che viene approvato prima di apparire, e segnalare un evento sbagliato.
- **PWA installabile**, con pagina offline.
- **Aspetto**: tema chiaro e scuro, fondo carta calda (notte calda nel tema scuro), superfici a gradini, un solo accento terracotta, un colore per categoria sempre affiancato da icona e nome. Movimento sobrio, che rispetta la riduzione del movimento del sistema. Contrasto WCAG AA verificato in automatico nei due temi. Regole in [`DESIGN.md`](DESIGN.md), scelte in [`docs/adr/`](docs/adr/).
- **Fonti sempre citate**: ogni evento ha il link alla pagina originale.

<a id="come-funziona"></a>
## Come funziona

```mermaid
flowchart LR
  A["Siti dei comuni<br/>e open data<br/>(CC-BY / CC0)"] --> B["Importer Python<br/>GitHub Actions<br/>ogni giorno"]
  B --> C[("Firestore<br/>eventi + bundle<br/>per cella e città")]
  C --> D["SvelteKit<br/>Cloudflare Pages<br/>(Worker, lettura REST)"]
  D --> E(["Utente<br/>web / PWA"])
  N["Nominatim (OSM)<br/>geocoding"] --> B
  T["Tile OpenStreetMap"] --> E
```

1. L'**importer** (`tools/importer/`) legge ogni giorno le fonti attive con un adapter per CMS (Plone, WordPress e HTML Design Comuni Italia, Open Data Hub Alto Adige, Emilia-Romagna Turismo; con la chiave `TICKETMASTER_API_KEY` anche Ticketmaster), normalizza, geocodifica, deduplica e scrive su Firestore **solo i documenti cambiati** (`contentHash`).
2. A fine import scrive i **bundle**: liste precalcolate per cella geografica e per città, così la webapp legge poche decine di documenti invece di fare una query per visita.
3. La **webapp** (`web/`) fa SSR su un Worker Cloudflare, legge Firestore via REST (niente Admin SDK) e usa cache a due livelli. Il Firebase SDK nel browser si carica solo per login, preferiti e proposte.

**Stack:** SvelteKit su Cloudflare Pages (SSR nel Worker, lettura di Firestore via REST) · Firebase sul piano gratuito Spark (Auth e Firestore) · importer Python su GitHub Actions, avviato ogni mattina da un Cron Trigger di Cloudflare · mappe Leaflet con tile OpenStreetMap.

Dettagli: [architettura](docs/architettura.md) · [importer](docs/importer.md) · [quote e letture Firestore](docs/quote-firestore.md) · [flusso dell'app](docs/flusso-app.md) · [schema dei dati](docs/schema-dati.md) · [decisioni (ADR)](docs/adr/).

<a id="copertura"></a>
## Copertura

Dal registro delle fonti, stato al **3 dicembre 2026**: **20 regioni**, circa **7.900 comuni** censiti (ISTAT / IndicePA), **1.150 con una fonte attiva** (1.024 Design Comuni HTML, 119 WordPress, 6 Plone, 1 Open Data Hub). A questi si aggiungono le fonti regionali e nazionali elencate nei [crediti](#crediti). Il dry-run di fine ottobre contava circa **4.000 eventi** su un orizzonte di 45-60 giorni; i numeri variano con la stagione (a ottobre molti comuni del Sud pubblicano pochi eventi).

| Regione | Comuni | Fonti attive | | Regione | Comuni | Fonti attive |
|---|---:|---:|---|---|---:|---:|
| Lombardia | 1.502 | 311 | | Sardegna | 377 | 39 |
| Veneto | 560 | 177 | | Sicilia | 391 | 29 |
| Piemonte | 1.180 | 143 | | Campania | 550 | 27 |
| Trentino-Alto Adige | 283 | 91 | | Lazio | 378 | 26 |
| Emilia-Romagna | 330 | 76 | | Liguria | 234 | 23 |
| Toscana | 273 | 66 | | Abruzzo | 305 | 19 |
| Marche | 225 | 39 | | Valle d'Aosta | 74 | 17 |
| Friuli-V. Giulia | 215 | 16 | | Puglia | 257 | 14 |
| Umbria | 92 | 12 | | Calabria | 404 | 12 |
| Basilicata | 131 | 11 | | Molise | 136 | 2 |

Fonti: `tools/importer/sources/*.csv` (conteggio delle righe con stato `attivo`) e i report in [`tools/importer/reports/`](tools/importer/reports/).

**Come si scelgono le fonti.** Una fonte diventa attiva solo se: esiste un adapter per il suo CMS; la licenza dei **contenuti** è CC0 o CC-BY (mai NC, ND, SA, «tutti i diritti riservati» sui contenuti); il `robots.txt` consente i percorsi usati; un dry-run produce almeno un evento futuro valido con coordinate coerenti. Il resto resta `da_verificare` o `escluso`, con il motivo in `note`; una fonte fermata per licenza o richiesta del titolare è `sospeso`. L'importer fa una richiesta al secondo per sito, con User-Agent identificativo, e ogni evento mostra e linka la fonte. Procedura completa in [docs/importer.md](docs/importer.md). Per proporre un comune: [CONTRIBUTING.md](CONTRIBUTING.md#proporre-una-nuova-fonte-comunale).

<a id="privacy"></a>
## Privacy

Nessun pixel, nessun cookie di profilazione, nessun banner. Le uniche statistiche possibili sono aggregate e senza cookie (Cloudflare Web Analytics); la pagina [/cookie](https://eventi-vicini.pages.dev/cookie) dice se sono attive. Preferiti, posizione e tema stanno nel `localStorage` del dispositivo; l'account è facoltativo (età minima 14 anni). La posizione, se la concedi, non finisce nell'URL né nel profilo. Dettagli nella pagina [/privacy](https://eventi-vicini.pages.dev/privacy).

<a id="sviluppo"></a>
## Sviluppo

Requisiti: Node.js 24 (`.nvmrc`), JDK 21 per gli emulatori Firebase, Python 3.12 per l'importer.

```powershell
cd web; npm install
cd ..\firebase; npm install

cd ..\web
npm run emulators   # Auth + Firestore (resta aperto, Ctrl+C per chiudere)
npm run seed        # dati di prova, in un altro terminale
npm run dev         # sviluppo con hot reload
```

```powershell
npm run check; npm run lint; npm test; npm run build   # da web/
npm run test:e2e                                       # da web/: emulators:exec + Playwright
npm test                                               # da firebase/: test delle regole
python -m pytest -q tests                              # da tools/importer/
python run.py --dry-run --regione veneto               # importer, senza scrivere
```

Le schermate di questo README si rigenerano dal seed degli emulatori, da `web/`:

```powershell
$env:README_SHOTS = '1'
node ../firebase/node_modules/firebase-tools/lib/bin/firebase.js emulators:exec --config ../firebase/firebase.json --project demo-eventi --only auth,firestore "npx playwright test e2e/readme-shots.spec.ts --project=mobile"
Remove-Item Env:README_SHOTS
```

Guide complete: [sviluppo, test e deploy](docs/sviluppo.md) · [importer](docs/importer.md) · [architettura e Firebase](docs/architettura.md) · [design system](DESIGN.md).

<a id="struttura"></a>
## Struttura

| Cartella | Contenuto |
|---|---|
| `web/` | Webapp SvelteKit (`adapter-cloudflare`), test Vitest e Playwright |
| `firebase/` | Regole e indici Firestore, test delle regole |
| `tools/importer/` | Importer Python, adapter, registro fonti (`sources/*.csv`), report |
| `.github/workflows/` | CI, import giornaliero, ricontrollo settimanale delle fonti |
| `docs/` | Documentazione tecnica, decisioni (`adr/`), brand kit, schermate |

<a id="limiti-noti"></a>
## Limiti noti

- Le liste vengono da bundle aggiornati una volta al giorno: un evento inserito o approvato dall'admin appare entro 24 ore.
- Le tile pubbliche di OpenStreetMap non sono adatte a traffico intenso; con molto traffico serve un altro provider.
- Cache e rate limit verso Nominatim valgono per isolate del Worker, non globalmente.
- Nessun adapter per Drupal, Joomla, Halley, Maggioli: quei comuni restano `da_verificare`.
- La ricerca testuale guarda titolo, luogo, indirizzo e comune, non la descrizione: le liste precalcolate non la contengono.

Elenco completo in [docs/importer.md](docs/importer.md) e [docs/quote-firestore.md](docs/quote-firestore.md).

<a id="sicurezza"></a>
## Sicurezza

Le regole Firestore sono testate (`firebase/test/`): `events`, `coverage`, `bundles` e `stats` leggibili solo dall'admin (il sito le legge dal Worker con un account di servizio) e scrittura solo admin/importer, proposte validate, `users` solo del proprietario. Le chiavi web di Firebase sono pubbliche per costruzione; il service account dell'importer è un segreto di GitHub Actions. Per segnalare una vulnerabilità leggi [SECURITY.md](SECURITY.md).

<a id="crediti"></a>
## Crediti

- Dati degli eventi: siti istituzionali dei comuni, [Open Data Hub Alto Adige](https://opendatahub.com/) (CC0), [Emilia Romagna Turismo](https://emiliaromagnaturismo.it/it/open-data) (CC BY 4.0, senza le sue immagini, che hanno licenze proprie), [Calabria Straordinaria](https://calabriastraordinaria.it/open-data) (CC BY 4.0), il dataset [«Eventi a Firenze»](https://opendata.comune.fi.it/page_dataset_show?id=eventi-a-firenze) del Comune di Firenze (CC BY 4.0, senza immagini) e, per concerti e spettacoli, la [Discovery API di Ticketmaster](https://developer.ticketmaster.com/) (senza affiliazione); elenco dei comuni [ISTAT](https://www.istat.it/note-legali/) (CC BY 4.0), coordinate e popolazione dei comuni da [Wikidata](https://www.wikidata.org/) (CC0) e siti da [IndicePA](https://indicepa.gov.it/) (CC-BY 4.0).
- Mappe e geocoding: © collaboratori di [OpenStreetMap](https://www.openstreetmap.org/copyright) (ODbL), [Leaflet](https://leafletjs.com/), [Nominatim](https://nominatim.org/).
- Icone: [Lucide](https://lucide.dev/) (ISC). Titoli: [Fraunces](https://github.com/undercasetype/Fraunces) (SIL OFL).
- Cronologia delle versioni: [CHANGELOG.md](CHANGELOG.md).

<a id="licenza"></a>
## Licenza

Il codice è rilasciato con [licenza MIT](LICENSE) © 2026 Andrea Azzarello. **I dati degli eventi non sono coperti dalla licenza del codice**: restano sotto le licenze delle rispettive fonti (CC-BY, CC0) e vanno citati. Nome, logo e immagini in [`docs/brand`](docs/brand/README.md) appartengono al progetto e non sono coperti dalla MIT.
