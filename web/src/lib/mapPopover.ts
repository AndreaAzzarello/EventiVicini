// Geometria dell'anteprima ancorata della mappa (da 960 px). Funzioni pure, in pixel del contenitore della mappa:
// EventsMap misura il DOM e Leaflet, qui si decide solo dove sta la scheda e di quanto va spostata la mappa.

export type Point = { x: number; y: number };
export type Size = { w: number; h: number };
export type Rect = { left: number; top: number; right: number; bottom: number };
/** Ingombro del marker attorno all'ancora: sopra, sotto e metà larghezza. */
export type Reach = { up: number; down: number; half: number };
export type Placement = { left: number; top: number; side: 'top' | 'bottom'; arrowX: number };

type Input = {
	/** Ancora (punta del pin o centro del cluster) nel contenitore. */
	point: Point;
	/** Dimensioni della scheda. */
	size: Size;
	/** Area dove la scheda può stare. */
	safe: Rect;
	/** Distanza tra il bordo del marker e la scheda (freccia compresa). */
	gap: number;
	reach?: Reach;
	/** Margine minimo della freccia dai bordi della scheda. */
	arrowInset?: number;
};

const NO_REACH: Reach = { up: 0, down: 0, half: 0 };

/** Porta `v` in [lo, hi]; se l'intervallo è vuoto vince `lo`. */
function clamp(v: number, lo: number, hi: number) {
	return hi < lo ? lo : Math.min(Math.max(v, lo), hi);
}

/** Sopra il marker se c'è posto, altrimenti sotto; sempre dentro l'area sicura. */
export function placePopover({ point, size, safe, gap, reach = NO_REACH, arrowInset = 0 }: Input): Placement {
	const above = point.y - reach.up - gap - size.h;
	const side = above >= safe.top ? 'top' : 'bottom';
	const raw = side === 'top' ? above : point.y + reach.down + gap;
	const top = clamp(raw, safe.top, safe.bottom - size.h);
	const left = clamp(point.x - size.w / 2, safe.left, safe.right - size.w);
	const arrowX = clamp(point.x - left, arrowInset, size.w - arrowInset);
	return { left, top, side, arrowX };
}

/**
 * Di quanto deve spostarsi il pin sullo schermo (positivo: a destra e in basso) perché marker e scheda stiano nell'area sicura.
 * Sposta il minimo; con più soluzioni sceglie la meno lontana. Per Leaflet: `panBy([-x, -y])`.
 */
export function panNeeded({ point, size, safe, gap, reach = NO_REACH }: Input): Point {
	const xLo = safe.left + reach.half;
	const xHi = safe.right - reach.half;
	const x = xHi < xLo ? (xLo + xHi) / 2 - point.x : clamp(point.x, xLo, xHi) - point.x;

	// y per cui la scheda sta sopra, e y per cui sta sotto; il marker resta sempre visibile.
	const ranges = [
		[safe.top + reach.up + gap + size.h, safe.bottom - reach.down],
		[safe.top + reach.up, safe.bottom - reach.down - gap - size.h]
	].filter(([lo, hi]) => lo <= hi);
	let y = 0;
	if (!ranges.some(([lo, hi]) => point.y >= lo && point.y <= hi)) {
		if (ranges.length) {
			const moves = ranges.map(([lo, hi]) => clamp(point.y, lo, hi) - point.y);
			y = moves.reduce((best, m) => (Math.abs(m) < Math.abs(best) ? m : best));
		} else {
			y = (safe.top + reach.up + safe.bottom - reach.down) / 2 - point.y;
		}
	}
	return { x, y };
}

type ZoomInput = {
	latlng: [number, number];
	/** Zoom finale. */
	zoom: number;
	/** Dimensioni della mappa. */
	size: Size;
	/** Area in cui il pin deve cadere al centro. */
	safe: Rect;
	/** Come `map.project` e `map.unproject`, iniettabili per il test. */
	project: (latlng: [number, number], zoom: number) => Point;
	unproject: (p: Point, zoom: number) => [number, number];
};

/** Centro da passare a `setView` perché, allo zoom finale, il pin cada al centro dell'area sicura. */
export function zoomTarget({ latlng, zoom, size, safe, project, unproject }: ZoomInput): [number, number] {
	const pin = project(latlng, zoom);
	const cx = (safe.left + safe.right) / 2;
	const cy = (safe.top + safe.bottom) / 2;
	return unproject({ x: pin.x + size.w / 2 - cx, y: pin.y + size.h / 2 - cy }, zoom);
}

/**
 * Area in cui deve cadere il pin dopo «Zoom qui»: ciò che resta libero sopra la scheda (popover sopra il marker, `wide`) o sopra il pannello dal basso.
 * Se la scheda lascia meno di nulla (area vuota o rovesciata, per esempio un pannello alto quanto la mappa) si ripiega sull'area sicura intera.
 */
export function zoomArea({ safe, reach, size, mapH, gap, wide }: { safe: Rect; reach: Reach; size: Size; mapH: number; gap: number; wide: boolean }): Rect {
	let free: Rect = { ...safe, top: safe.top + reach.up, bottom: safe.bottom - reach.down };
	if (wide) free = { ...free, top: free.top + gap + size.h };
	else free = { ...free, bottom: Math.min(free.bottom, mapH - size.h - reach.down) };
	return free.top >= free.bottom ? { ...safe } : free;
}
