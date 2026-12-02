// Misure delle bolle della mappa dell'Italia (ItalyMap.svelte): puro, così si prova senza browser.

/** Bersaglio minimo: nessuna bolla scende sotto questa misura. */
export const BUBBLE_MIN = 44;
/** Tetto: oltre, le bolle grandi coprirebbero le regioni vicine. */
export const BUBBLE_MAX = 84;
/** Comune singolo e gruppo di comuni (non dipendono dal numero di eventi). */
export const BUBBLE_COMUNE = 44;
export const BUBBLE_CLUSTER = 52;
/** Oltre questa misura l'anello passa da 2 a 3 px. */
export const BUBBLE_RING_ABOVE = 64;

/** Diametro in px di una bolla regione: l'area cresce con gli eventi (diametro ∝ √n), tra BUBBLE_MIN e BUBBLE_MAX. */
export function bubbleSize(n: number): number {
	const events = Number.isFinite(n) && n > 0 ? n : 0;
	return Math.round(Math.min(BUBBLE_MAX, BUBBLE_MIN + Math.sqrt(events)));
}

/** zIndexOffset di Leaflet: le bolle piccole stanno sopra le grandi. Il moltiplicatore supera la differenza di z-index dovuta alla posizione verticale (Leaflet usa la y in pixel). */
export function bubbleZ(size: number): number {
	return (BUBBLE_MAX + 1 - size) * 1000;
}
