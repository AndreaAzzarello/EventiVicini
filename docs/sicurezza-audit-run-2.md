# Audit di sicurezza run-2

Issue #14, parte di #7. Data: 8 dicembre 2026. Ambito: i tre esiti del run-1 (`docs/sicurezza-prossimi-passi.md`): quota di lettura tramite il Worker, lettura diretta di Firestore con la chiave web pubblica, scritture abusive. Solo codice e test locali, contro gli emulatori: nessuna richiesta alla produzione e nessuna modifica alle regole di Firestore.

## Come leggere le prove

- **E**: test eseguito sull'emulatore Firestore.
- **U**: test unitario (fetch simulato, nessuna rete).
- **N**: non verificabile in locale. Va nei limiti, non tra le prove.
- **Eseguita nel run-2**: lanciata dal titolare l'8 dicembre 2026, con l'output ricevuto.
- **Esistente, non rieseguita**: il test c'è nel repository ma non è stato lanciato in questo run; vale come indicazione, non come prova del run-2.
- **Storica**: verifica in produzione di un run precedente, citata per memoria.

Esecuzioni del run-2:

| Comando | Esito |
|---|---|
| `npm test` in `firebase/` (regole, emulatore) | 233 passati, 1 fallito: un errore nel test nuovo (lettura del documento fuori dalla callback); corretto e rilanciato, tutto verde, `audit-run2.test.js` 12 su 12 |
| `npm run check`, `npm run lint`, `npm test` in `web/` | verdi |
| `npm run test:reads` in `web/` | prima esecuzione: un solo caso fallito, «/ (senza luogo)», con 2 richieste contro un budget di 1 (causa e correzione in «Esito 1»). Dopo il riallineamento del budget: **20 passati su 20**; la home senza luogo fa 2 letture sul seed e 2 richieste (budget 2); i 4 casi nuovi sono verdi |
| `npx playwright test e2e/closed-reads.spec.ts --project=mobile`, con emulatori auth e firestore | **5 passati su 5**: lettura diretta di `events/seedJazz`, `coverage/emilia-romagna`, `bundles/coverage`, `stats/emilia-romagna_2026-11` senza credenziali negata (con e senza chiave web), e le pagine pubbliche non leggono Firestore dal browser |
| `npm run lint` e `npm run check` in `web/` (dopo la modifica a `reads.emulator.test.ts`) | puliti |

## Sintesi

| Esito | Stato | In una riga |
|---|---|---|
| 1. Quota di lettura tramite il Worker | **mitigato, aperto nel complesso** | Ogni richiesta ha un tetto di letture e le risposte stanno in cache, ma chi varia le chiavi a ogni richiesta aggira la cache. Il rate limit richiede un dominio proprio |
| 2. Lettura diretta con la chiave web | **risolto per le letture** | Le regole negano elenchi, query di gruppo e documenti altrui, provato sull'emulatore |
| 3. Scritture abusive | **mitigato, residuo accettato** | Tetti per account (200 preferiti, 100 modifiche al giorno, 5 proposte in attesa), App Check in enforcement e 200 segnalazioni al giorno in tutto (22 dicembre 2026). Proposte e profilo senza limite di ritmo. Il riuso del token App Check non è verificabile in locale |

#7 resta aperta: gli esiti 1 e 3 hanno punti aperti.

## Esito 1: quota di lettura tramite il Worker

**Che cosa dice il codice.**
- Le letture passano dal Worker con l'account di servizio. Cache in memoria e nella Cache API (`cached` in `web/src/lib/server/firestore.ts`), anche per il «non trovato».
- Le liste vengono dai bundle: una lettura per cella o città. Raggi fissi e griglia di circa 5 km, al massimo 150 celle per richiesta.
- `/api/events?ids=` accetta al massimo 25 id (`MAX_IDS`). Id e slug sono validati prima di leggere.
- Dopo un 429 il Worker non rilegge fino allo scadere del blocco (`blockedUntil`) e serve la copia in cache.

