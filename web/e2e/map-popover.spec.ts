import { expect, test, type Locator, type Page } from '@playwright/test';
import { pickFirstEvent } from './helpers';

// Anteprima della mappa da 960 px: popover ancorato al pin o al cluster (MapSheet con `placement`). Gira solo sul progetto desktop.
// Da 960 px un pin singolo apre la scheda a fianco: il popover compare per più eventi nello stesso luogo, quindi si cerca un cluster.
// Il seed (scripts/seed-events.mjs) sfalsa a caso di ±0,005° le coordinate di ogni evento: nessun evento ne condivide un'altra, quindi
// con il seed così com'è un cluster «stesso luogo» (quello che apre il popover) non esiste, e uno a cella dipende dal caso.
// Il test lo costruisce da sé: `stackedModena` passa la risposta di /api/events per un filtro raggio più largo e porta gli eventi di
// Modena sulla stessa coordinata (solo nel browser del test: il seed, i conteggi e le altre prove non cambiano; nessuna lettura in più).
// Se non si trova un cluster il test fallisce con un messaggio che dice cosa c'era sulla mappa, non si salta.

const mapOf = (page: Page) => page.getByRole('region', { name: 'Mappa degli eventi' });
const viewOf = async (map: Locator) => [await map.getAttribute('data-lat'), await map.getAttribute('data-lng'), await map.getAttribute('data-zoom')].join(',');

const stacks = new WeakMap<Page, { total: number; stacked: number }>();
const MODENA = { lat: 44.6471, lng: 10.9252 };

/**
 * Apre la home di Modena con gli eventi di Modena sulla stessa coordinata (`stacked` eventi). Il filtro passa a «Entro 50 km»: serve a far
 * ripartire /api/events (25 km sono già nell'HTML), la cui risposta viene riscritta prima che arrivi alla pagina.
 */
async function stackedModena(page: Page) {
	const seen = { total: 0, stacked: 0 };
	await page.route('**/api/events?**', async (route) => {
		const res = await route.fetch();
		const list = (await res.json()) as { lat: number; lng: number }[];
		seen.total = list.length;
		seen.stacked = 0;
		for (const e of list)
			if (Math.abs(e.lat - MODENA.lat) < 0.02 && Math.abs(e.lng - MODENA.lng) < 0.02) {
				e.lat = MODENA.lat;
				e.lng = MODENA.lng;
				seen.stacked++;
			}
		await route.fulfill({ response: res, json: list });
	});
	await page.goto('/?luogo=modena');
	const reply = page.waitForResponse((r) => r.url().includes('/api/events?') && r.url().includes('r=50'));
	await page.getByLabel('Distanza massima').selectOption({ label: 'Entro 50 km' });
	await reply;
	await expect
		.poll(() => seen.stacked, {
			message: 'nessun evento di Modena nella risposta di /api/events'
		})
		.toBeGreaterThan(1);
	stacks.set(page, seen);
}

/** Parte della mappa che sta nella finestra: la mappa può essere più alta del viewport, il mouse fuori dallo schermo non fa nulla. */
async function visibleMap(page: Page, map: Locator) {
	const m = (await map.boundingBox())!;
	const vp = page.viewportSize()!;
	const x = Math.max(m.x, 0);
	const y = Math.max(m.y, 0);
	return {
		x,
		y,
		width: Math.min(m.x + m.width, vp.width) - x,
		height: Math.min(m.y + m.height, vp.height) - y
	};
}

/** Primo cluster interamente dentro la parte visibile della mappa, fuori dal controllo zoom e a sinistra di `leftOf` (x di pagina). */
async function pickCluster(page: Page, map: Locator, leftOf: number) {
	const m = (await map.boundingBox())!;
	const v = await visibleMap(page, map);
	const clusters = map.locator('.ev-cluster');
	for (let i = 0, n = await clusters.count(); i < n; i++) {
		const b = await clusters.nth(i).boundingBox();
		if (!b) continue;
		const inside = b.x > m.x + 60 && b.y > m.y + 80 && b.x + b.width < Math.min(leftOf, m.x + m.width) - 24 && b.y + b.height < v.y + v.height - 8;
		if (inside) return clusters.nth(i);
	}
	return null;
}

/** Aspetta che il riquadro smetta di muoversi (pan e dissolvenza finiti). */
async function still(loc: Locator) {
	let prev = '';
	await expect
		.poll(
			async () => {
				const b = JSON.stringify(await loc.boundingBox());
				const same = b === prev;
				prev = b;
				return same;
			},
			{ intervals: [200] }
		)
		.toBe(true);
}

