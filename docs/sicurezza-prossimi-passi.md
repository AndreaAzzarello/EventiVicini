# Prossimi passi di sicurezza

Dall'audit di sicurezza del 30 ottobre 2026 (run-1). Le correzioni a basso costo sono già fatte (limiti nel Worker, regole, intestazioni e CSP, privacy, `safeNext`, `submittedBy`). Restano questi punti.

## A2 — Chiudere la lettura diretta di Firestore (alta)
**Problema (risolto il 3 novembre 2026).** Le regole avevano `allow read: if true` su `events`, `bundles`, `coverage` e `stats`, e la chiave web Firebase è pubblica (`web/wrangler.toml`). Chiunque poteva interrogare Firestore via REST senza passare dal Worker, quindi i limiti e le cache del Worker non servivano contro un abuso intenzionale: bastavano poche richieste per esaurire le 50.000 letture giornaliere del piano Spark. Sito e importer (budget 40.000 letture) si sarebbero fermati fino al reset, senza perdita di dati.

**Stato (3 novembre 2026).**
1. Il Worker sa leggere con un account di servizio (`web/src/lib/server/gauth.ts`, ticket #10): fatto nel codice. Il segreto `FIREBASE_READER_SA` è obbligatorio: senza, il Worker prova con la chiave web, che le regole ora rifiutano (403).
2. Le regole chiudono la lettura pubblica di `events`, `bundles`, `coverage`, `stats` (ticket #11): pubblicate e **verificate in produzione il 3 novembre 2026**: REST anonimo su `events`, `bundles`, `coverage`, `stats` (con e senza chiave web) → HTTP 403 `PERMISSION_DENIED`; 19 pagine `/citta/` (una per regione, tutte in sitemap) → 200 con eventi; dettaglio evento → 200. Il Molise non ha città in sitemap (la sitemap è limitata a 500 eventi): non verificato, la pagina `/regione/molise` risponde 200. Rollback: `git revert` del commit delle regole e di nuovo `npm run deploy:rules`.
3. App Check sulle scritture del browser (ticket #12): attivo in produzione dal 3 novembre 2026 (commit `8746cef`, `PUBLIC_TURNSTILE_SITEKEY` in `wrangler.toml`), in osservazione dal 3 al 10 novembre 2026. **Enforcement su Firestore attivo dal 10 novembre 2026, ore 10:20** (ticket #13, vedi «Enforcement (T6)» sotto); Auth non applicato per scelta. Da solo non protegge le letture REST del Worker, per questo il punto 1 viene prima.
4. **Run-2 (8 dicembre 2026, `docs/sicurezza-audit-run-2.md`).** Lettura diretta (esito 2): risolta per le letture, provata sull'emulatore con `firebase/test/audit-run2.test.js` e `rules.test.js`. Quota di lettura (esito 1) e scritture abusive (esito 3): mitigate per richiesta e per utente, aperte nel complesso (vedi «Altri punti aperti»).

**Ordine.** Worker con il segreto → verifica delle letture in produzione → regole con lettura chiusa (`npm run deploy:rules` in `firebase/`) → App Check in monitoraggio → enforcement. Se si pubblicano le regole prima del Worker con il token, il sito smette di leggere.

### Account di servizio del Worker (`eventi-vicini-reader`)
- **Permessi minimi.** Un solo ruolo: *Cloud Datastore Viewer* (`roles/datastore.viewer`), sul progetto `appeventi-1e860`. Nessun ruolo di scrittura, nessun ruolo di proprietà. Per la creazione dei token App Check (ticket #12) serve in più un ruolo personalizzato con il solo permesso `firebaseappcheck.tokens.mint` (vedi sotto).
- **Cosa legge davvero.** Le regole non valgono per un account di servizio, quindi *Datastore Viewer* legge **ogni** collezione, compresi dati personali (`users`, `submissions`, `reports`, preferiti). Il codice del Worker legge solo `events`, `bundles`, `coverage`, `stats`; il limite è nel codice, non nei permessi. Per questo la chiave va trattata come critica.
- **Dove sta la chiave.** Solo come segreto Cloudflare `FIREBASE_READER_SA` (JSON). Mai nel repository, in `wrangler.toml`, in `.env`, nei log o nei ticket. Il file scaricato dalla console si tiene fuori dal repo e si cancella appena caricato il segreto. Gli errori del modulo non riportano né chiave né risposte del server (coperto dai test).
- **Rotazione.** Ogni 12 mesi (promemoria: ottobre 2027, e comunque a ogni sospetto), in quest’ordine:
  1. Creare una nuova chiave (la vecchia resta attiva).
  2. Aggiornare il segreto, da `web/`: `npx wrangler pages secret put FIREBASE_READER_SA --project-name eventi-vicini`.
  3. **Ripubblicare il sito** (un nuovo push; in alternativa dashboard Pages → ultimo deploy di produzione → *Retry deployment*, non verificato con i segreti nuovi): un segreto di Pages vale solo dal deploy successivo.
  4. Aprire `/eventi/x-` seguito da un id inventato mai usato (lettere e numeri): pagina 404 = il Worker legge Firestore; errore 500 = il token non funziona (o la quota di Firestore è esaurita). Le altre pagine non bastano: servono copie in cache fino a 2 giorni anche con il token rotto.
  5. **Disattivare** (non eliminare) la chiave vecchia: il punto 4 riesce anche se il sito la sta ancora usando.
  6. Dopo più di un’ora (durata di un token) ripetere il punto 4 con un altro id. 404: eliminare la chiave vecchia. 500: riattivarla e rifare i punti 2 e 3.
- **Revoca immediata (sospetto di fuga).** 1) Console Google Cloud → IAM e amministrazione → Account di servizio → `eventi-vicini-reader` → Chiavi → elimina la chiave: nuovi token con quella chiave non se ne emettono, quelli già emessi scadono entro un’ora. 2) Per fermare subito anche quelli, disabilita l’account di servizio. 3) Crea una nuova chiave, aggiorna il segreto, **ripubblica** e verifica come ai punti 3 e 4 della rotazione; se hai disabilitato l’account, riabilitalo prima della verifica. Il vecchio token può restare in uso quasi un’ora: ripeti la verifica dopo più di un’ora con un altro id.
  - **Effetti fino al nuovo deploy.** Il sito serve le copie in cache fino a 2 giorni; senza copia la home con un luogo scelto mostra «Riprova tra poco», senza luogo si apre senza città né «Questo weekend», e le pagine città ed evento danno errore 500. La stessa chiave firma i token App Check: si fermano anche i nuovi token, quindi (con l’enforcement attivo) le scritture dal browser.
- **Costo.** Gratuito: l’account di servizio e il token OAuth non costano; le letture contano nella stessa quota di Firestore. CPU (limite del piano gratuito: 10 ms per richiesta): misure locali in workerd del 28 dicembre 2026, tempi di parete e non CPU di Cloudflare: prima firma RSA-2048 circa 1,4 ms, cifratura del token per la Cache API circa 0,4 ms, firma a caldo 0,8 ms. La firma avviene circa una volta all’ora (memoria dell’isolate, poi Cache API del data center). Gli sforamenti di CPU delle pagine sono seguiti in #189.

### App Check con Cloudflare Turnstile (ticket #12)
**Come funziona.** Il browser carica il widget Turnstile (solo insieme all'SDK Firebase, mai per chi naviga e basta) → `POST /api/appcheck` con il token del widget → il Worker lo verifica con `siteverify` (Cloudflare lo accetta una sola volta; si controllano `action=appcheck` e `hostname`) → solo allora firma un token personalizzato con l'account di servizio e lo scambia con `exchangeCustomToken` (TTL 30 minuti, il minimo) → l'SDK allega il token a Firestore e Auth. Senza Turnstile valido: 400/403 e nessun token (coperto da `web/src/lib/server/appcheck.test.ts`). Gli errori non riportano mai token né chiavi.

**Cosa scrive nel browser.** IndexedDB `firebase-app-check-database` (dominio del sito) e `cf.turnstile.u` in localStorage dentro l'iframe di `challenges.cloudflare.com` (non nel dominio del sito). Nessun cookie, verificato con le chiavi di test pubbliche di Cloudflare. Dichiarato in `web/src/lib/cookies.ts`, `/cookie` e `/privacy` (mostrati solo se `PUBLIC_TURNSTILE_SITEKEY` è impostata).

**Limite di verifica.** L'emulatore Firestore non applica App Check: l'enforcement e lo scambio reale con Google si vedono solo in produzione.

**Attivazione (ogni passo con conferma).**
1. Dashboard Cloudflare → Turnstile → nuovo widget, hostname `eventi-vicini.pages.dev`, modalità **Managed**: è quella coerente con il codice (`web/src/lib/firebase/appcheck.ts` usa `appearance: 'interaction-only'`, render esplicito, azione `appcheck`): il widget resta invisibile e compare in basso solo se Cloudflare chiede un'interazione. *Non-interactive* mostrerebbe sempre un riquadro; *Invisible* non permette di rispondere a una sfida. Si ottengono chiave pubblica e segreto.
2. Segreto (da `web/`, interattivo): `npx wrangler pages secret put TURNSTILE_SECRET --project-name eventi-vicini`. La chiave pubblica `PUBLIC_TURNSTILE_SITEKEY` va in `[vars]` di `web/wrangler.toml` (è la fonte delle variabili), poi commit e push.
3. Google Cloud → IAM → ruolo personalizzato con il solo permesso `firebaseappcheck.tokens.mint` (confermato dalla [documentazione dei permessi Firebase](https://firebase.google.com/docs/projects/iam/permissions)), assegnato a `eventi-vicini-reader`. Abilitare l'API *Firebase App Check* sul progetto. Un account dedicato non serve: la chiave starebbe comunque nei segreti dello stesso Worker.
4. Console Firebase → App Check → app web → *Provider personalizzato* (nessuna chiave da inserire: i token sono firmati dall'account di servizio).
5. Push. Monitoraggio per 7 giorni in console App Check → Firestore: richieste verificate / non verificate / obsolete. **Inizio monitoraggio: 3 novembre 2026 · fine: 10 novembre 2026. Enforcement NON attivo.** Verificato il 3 novembre: `POST /api/appcheck` con token finto → 403, senza corpo → 400, GET → 405; deploy `8afde540` (`80d372c`) attivo con `console.warn('appcheck:')` nel chunk servito. **T5 attivo e verificato il 3 novembre 2026** per deploy, rotta, widget Turnstile e scambio `exchangeCustomToken`: in produzione (browser dell'utente, incognito, dopo il login) `firebase-app-check-database` → `firebase-app-check-store` contiene la voce con chiave dell'app web e `value` con token ed `expireTimeMillis`; l'SDK salva il token solo dopo una risposta 200 di `/api/appcheck`. Resta da confermare solo la crescita delle metriche «verificate» (App Check → API → Cloud Firestore), che l'utente controlla nei giorni del monitoraggio.
6. Enforcement (ticket #13) solo se le non verificate sono quasi zero: attivato il 10 novembre 2026 (vedi sotto). Rollback: «Unenforce» in console (propagazione fino a circa 15 minuti, tempo documentato per l'attivazione; per la disattivazione è una stima prudente). Per disattivare tutto: svuotare `PUBLIC_TURNSTILE_SITEKEY` e ripubblicare.

### Enforcement (T6, ticket #13) — fatto il 10 novembre 2026
**Stato.** Enforcement di App Check attivo su **Cloud Firestore** dalle 10:20 del 10 novembre 2026. **Auth non applicato, per scelta** (anteprima, possibile upgrade a Identity Platform irreversibile: nessuna modifica senza decisione esplicita).

**Verifiche dopo 15 minuti.**
- Worker: eventi visibili sul sito. Il Worker legge via REST con il token OAuth dell'account di servizio, senza token App Check.
- Browser: preferito salvato da utente loggato (scrittura con token App Check).
- Pagina città senza cache (`/citta/ancona?v=2`): eventi visibili. Esclude che la lettura del Worker venisse da una cache precedente all'enforcement.
- Importer, dry-run `molise` (run 42793698879): **non prova nulla su Firestore**, perché `run.py` stampa gli eventi e termina prima di `_write` (nessuna connessione al database).
- Importer, **import reale** `molise` dopo l'enforcement (run 42794673840, 09:54 UTC): success in tutti i job; 10 letture, 2 scritture, 0 cancellazioni (confronto `manifest`); nessun `PERMISSION_DENIED` nel log. Il client firebase-admin con `FIREBASE_SERVICE_ACCOUNT` funziona quindi con l'enforcement attivo.

**Metriche prima dell'enforcement** (console App Check, Firestore): 15 richieste su 15 verificate (100%), 0 non verificate. Il campione è piccolo (poco traffico in produzione).

**Nota sulla documentazione.** Quella ufficiale dice solo che «some services» accettano le credenziali dell'account di servizio senza token App Check ([EnforcementMode](https://firebase.google.com/docs/reference/appcheck/rest/v1/EnforcementMode)) e non nomina Firestore: l'esenzione per Worker (REST con token OAuth) e importer è confermata dai fatti sopra, non dal testo ufficiale. Il primo import completo con l'enforcement è quello automatico dell'11 novembre 2026 (08:17 UTC): controllare che il riepilogo non riporti errori Firestore.

**Se un import fallisce con `PERMISSION_DENIED`.** Console Firebase → Security → App Check → Cloud Firestore → togliere l'enforcement (fino a circa 15 minuti), poi rilanciare l'import. Non aprire Firestore ad altre scritture nel frattempo.

**Firebase Auth.** Il supporto di App Check per Auth è in anteprima e potrebbe richiedere l'upgrade a Identity Platform (irreversibile, con limiti diversi dallo Spark): **non applicato per scelta** (10 novembre 2026); non attivarlo senza decisione esplicita.

**Vincoli.** Tutto gratis, nessuna carta. Se la console impedisce di creare la chiave (criterio dell'organizzazione `iam.disableServiceAccountKeyCreation`), fermarsi e chiedere: non esistono alternative gratuite equivalenti senza cambiare approccio.

## Altri punti aperti
- Amplificazione delle letture con chiavi sempre diverse: **rischio accettato** (#134, 22 dicembre 2026). `/api/events` a 100 km costa circa 85 letture a richiesta, circa 600 richieste per le 50.000 giornaliere; con 25 id nuovi circa 2.000 (calcoli, non misure). Le copie in cache restano servite fino a 2 giorni. Si riapre con un dominio proprio (rate limit) o con letture anomale nella console Firebase.
- Frequenza delle scritture: segnalazioni anonime con tetto di 200 al giorno (#133, 22 dicembre 2026; pubblicare la webapp e **poi** le regole). Ciclo proposta e ritiro e modifiche del profilo: **accettati**, richiedono un account. Il riuso del token App Check (30 minuti) non è verificabile in locale.
- `npm run test:reads` (budget di letture per rotta) gira in CI a ogni PR (job `reads`, #135): prima la home senza luogo era rimasta fuori budget dal 25 novembre 2026 (#110) senza che nessuno se ne accorgesse. È obbligatorio per il merge.
- Console Firebase/Google: provider attivi (solo Google e link email), domini autorizzati, restrizioni della chiave API (da lì dipende la sicurezza dell'admin, basata sull'email verificata).
- Token GitHub del Worker `scheduler/`: fine-grained, un solo repository, solo Actions: write.
- Rate limiting su `/api/*` e `/eventi/*`: richiede un dominio proprio sulla zona Cloudflare (non c'è su `pages.dev`). Vedi l'amplificazione delle letture qui sopra.
- Link via email: 5 invii al giorno sul piano Spark (documentazione, non verificato in produzione), **accettato** (#136, 22 dicembre 2026). A tetto raggiunto resta Google; per eliminare l'account si riprova il giorno dopo o si scrive al contatto. Si riapre se gli utenti segnalano errori di quota.
- Importer: allowlist degli host di biglietteria, limite di dimensione delle risposte, `persist-credentials: false` nei checkout senza push, action GitHub fissate per commit, Dependabot.
- `/citta/<slug>`: costa una lettura per ogni slug nuovo (cache 6 ore); non validabile sulla copertura perché le città con eventi ma fuori da `coverage` devono restare raggiungibili.
- Dipendenze: dev di `web/` con 6 vulnerabilità basse risolvibili solo con aggiornamenti major; `pytest` 8.4.2 (PYSEC-2026-1845, solo test). Da rivedere al prossimo aggiornamento maggiore.
- Importer, Modena: 0 eventi per `timed out (anche al secondo tentativo)` nei run del 31 ottobre e del 2 novembre 2026 (client `httpx` con `timeout=30`, Plone con `fullobjects=1`). La fonte è raggiungibile e ha 256 eventi futuri (pagina da 25 in circa 3 s da qui). `/citta/modena` dà 404 perché non c'è alcun evento con città Modena, mentre `/?luogo=modena` mostra quelli nel raggio. Da aprire come ticket a parte, nessuna correzione fatta.
- Sitemap: senza città per il Molise (limite di 500 eventi); `/regione/molise` risponde 200. Da valutare insieme al ticket su Modena.
- Mappa (Leaflet), errore in produzione: `Uncaught TypeError: Cannot read properties of undefined (reading '_leaflet_pos')` da `getCenter` → `_getCenterLayerPoint`, durante un evento della mappa (segnalato il 3 novembre 2026). Ipotesi, non verificata: un handler di `moveend`/`zoomend` chiama `getCenter()` dopo `map.remove()` o durante un'animazione al cambio pagina. Probabilmente è la stessa causa del test e2e `desktop.spec.ts` (mappa) instabile (race con `draw()` su `zoomend`). Da aprire come ticket a parte, nessuna correzione fatta.
- Ping `apis.google.com/js/gen_204` bloccato dalla CSP in circa 1 caricamento su 40: telemetria dello script di Google, il login non ne dipende; volutamente non autorizzato (il test e2e lo ignora, vedi `web/e2e/headers.spec.ts`).

## Strix: scansione dinamica da rifare
- **Quando.** Rifare la scansione (prima `scan2b`, poi `scan1`) dopo il 17 gennaio 2027, ore 14:26 (ora italiana), quando si azzera la finestra d'uso dell'abbonamento ChatGPT. In alternativa, a scelta di Andrea, con una chiave API a pagamento.
- **Dove.** Solo sul lab locale con emulatori, mai in produzione.
- **Prima di ogni scansione.** Riattivare il firewall del lab con `firewall.sh`: le regole iptables stanno in memoria e si perdono al riavvio di WSL. Il launcher `strix_run.sh` richiede `000` (connessione negata) verso Internet e verso la produzione.
- **Prerequisiti.** `jq` installato; esclusioni di porta Windows per 8080, 9099 e 9150 già riservate.
- **Risultati.** `strix_runs/` è in `.gitignore` e non va mai committata.
- **A fine scansione.** Ctrl+C del lab e verifica che risulti «chiuso».
- **Nel frattempo.** La copertura è data dai test e2e ostili (24 test, PR #153 e #154).
