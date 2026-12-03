import { describe, expect, it } from 'vitest';
import { panNeeded, placePopover, zoomArea, zoomTarget } from './mapPopover';

const safe = { left: 16, top: 16, right: 784, bottom: 584 };
const size = { w: 300, h: 200 };
const base = { size, safe, gap: 12 };

describe('placePopover', () => {
	it('sta sopra l’ancora se c’è posto, centrata', () => {
		const p = placePopover({ ...base, point: { x: 400, y: 400 } });
		expect(p).toEqual({ left: 250, top: 188, side: 'top', arrowX: 150 });
	});

	it('conta l’ingombro del marker sopra l’ancora', () => {
		const p = placePopover({ ...base, point: { x: 400, y: 400 }, reach: { up: 39, down: 0, half: 16 } });
		expect(p.top).toBe(400 - 39 - 12 - 200);
	});

	it('va sotto se sopra non c’è posto', () => {
		const p = placePopover({ ...base, point: { x: 400, y: 100 }, reach: { up: 24, down: 24, half: 24 } });
		expect(p.side).toBe('bottom');
		expect(p.top).toBe(100 + 24 + 12);
	});

	it('resta dentro l’area sicura ai bordi e la freccia segue l’ancora', () => {
		const left = placePopover({ ...base, point: { x: 20, y: 400 }, arrowInset: 24 });
		expect(left.left).toBe(16);
		expect(left.arrowX).toBe(24);
		const right = placePopover({ ...base, point: { x: 780, y: 400 }, arrowInset: 24 });
		expect(right.left).toBe(784 - 300);
		expect(right.arrowX).toBe(300 - 24);
	});

	it('non esce in basso quando va sotto', () => {
		const p = placePopover({ ...base, point: { x: 400, y: 300 }, size: { w: 300, h: 400 } });
		expect(p.side).toBe('bottom');
		expect(p.top).toBeGreaterThanOrEqual(safe.top);
		expect(p.top + 400).toBeLessThanOrEqual(safe.bottom);
	});

	it('una scheda più larga dell’area si allinea a sinistra', () => {
		const p = placePopover({ ...base, size: { w: 900, h: 100 }, point: { x: 400, y: 300 } });
		expect(p.left).toBe(16);
	});
});

describe('panNeeded', () => {
	const reach = { up: 39, down: 0, half: 16 };

	it('nessuno spostamento se tutto entra', () => {
		expect(panNeeded({ ...base, point: { x: 400, y: 400 }, reach })).toEqual({ x: 0, y: 0 });
	});

	it('porta dentro un pin vicino al bordo sinistro', () => {
		expect(panNeeded({ ...base, point: { x: 10, y: 400 }, reach })).toEqual({ x: 22, y: 0 });
	});

	it('porta dentro un pin vicino al bordo destro', () => {
		expect(panNeeded({ ...base, point: { x: 790, y: 400 }, reach }).x).toBe(784 - 16 - 790);
	});

	it('sceglie lo spostamento più breve quando né sopra né sotto c’è posto', () => {
		// scheda da 200: sopra serve y ≥ 267, sotto y ≤ 372 (e ≥ 55): y = 300 va già bene
		expect(panNeeded({ ...base, point: { x: 400, y: 300 }, reach }).y).toBe(0);
		const tall = { w: 300, h: 380 };
		// sopra y ≥ 447 (e ≤ 584), sotto y ≤ 192 (e ≥ 55): da 300 si sale a 192 (−108) o si scende a 447 (+147)
		expect(panNeeded({ size: tall, safe, gap: 12, point: { x: 400, y: 300 }, reach }).y).toBe(-108);
	});

	it('una scheda troppo alta per l’area centra il marker', () => {
		const out = panNeeded({ size: { w: 300, h: 700 }, safe, gap: 12, point: { x: 400, y: 100 }, reach });
		expect(out.y).toBe((16 + 39 + 584) / 2 - 100);
	});
});

describe('zoomTarget', () => {
	// Proiezione di prova: 1 grado = 10 pixel per zoom intero
	const project = ([lat, lng]: [number, number], z: number) => ({ x: lng * 10 * z, y: lat * 10 * z });
	const unproject = (p: { x: number; y: number }, z: number): [number, number] => [p.y / (10 * z), p.x / (10 * z)];
	const map = { w: 800, h: 600 };

	it('con area sicura centrata il centro è il pin', () => {
		const c = zoomTarget({ latlng: [40, 10], zoom: 2, size: map, safe: { left: 0, top: 0, right: 800, bottom: 600 }, project, unproject });
		expect(c[0]).toBeCloseTo(40);
		expect(c[1]).toBeCloseTo(10);
	});

	it('con area sicura spostata il pin cade al suo centro', () => {
		const safeArea = { left: 0, top: 300, right: 800, bottom: 600 };
		const z = 2;
		const center = zoomTarget({ latlng: [40, 10], zoom: z, size: map, safe: safeArea, project, unproject });
		// posizione del pin nel contenitore = mondo(pin) − mondo(centro) + metà mappa
		const pin = project([40, 10], z);
		const ctr = project(center, z);
		expect(pin.x - ctr.x + map.w / 2).toBeCloseTo(400);
		expect(pin.y - ctr.y + map.h / 2).toBeCloseTo(450);
	});
});

describe('zoomArea', () => {
	const reach = { up: 39, down: 0, half: 16 };
	const area = { left: 12, top: 12, right: 388, bottom: 388 };

	it('con il pannello dal basso il pin sta sopra il pannello', () => {
		const f = zoomArea({ safe: area, reach, size: { w: 376, h: 180 }, mapH: 400, gap: 12, wide: false });
		expect(f).toEqual({ left: 12, top: 51, right: 388, bottom: 220 });
	});

	it('con il popover (da 960 px) il pin sta sotto la scheda', () => {
		const f = zoomArea({ safe: area, reach, size: { w: 300, h: 150 }, mapH: 400, gap: 12, wide: true });
		expect(f.top).toBe(12 + 39 + 12 + 150);
		expect(f.bottom).toBe(388);
	});

	it('pannello alto quanto la mappa: ripiega sull’area sicura, mai un’area rovesciata', () => {
		const f = zoomArea({ safe: area, reach, size: { w: 376, h: 390 }, mapH: 400, gap: 12, wide: false });
		expect(f).toEqual(area);
		const c = zoomTarget({ latlng: [40, 10], zoom: 2, size: { w: 400, h: 400 }, safe: f, project: ([la, ln], z) => ({ x: ln * 10 * z, y: la * 10 * z }), unproject: (p, z) => [p.y / (10 * z), p.x / (10 * z)] });
		expect(c.every(Number.isFinite)).toBe(true);
	});
});
