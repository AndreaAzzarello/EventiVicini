# Contatti e richieste di rimozione

## Punto di contatto unico

**eventivicini.info@gmail.com**. È l'indirizzo già mostrato in `/privacy` e `/termini` (variabile `CONTACT_EMAIL`, valorizzata in `web/wrangler.toml`, con ripiego in `web/src/lib/server/legal.ts`) e in `SECURITY.md`. Nei componenti l'indirizzo non si scrive a mano: si usa `CONTACT_EMAIL`.

Il repository è pubblico: nei ticket, nelle PR e nei documenti non vanno dati personali di chi scrive.

## Richieste di rimozione di un contenuto

Il canale vale per i titolari dei contenuti pubblicati: per esempio Ticketmaster per concerti e spettacoli, il Comune o l'ente che ha pubblicato l'evento, chi ha i diritti su un testo o un'immagine. Il testo pubblico è in `/termini` (sezione «Richieste di rimozione»).

- **Come**: email al punto di contatto.
- **Oggetto**: «Rimozione contenuto EventiVicini».
- **Cosa indicare**: il link della pagina dell'evento su Eventi Vicini e, se serve, il motivo.
- **Tempi**: presa in carico e rimozione entro 24 ore dalla richiesta; poi una risposta di conferma.

### Cosa succede dopo la richiesta

Procedimento manuale, quello che oggi è vero:

1. Si verifica la richiesta e si individua l'evento dal link.
2. Si elimina l'evento da `/admin`.
3. La pagina di dettaglio sparisce entro circa 1 ora (cache del Worker); le liste e la mappa, al prossimo import (i bundle si riscrivono a ogni import).
4. **Limite noto**: l'import quotidiano legge di nuovo le fonti e può ricreare l'evento. Dopo ogni import si ricontrolla e, se è ricomparso, si elimina di nuovo, finché non sarà chiusa la issue «Rimozione persistente: esclusione dall'import e dai bundle».
5. Si risponde a chi ha scritto, confermando la rimozione.

Se la richiesta riguarda **tutti gli eventi di una fonte** (per esempio un Comune), si sospende la fonte e si usa `tools/importer/rimuovi_fonte.py`: procedura in [importer.md](importer.md). Così l'import non li ripubblica.

Non si copiano email o dati del richiedente in issue, PR o file del repository.

## Segnalazioni di contenuti illegali, falsi o con dati personali

Chiunque, anche senza account, usa «Segnala questo evento» nella pagina dell'evento. Ogni segnalazione è esaminata a mano e la decisione è motivata (DSA, artt. 16 e 17). Il procedimento è descritto in `/termini` («Segnalare un contenuto», «Decisioni e motivazioni»).

## Segnalazioni di sicurezza

Non aprire una issue pubblica: vedi `SECURITY.md`.

## Bozze di email alle fonti

Le bozze per chiedere autorizzazioni o chiarimenti ai Comuni e ai fornitori dei loro siti sono nella cartella `docs/contatti/`.
