# 0005 — Feed iCal per città: solo contenuti ridistribuibili

Data: 2026-12-23

## Contesto
`/citta/<slug>/calendario.ics` (#24) consegna dati di terzi a calendari che non controlliamo e che li conservano.

## Decisione
- Entrano: eventi con `sourceUrl` di una fonte con licenza aperta nota (`eventSource`), qualunque sia `source` (l'evento importato e poi modificato dall'admin diventa `manual` ma conserva `sourceUrl`), ed eventi della redazione senza `sourceUrl`.
- Fuori: proposte degli utenti (`source: 'user'`: /termini le autorizza «nell'agenda», non in calendari di terzi; /termini invariato), Ticketmaster (licenza non sublicenziabile, cache solo per periodi ragionevoli, rimozione entro 24 ore non garantibile nelle copie degli abbonati; nessuna clausola autorizza i feed), eventi con `sourceUrl` senza licenza in tabella, scraper senza `sourceUrl`, righe di bundle senza fonte, mostre lunghe (> 14 giorni), oltre 60 giorni.
- Ogni evento porta fonte, URL, licenza e link alla scheda. Mai il link ai biglietti (la deduplica copia quelli Ticketmaster su eventi comunali).
- Stessa lista della pagina città (tetto di 100 applicato prima dei filtri): nessuna lettura in più, ma nelle città dense il feed può coprire meno di 60 giorni.
- Lista vuota e incompleta, o Firestore in errore: 503, mai un calendario vuoto che cancellerebbe gli eventi agli abbonati.

## Conseguenze
Dove il comune non ha licenza nota (per esempio Modena) il feed può essere povero o vuoto. Gli eventi rimossi spariscono al rinfresco dell'abbonato; un file scaricato li conserva.

## Aperto
Fonti CC BY con clausola non commerciale (#163): seguono il sito.

## Alternative scartate
RSS/Atom; Ticketmaster senza link d'acquisto; tutte le fonti come sul sito; filtrare prima del tetto di 100 (una lettura in più).