**Prove.**
- E, eseguita (20 su 20): `reads.emulator.test.ts` (`npm run test:reads`).
  - 4 casi nuovi: due chiamate `ids` con 25 id diversi sommano 2 richieste e 50 letture, e la stessa richiesta ripetuta costa 0; 26 id danno 400 e 0 richieste; `/eventi/<id inesistente>` costa 1 lettura e la ripetizione 0.
  - Il budget per rotta a freddo del resto delle pagine.
- U, eseguita: `npm test` in `web/` (tra gli altri, il tetto di 25 id in `events.test.ts`).

**Il caso fallito.** «/ (senza luogo)» fa 2 richieste, non 1. Non è una regressione di sicurezza: dal 25 novembre 2026 (commit `804ba71`, #110) la home senza luogo legge anche il bundle `weekend` per la fascia «Questo weekend», e `docs/quote-firestore.md` documenta quel costo («1 lettura per versione o per 3 ore»). Quel commit non ha aggiornato il budget in `reads.emulator.test.ts`. In questo run il budget delle richieste è stato portato da 1 a 2 (le letture restano 2). Rieseguito: la home senza luogo fa 2 letture sul seed e 2 richieste, dentro il budget.

**Buco di controllo.** `test:reads` non gira in nessun workflow di CI: il controllo sul costo delle letture è rimasto rosso dal 25 novembre senza che nessuno lo vedesse.

**Perché non è «risolto».** La cache protegge dalle richieste ripetute, non da chi cambia chiave a ogni richiesta. Calcolo (non misura): con 25 id nuovi per richiesta, circa 2.000 richieste bastano a esaurire le 50.000 letture giornaliere del piano Spark. Per il dettaglio evento con id nuovi serve una richiesta per ogni lettura. Il tetto per richiesta lo limita, non lo elimina.

**Fuori ambito.** Un rate limit su `/api/*` e `/eventi/*` richiede un dominio proprio sulla zona Cloudflare (non c'è su `pages.dev`): è già tra i punti aperti di #7. Issue proposta: «Amplificazione delle letture con id casuali».

**Aggiornamento del 22 dicembre 2026 (#134): rischio accettato, nessun codice.**
- Caso peggiore: `/api/events` a 100 km con coordinate sempre diverse costa circa 85 letture a richiesta, quindi circa 600 richieste esauriscono le 50.000 del giorno (calcolo, non misura). Con 25 id nuovi ne servono circa 2.000.
- A quota esaurita restano servite le copie in cache (memoria dell'isolate e Cache API, per data center) fino a 2 giorni; il resto va in errore fino al reset. La quota è la stessa dell'importer.
- Scartati: binding `ratelimits` (non è tra quelli supportati da Pages), Worker separato, tetto in memoria (vale per isolate, non ferma l'abuso).
- Si riapre se c'è un dominio proprio (rate limit di Cloudflare) oppure se la console Firebase mostra letture anomale.

## Esito 2: lettura diretta di Firestore con la chiave web pubblica

**Che cosa dice il codice** (`firebase/firestore.rules`). `events`, `coverage`, `bundles` e `stats` si leggono solo come admin; `users`, `limits` e `favorites` solo dal proprietario; `submissions` dal proprietario o dall'admin; `reports` solo dall'admin; tutto il resto è chiuso.

**Prove.**
- E, eseguita: `firebase/test/audit-run2.test.js` (nuovo).
  - L'elenco intero di `users`, `limits`, `reports` e `submissions` è negato ad anonimi e utenti.
  - I documenti altrui non si leggono nemmeno per id.
  - Una query sulle proprie proposte passa; filtrata sull'`ownerId` di un altro è negata.
  - `collectionGroup('favorites')` è negata ad anonimi e utenti; i preferiti di un altro no, i propri sì.
- E, eseguita: `firebase/test/rules.test.js`: lettura chiusa su `events`, `coverage`, `bundles`, `stats`, anche con query di elenco.
- E2E, eseguita (5 su 5): `web/e2e/closed-reads.spec.ts`. La lettura REST di `events`, `coverage`, `bundles` e `stats` senza credenziali, con e senza `?key`, risponde 403, e le pagine pubbliche non leggono Firestore dal browser. È la prova del percorso REST con la chiave.
- Storica: verifica in produzione del 3 novembre 2026 (REST anonimo con e senza chiave: 403 su `events`, `bundles`, `coverage`, `stats`).

**Esito.** Risolto per le letture: nessuna lettura diretta riesce con la chiave web pubblica. Resta il costo indiretto: nelle regole le chiamate `get()`, `exists()` e `getAfter()` si pagano come letture (pagina dei prezzi di Firestore); la documentazione dell'edizione Enterprise precisa che si pagano anche quando le regole rifiutano la richiesta. Vale per le richieste che arrivano alla valutazione delle regole (vedi esito 3 per App Check).

## Esito 3: scritture abusive (preferiti, proposte, segnalazioni)

**Che cosa dice il codice.**
- Preferiti: al massimo 200 e 100 modifiche al giorno per account, con contatori in `limits/{uid}` che non si cancellano dal client.
- Proposte: al massimo 5 in attesa, con il contatore nello stesso batch.
- Segnalazioni (`reports`): aperte a chiunque, anche senza account; solo validazione dei campi e `exists()` sull'evento, nessun tetto.
- App Check: il Worker emette il token solo dopo una verifica Turnstile riuscita, monouso, durata 30 minuti; enforcement attivo su Firestore dal 10 novembre 2026 (non su Auth, per scelta).

**Prove.**
- E, eseguita: `rules.test.js`, `limits.test.js`, `hardening.test.js` (tutti i test delle regole verdi): tetti di preferiti e proposte, limite giornaliero e suo reset UTC, concorrenza dei contatori, cancellazione e ricreazione del profilo, validazione di URL e lunghezze.
- E, eseguita, caratterizzazione: `audit-run2.test.js`, casi «residuo aperto»:
  - 20 segnalazioni anonime di fila sullo stesso evento sono tutte accettate;
  - 10 cicli proposta e ritiro sono accettati, e il contatore resta a 0 (il tetto di 5 contemporanee regge, il ritmo no);
  - 50 modifiche del profilo di fila sono accettate.
  - Documentano ciò che le regole ammettono oggi, non un obiettivo. Quando si aggiungerà un limite andranno riscritti insieme alla regola.
- E, eseguita: il tetto di 5 proposte regge anche inviandole di fila (stesso file).
- U, eseguita: `appcheck.test.ts` (nessun token senza Turnstile valido; lo stesso token Turnstile due volte dà 403; durata del token 1800 secondi) e `favLimits.test.ts` (contatori lato client).
- Esistente, non rieseguita: e2e `favorites-limit`, `appcheck-errore`, `report`.
- Storica: enforcement di App Check su Firestore del 10 novembre 2026 (15 richieste su 15 verificate nel monitoraggio, import reale senza `PERMISSION_DENIED`).

**Che cosa dicono e non dicono i casi «residuo aperto».** L'emulatore non applica App Check. In produzione l'enforcement è attivo su Firestore per tutte le scritture dal client, segnalazioni anonime comprese: chi scrive deve presentare un token App Check. I casi sopra mostrano quindi che cosa ammettono le regole da sole, non che cosa riesce in produzione.

**Il residuo in produzione (N, non verificato).**
- Un passaggio di Turnstile dà un token valido 30 minuti. Il token è emesso per l'app (`app_id`, `web/src/lib/server/appcheck.ts` riga 45), non per un utente né per una singola scrittura, e Firebase Auth non è sotto App Check: da verificare in produzione se lo stesso token si riusa per molte scritture, anche con account diversi.
- Se è così, nessuna regola limita il ritmo di segnalazioni anonime, ciclo proposta e ritiro, modifiche del profilo.
- Impatto: ogni segnalazione o modifica consuma quota di scrittura (20.000 al giorno, condivisa con l'importer, che ne usa fino a 15.000 per il suo tetto `--max-writes`). Le segnalazioni valutano anche `exists()` sull'evento, quindi una lettura per tentativo; se quelle rifiutate da App Check consumino letture è N.
- Account: i tetti valgono per account. La documentazione di Firebase Authentication (pagina dei limiti) indica per il piano Spark un massimo di 5 email di accesso con link al giorno (nota: limite «cambiato di recente», oltre serve un metodo di pagamento). Non è verificato in produzione. Se vale, creare molti account tramite link email non è praticabile in grande numero; il rischio opposto è che pochi accessi bastino a esaurire il tetto e a bloccare gli accessi legittimi, e che l'accesso con Google resti l'unico canale. Va verificato in produzione e valutato a parte.

**Perché «mitigato per utente, aperto nel complesso».** I tetti sono per account e non esiste un tetto di ritmo complessivo su segnalazioni anonime, ciclo proposta e ritiro e modifiche del profilo. Issue proposta: «Limiti di frequenza su segnalazioni anonime e ciclo delle proposte». Le correzioni vanno trattate in una issue a parte: questo run non tocca le regole.

**Aggiornamento del 22 dicembre 2026 (#136): link via email mantenuto, limite accettato.**
- Con 5 email al giorno (documentazione, non verificato in produzione), a tetto raggiunto non si entra con il link fino al giorno dopo; resta Google.
- Vale anche per «Elimina account e dati»: chi è entrato via email e non ha un accesso recente non riceve il link di conferma. Il messaggio dice di riprovare il giorno dopo o di chiedere la cancellazione all'email di contatto.
- Si riapre se gli utenti segnalano errori di quota.

**Aggiornamento del 22 dicembre 2026 (#133).**
- Segnalazioni anonime: al massimo 200 al giorno in tutto (id `AAAAMMGG_0…199`, regole). Chi abusa può riempire i posti fino a mezzanotte UTC; resta l'email di contatto. Restano le letture di `exists()` su eventi inesistenti con posti liberi.
- Ciclo proposta e ritiro e modifiche del profilo: **residuo accettato**, richiedono un account che si può disabilitare. La quota di scrittura quindi non è protetta del tutto.
- Prove sull'emulatore: `audit-run2.test.js` e `rules.test.js`.

## Limiti dichiarati: che cosa non è verificabile senza produzione

- **App Check**: l'emulatore Firestore non applica App Check. L'enforcement reale e lo scambio con Google si vedono solo con le metriche della console in produzione.
- **Riuso del token App Check**: un token emesso vale 30 minuti; se si riusa per molte scritture, anche con account diversi, non si prova in locale.
- **Richieste rifiutate da App Check**: se consumino letture o scritture di quota non è verificabile in locale.
- **Limite delle email di accesso**: il tetto di 5 email al giorno per l'accesso con link sul piano Spark viene dalla documentazione di Firebase Authentication; non verificato in produzione.
- **Turnstile**: i test usano risposte simulate. Il comportamento reale (sfide, falsi positivi, chiavi di produzione) non è verificato qui.
- **Quota reale del piano Spark**: i test contano i documenti restituiti dal server, non la fatturazione. Che Firestore addebiti i documenti mancanti di un `batchGet` e il 404 di una lettura singola è assunto dalla documentazione, non verificato. Il numero 25 più 25 uguale 50 lo produce il contatore del test.
- **Letture delle regole**: costo di `get()`, `exists()` e `getAfter()` in produzione, verificato solo dalla documentazione.
- **Esito 2 in produzione**: le prove del run-2 sono sull'emulatore; la chiusura delle letture in produzione resta quella storica del 3 novembre 2026.
- **Chiave dell'account di servizio**: la sicurezza della chiave e della sua rotazione è procedurale e non è oggetto di test.
- **Firebase Auth** senza App Check: non applicato per scelta (possibile upgrade irreversibile a Identity Platform).

## Voci aperte dopo il run-2

1. Amplificazione delle letture con id casuali (esito 1): #134, rischio accettato il 22 dicembre 2026.
2. Frequenza di segnalazioni anonime, ciclo proposta e ritiro, modifiche del profilo (esito 3): #133, tetto sulle segnalazioni; il resto accettato il 22 dicembre 2026.
3. `test:reads` fuori dalla CI (esito 1).
