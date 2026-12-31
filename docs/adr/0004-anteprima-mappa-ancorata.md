# 0004 — Anteprima della mappa ancorata al marker da 960 px

Data: 2026-12-03

## Contesto
`MapSheet` (anteprima di un pin o di un gruppo) stava fissata in basso a sinistra della mappa: da 960 px non era associata al marker cliccato, poteva stare lontana da esso o coprirlo dopo «Zoom qui», e su alcuni pin vicini al bordo la mappa risultava tagliata a sinistra. Resta valida la scelta di tenerla fuori da Leaflet (nota del vault `eventivicini-anteprima-mappa-fuori-da-leaflet`).

## Decisione
- Da 960 px `MapSheet` è un popover ancorato al pin o al cluster cliccato, con una freccia (`--space-2`) verso il marker. Sotto 960 px resta il pannello dal basso. Il componente è sempre quello Svelte, nel template di `EventsMap`: niente `L.popup`.
- `EventsMap` salva l'ancora (latlng e ingombro del marker) in `sel`, ricalcola la posizione con `latLngToContainerPoint` su `move`, `zoomend` e ridimensionamento, e nasconde la scheda (`visibility`) da `zoomstart` a `zoomend`.
- La geometria sta in `lib/mapPopover.ts` (funzioni pure, con test): `placePopover` (sopra se c'è posto, altrimenti sotto, dentro l'area sicura), `panNeeded` (spostamento minimo della mappa) e `zoomTarget` (centro per cui il pin cade al centro dell'area libera dopo lo zoom).
- Area sicura = mappa meno `--space-3`, meno controllo zoom e attribuzione in alto, meno il pannello della scheda evento. All'apertura, se la scheda non entra, la mappa si sposta del minimo (`--dur-view`, 0 con movimento ridotto). Se un pan dell'utente porta l'ancora fuori dall'area sicura la scheda si chiude, senza spostare il focus.
- «Apri scheda» da 960 px chiude il popover; l'anello resta sul marker finché il pannello è aperto (`highlighted`) e, se il pin finisce sotto il pannello, la mappa si sposta.
- Rete di sicurezza: `scrollLeft` e `scrollTop` di `.wrap` e del contenitore Leaflet si rimettono a 0.

## Alternative scartate
- `L.popup`: torna il legame con il ciclo di vita dei marker (bug #15) e Leaflet non conosce il pannello della scheda evento.
- Popover con una libreria di posizionamento (dipendenza nuova, più byte) per un calcolo di poche righe.
- Escludere i controlli della mappa come rettangoli esatti dall'area sicura: più codice per pochi pixel; si esclude la fascia in alto.

## Conseguenze
- Nessuna lettura Firestore, nessuna dipendenza, nessuno storage nel browser (`cookies.ts` invariato).
- La causa del taglio a sinistra non è stata riprodotta in questa sessione: il popover sta sempre dentro la mappa e l'azzeramento dello scroll copre il caso in cui fosse un `focus`/`scrollIntoView` su un elemento fuori area.

## Aggiornamento 2026-12-31
La soglia non è più solo 960 px: vale `WIDE` in `web/src/lib/motion.ts` (anche 940–959 px se alto almeno 500, iPhone Duo). Vedi `DESIGN.md`, «Layout largo e altezze basse».
