import { cubicOut } from 'svelte/easing';

// Durate di svelte/transition: i valori stanno solo in tokens.css (--dur, --dur-view), qui si leggono; vedi DESIGN.md «Movimento».
export type MotionToken = '--dur' | '--dur-view';

/** Da «150ms» o «0.25s» ai millisecondi; 0 se non è una durata. */
export function parseMs(value: string): number {
	const m = value.trim().match(/^(\d*\.?\d+)(ms|s)$/);
	if (!m) return 0;
	return Math.round(Number(m[1]) * (m[2] === 's' ? 1000 : 1));
}

/** Durata del token in ms; 0 con prefers-reduced-motion (letto a ogni chiamata, segue la preferenza a runtime). */
export function motionMs(token: MotionToken): number {
	if (matchMedia('(prefers-reduced-motion: reduce)').matches) return 0;
	return parseMs(getComputedStyle(document.documentElement).getPropertyValue(token));
}

/**
 * Soglia del layout largo: lista e mappa affiancate, popover sulla mappa, scheda evento a destra. Da 960 px sempre; da 940 solo se
 * alto almeno 500 (iPhone Duo aperto in orizzontale, 951×585; i Pro Max sdraiati, 956 ma bassi, restano al selettore).
 * Il CSS non legge una costante: la stessa query è ripetuta nei componenti e design.test.ts controlla che coincidano.
 */
export const WIDE = '(min-width: 960px), (min-width: 940px) and (min-height: 500px)';

/**
 * Transizione della scheda mappa: sotto 960 px sale/scende dal bordo basso (transform), da 960 px si dissolve (opacity).
 * `instant` azzera la durata (es. mentre la mappa è in trascinamento o zoom).
 */
export function sheet(node: Element, { token = '--dur', instant }: { token?: MotionToken; instant?: () => boolean } = {}) {
	const wide = matchMedia(WIDE).matches;
	return {
		duration: instant?.() ? 0 : motionMs(token),
		easing: cubicOut,
		css: (t: number, u: number) => (wide ? `opacity: ${t}` : `transform: translateY(${u * 100}%)`)
	};
}