/** Quello che c'è sulla mappa adesso, per il messaggio d'errore. */
async function describeMap(map: Locator) {
	const pins = await map.locator('.ev-pin').count();
	const clusters = await map.locator('.ev-cluster').count();
	const box = await map.boundingBox();
	return `${pins} pin, ${clusters} cluster, vista ${await viewOf(map)} (lat,lng,zoom), mappa ${box ? `${Math.round(box.width)}x${Math.round(box.height)}` : 'senza riquadro'}`;
}

async function openPopover(page: Page, leftOf = Infinity) {
	const seen = stacks.get(page);
	if (!seen) throw new Error('openPopover: prima stackedModena(page)');
	const map = mapOf(page);
	const sheet = page.getByTestId('map-sheet');
	await expect(map.locator('.ev-pin, .ev-cluster').first()).toBeVisible();
	let pans = 0;
	for (let i = 0; i < 12 && !(await sheet.isVisible()); i++) {
		const before = await viewOf(map);
		// i marker si ridisegnano a ogni zoom e dopo la risposta riscritta: si dà qualche istante prima di dichiarare che non ce n'è
		let cluster = await pickCluster(page, map, leftOf);
		for (let t = 0; t < 10 && !cluster; t++) {
			await page.waitForTimeout(200);
			cluster = await pickCluster(page, map, leftOf);
		}
		if (!cluster && pans < 3) {
			// c'è un cluster ma sotto i controlli o il pannello: si sposta la mappa verso la zona libera e si riprova
			const m = (await map.boundingBox())!;
			const v = await visibleMap(page, map);
			const c = await map.locator('.ev-cluster').first().boundingBox();
			if (c) {
				pans++;
				const zone = {
					x: (m.x + 60 + Math.min(leftOf, m.x + m.width) - 24) / 2,
					y: (Math.max(m.y + 80, v.y) + v.y + v.height) / 2
				};
				const dx = Math.max(-200, Math.min(200, zone.x - (c.x + c.width / 2)));
				const dy = Math.max(-200, Math.min(200, zone.y - (c.y + c.height / 2)));
				await dragBy(page, map, dx, dy);
				continue;
			}
		}
		if (!cluster)
			throw new Error(
				`Nessun cluster da aprire: servono più eventi nello stesso luogo e un cluster interamente visibile, fuori dai controlli e dal pannello. ` +
					`Sulla mappa: ${await describeMap(map)}. Risposta di /api/events: ${seen.total} eventi, ${seen.stacked} portati su Modena. Giro ${i + 1}, spostamenti ${pans}.`
			);
		await cluster.click();
		await expect.poll(async () => (await sheet.isVisible()) || (await viewOf(map)) !== before).toBe(true);
	}
	await expect(sheet).toBeVisible();
	const marker = map.locator('.ev-marker-wrap.selected');
	await expect(marker).toHaveCount(1);
	await still(sheet);
	return { map, sheet, marker };
}

/**
 * Punto di partenza del trascinamento: dentro la parte visibile della mappa, con spazio per arrivare a (+cx, +cy) senza uscire dalla finestra,
 * e libero (il più in basso a sinistra per cui elementFromPoint dà la mappa: non un marker, un controllo, la scheda o il pannello).
 */
async function freeStart(map: Locator, v: { x: number; y: number; width: number; height: number }, cx: number, cy: number) {
	const pad = 40;
	const x0 = v.x + pad + Math.max(0, -cx);
	const x1 = v.x + v.width - pad - Math.max(0, cx);
	const y0 = v.y + pad + Math.max(0, -cy);
	const y1 = v.y + v.height - pad - Math.max(0, cy);
	const pts: { x: number; y: number }[] = [];
	for (let y = y1; y >= y0; y -= 40) for (let x = x0; x <= x1; x += 40) pts.push({ x, y });
	return map.evaluate(
		(root, list) =>
			list.find((p) => {
				const hit = document.elementFromPoint(p.x, p.y);
				return !!hit && root.contains(hit) && !hit.closest('.leaflet-marker-icon, .leaflet-control');
			}) ?? null,
		pts
	);
}

