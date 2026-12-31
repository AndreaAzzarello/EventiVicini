# 0003 — Scheda evento sovrapposta con shallow routing e mappa dell'Italia; tile OSM invariate

Data: 2026-12-02

## Contesto
Sessione F («mappa e percorso utente»): si vuole aprire un evento senza perdere lista, filtri e mappa, e aiutare la prima scelta del luogo su desktop. Vincoli: Firebase Spark (letture contate), nessun servizio a pagamento, nessun cookie o storage nuovo.

## Decisione
- La scheda è un componente nel layout (`EventPanel`) pilotato da `page.state.event` (shallow routing, `pushState`). L'evento passa **già in memoria** dalla lista o dalla mappa: nessuna `preloadData`, nessuna lettura. Il corpo è condiviso con la pagina `/eventi/[slug]` (`EventDetail`), che resta la pagina con SEO e link diretti.
- Da 960 px pannello non modale a destra; sotto, pannello modale dal basso. «Indietro» chiude; un altro evento sostituisce la voce di cronologia.
- Da 1024 px lista (380 px) e mappa affiancate in home, città e regione; mappa dell'Italia (bolle per regione, poi comuni) nella scelta del luogo, dai dati di copertura già in cache.
- Tile: restano quelle pubbliche di OpenStreetMap (raster, attribuzione, uso moderato). La scelta di tile alternative si rinvia finché il traffico non la richiede.

## Alternative scartate
- `preloadData` di `/eventi/[slug]` all'apertura: una richiesta (e potenzialmente una lettura Firestore) per scheda, senza vantaggio: i dati sono già lì.
- Scheda modale ovunque: su desktop impedisce di usare lista e mappa mentre si legge.
- Layout a schermo intero con scroll interno: doppio scroll, footer irraggiungibile, più lavoro di accessibilità.
- PMTiles su Pages o OpenFreeMap (MapLibre ≈200 KB): dipendenza e peso nuovi, non necessari ora; R2 richiede un metodo di pagamento.

## Conseguenze
- Cambiando filtro con la scheda aperta, la voce di cronologia viene sostituita dalla home (la scheda si chiude): un «Indietro» in più.
- Le pagine della regione elencano comuni, non eventi: la mappa lì mostra i comuni.

## Aggiornamento 2026-12-31
La soglia non è più solo 960 px: vale `WIDE` in `web/src/lib/motion.ts` (anche 940–959 px se alto almeno 500, iPhone Duo). Vedi `DESIGN.md`, «Layout largo e altezze basse».