/**
 * Trascina la mappa di (dx, dy) pixel con il mouse, a tappe se serve (partenza e arrivo restano nella finestra).
 * Il mouse si ferma un istante prima del rilascio: Leaflet non aggiunge inerzia e lo spostamento è quello chiesto.
 * Poi verifica che la vista (lat, lng, zoom) sia cambiata: se no il trascinamento non è partito, e il test lo dice qui, non più avanti.
 */
async function dragBy(page: Page, map: Locator, dx: number, dy: number) {
	const before = await viewOf(map);
	let rx = dx;
	let ry = dy;
	for (let i = 0; i < 8 && (Math.abs(rx) >= 1 || Math.abs(ry) >= 1); i++) {
		const v = await visibleMap(page, map);
		const cx = Math.sign(rx) * Math.min(Math.abs(rx), Math.max(0, v.width - 80));
		const cy = Math.sign(ry) * Math.min(Math.abs(ry), Math.max(0, v.height - 80));
		const from = await freeStart(map, v, cx, cy);
		if (!from)
			throw new Error(`dragBy: nessun punto libero da cui trascinare di ${Math.round(cx)},${Math.round(cy)} px. Sulla mappa: ${await describeMap(map)}.`);
		await page.mouse.move(from.x, from.y);
		await page.mouse.down();
		await page.mouse.move(from.x + cx, from.y + cy, { steps: 12 });
		await page.waitForTimeout(150);
		await page.mouse.up();
		rx -= cx;
		ry -= cy;
	}
	await expect
		.poll(() => viewOf(map), {
			message: `il trascinamento non ha spostato la mappa: la vista (lat,lng,zoom) è rimasta ${before}. Il drag non è partito (punto coperto o fuori dalla finestra?), non è un difetto della scheda.`
		})
		.not.toBe(before);
	// vista ferma: il pan è finito
	let prev = '';
	await expect
		.poll(
			async () => {
				const now = await viewOf(map);
				const same = now === prev;
				prev = now;
				return same;
			},
			{ intervals: [100] }
		)
		.toBe(true);
}

const inside = (inner: { x: number; y: number; width: number; height: number }, outer: { x: number; y: number; width: number; height: number }) =>
	inner.x >= outer.x - 1 &&
	inner.y >= outer.y - 1 &&
	inner.x + inner.width <= outer.x + outer.width + 1 &&
	inner.y + inner.height <= outer.y + outer.height + 1;

/** Distanza in verticale tra due riquadri che non si sovrappongono. */
const vGap = (a: { y: number; height: number }, b: { y: number; height: number }) => (a.y + a.height <= b.y ? b.y - (a.y + a.height) : a.y - (b.y + b.height));

test('popover: dentro la mappa, accanto al marker, con la freccia dal lato giusto', async ({ page }) => {
	await stackedModena(page);
	const { map, sheet, marker } = await openPopover(page);
	const m = (await map.boundingBox())!;
	const s = (await sheet.boundingBox())!;
	const k = (await marker.boundingBox())!;
	expect(inside(s, m)).toBe(true);
	expect(vGap(s, k)).toBeGreaterThanOrEqual(0);
	expect(vGap(s, k)).toBeLessThan(24);
	await expect(sheet).toHaveAttribute('data-side', s.y + s.height <= k.y + 1 ? 'top' : 'bottom');
	// il marker non è coperto dalla scheda
	const covered = await marker.evaluate((el) => {
		const r = el.getBoundingClientRect();
		const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
		return !!hit && !el.contains(hit);
	});
	expect(covered).toBe(false);
});

test('pin vicino al bordo sinistro: la scheda non viene tagliata e la mappa non scorre', async ({ page }) => {
	await stackedModena(page);
	const { map, sheet, marker } = await openPopover(page);
	// si porta il marker a 4 px dal bordo sinistro (fuori dall'area sicura, che parte dal margine --space-3), a metà della parte visibile:
	// il trascinamento chiude la scheda, perché l'ancora esce dall'area sicura
	const m = (await map.boundingBox())!;
	const v = await visibleMap(page, map);
	const k = (await marker.boundingBox())!;
	const element = (await marker.elementHandle())!; // `.selected` sparisce con la scheda: si tiene l'elemento
	await dragBy(page, map, m.x + 4 - (k.x + k.width / 2), v.y + v.height / 2 - (k.y + k.height / 2));
	await expect(sheet, "dopo il pan l'ancora è fuori dall'area sicura: la scheda doveva chiudersi").toBeHidden();
	await element.click();
	await expect(sheet).toBeVisible();
	await expect.poll(async () => inside((await sheet.boundingBox())!, (await map.boundingBox())!)).toBe(true);
	await still(sheet);
	expect(inside((await sheet.boundingBox())!, (await map.boundingBox())!)).toBe(true);
	expect(await map.evaluate((el) => [el.scrollLeft, el.scrollTop, el.parentElement!.scrollLeft, el.parentElement!.scrollTop])).toEqual([0, 0, 0, 0]);
});

test('«Zoom qui»: il marker resta visibile e non coperto dalla scheda', async ({ page }) => {
	await stackedModena(page);
	const { map, sheet, marker } = await openPopover(page);
	await pickFirstEvent(sheet);
	const zoom = Number(await map.getAttribute('data-zoom'));
	await sheet.getByRole('button', { name: 'Zoom qui' }).click();
	await expect.poll(async () => Number(await map.getAttribute('data-zoom'))).toBeGreaterThan(zoom);
	await expect(sheet).toBeVisible();
	await expect(marker).toHaveCount(1);
	await still(sheet);
	const m = (await map.boundingBox())!;
	expect(inside((await marker.boundingBox())!, m)).toBe(true);
	expect(inside((await sheet.boundingBox())!, m)).toBe(true);
	const hit = await marker.evaluate((el) => {
		const r = el.getBoundingClientRect();
		const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
		return !!e && el.contains(e);
	});
	expect(hit).toBe(true);
});

test('con la scheda evento aperta il popover non va sotto il pannello', async ({ page }) => {
	await stackedModena(page);
	await page.locator('[data-ev-id] a.stretched').first().click();
	const panel = page.getByTestId('event-panel');
	await expect(panel).toBeVisible();
	const p = (await panel.boundingBox())!;
	const { sheet } = await openPopover(page, p.x);
	const s = (await sheet.boundingBox())!;
	expect(s.x + s.width).toBeLessThanOrEqual(p.x + 1);
});

test('la scheda segue il pin mentre la mappa si sposta', async ({ page }) => {
	await stackedModena(page);
	const { map, sheet, marker } = await openPopover(page);
	const m = (await map.boundingBox())!;
	const before = (await sheet.boundingBox())!;
	const k0 = (await marker.boundingBox())!;
	// verso il centro della mappa: l'ancora resta nell'area sicura e la scheda non si chiude
	const dx = (Math.sign(m.x + m.width / 2 - (k0.x + k0.width / 2)) || 1) * 40;
	const dy = (Math.sign(m.y + m.height / 2 - (k0.y + k0.height / 2)) || 1) * 30;
	await dragBy(page, map, dx, dy);
	await expect(sheet).toBeVisible();
	await still(sheet);
	const after = (await sheet.boundingBox())!;
	const k = (await marker.boundingBox())!;
	expect(after.x !== before.x || after.y !== before.y, `la mappa si è mossa ma la scheda no: ${JSON.stringify(before)} -> ${JSON.stringify(after)}`).toBe(true);
	expect(vGap(after, k)).toBeLessThan(24);
	expect(k.x + k.width / 2).toBeGreaterThanOrEqual(after.x);
	expect(k.x + k.width / 2).toBeLessThanOrEqual(after.x + after.width);
});

test('Esc chiude il popover e riporta il focus al marker', async ({ page }) => {
	await stackedModena(page);
	const { map, sheet } = await openPopover(page);
	await expect(sheet.getByRole('heading')).toBeFocused();
	await page.keyboard.press('Escape');
	await expect(sheet).toBeHidden();
	await expect(map.locator('.ev-marker-wrap:focus')).toHaveCount(1);
});

test('«Apri scheda»: il popover si chiude, l’anello resta sul marker e il pin sta fuori dal pannello', async ({ page }) => {
	await stackedModena(page);
	const { map, sheet } = await openPopover(page);
	await pickFirstEvent(sheet);
	await sheet.getByRole('link', { name: 'Apri scheda' }).click();
	const panel = page.getByTestId('event-panel');
	await expect(panel).toBeVisible();
	await expect(sheet).toBeHidden();
	const ring = map.locator('.ev-marker-wrap.active');
	await expect(ring).toHaveCount(1);
	const p = (await panel.boundingBox())!;
	await expect
		.poll(async () => {
			const b = await ring.boundingBox();
			return !!b && b.x + b.width <= p.x + 1;
		})
		.toBe(true);
});
