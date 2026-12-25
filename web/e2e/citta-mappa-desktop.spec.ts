import { expect, test, type Page } from '@playwright/test';

// Mappa della pagina città: la vista si adatta ai pin; senza pin resta sulla città. Si legge dai data-* della mappa.
const mapOf = (page: Page) => page.getByRole('region', { name: 'Mappa degli eventi' });

async function view(page: Page) {
	const map = mapOf(page);
	const num = async (name: string) => Number((await map.getAttribute(name)) ?? NaN);
	return { lat: await num('data-lat'), lng: await num('data-lng'), zoom: await num('data-zoom') };
}

/** Aspetta la vista con centro in (lat, lng) e zoom nell'intervallo. */
async function expectView(page: Page, lat: number, lng: number, [min, max]: [number, number]) {
	await expect
		.poll(async () => {
			const v = await view(page);
			return Math.abs(v.lat - lat) < 0.01 && Math.abs(v.lng - lng) < 0.01 && v.zoom >= min && v.zoom <= max ? 'ok' : v;
		})
		.toBe('ok');
}

/**
 * /citta/torino (città grande) con la lista completa sostituita da eventi nei punti dati: la scarica il filtro «Gratis».
 * Serve perché nel seed gli eventi di una città stanno entro poche centinaia di metri.
 */
async function torinoWith(page: Page, points: [number, number][]) {
	await page.route('**/api/citta/torino*', async (route) => {
		const response = await route.fetch();
		const events = (await response.json()) as object[];
		await route.fulfill({ response, json: points.map(([lat, lng], i) => ({ ...events[i], lat, lng, priceType: 'free' })) });
	});
	await page.goto('/citta/torino');
	await expect(mapOf(page)).toHaveAttribute('data-zoom', /\d/);
	await page.getByRole('group', { name: 'Filtri' }).getByRole('button', { name: 'Gratis' }).click();
}

test('eventi in punti diversi: tutti i pin nella vista', async ({ page }) => {
	await torinoWith(page, [[45, 7.6], [45, 7.6], [45.2, 8]]);
	// centro dei confini, non la media (45.067, 7.733)
	await expectView(page, 45.1, 7.8, [8, 14]);
	const markers = mapOf(page).locator('.ev-marker-wrap');
	await expect(markers).toHaveCount(2);
	const box = (await mapOf(page).boundingBox())!;
	for (const marker of await markers.all()) {
		const m = (await marker.boundingBox())!;
		expect(m.x >= box.x && m.y >= box.y && m.x + m.width <= box.x + box.width && m.y + m.height <= box.y + box.height).toBe(true);
	}
});

test('un solo evento: vista di quartiere', async ({ page }) => {
	await page.goto('/citta/bologna');
	await expectView(page, 44.494, 11.343, [15, 15]);
});

test('zero eventi dopo un filtro: la mappa resta sulla città', async ({ page }) => {
	await page.goto('/citta/modena');
	await expect(mapOf(page)).toHaveAttribute('data-zoom', /\d/);
	await page.getByRole('group', { name: 'Filtri' }).getByRole('button', { name: 'Bambini' }).click();
	await expectView(page, 44.646, 10.926, [12, 14]);
});

test('zero eventi in città grande (lista mai scaricata): la mappa resta sulla città', async ({ page }) => {
	await page.goto('/citta/torino?cat=culture');
	await expectView(page, 45.07, 7.687, [12, 14]);
});

test('eventi senza coordinate esclusi dalla vista', async ({ page }) => {
	await torinoWith(page, [[45, 7.6], [0, 0]]);
	await expectView(page, 45, 7.6, [15, 15]);
	await expect(mapOf(page).locator('.ev-marker-wrap')).toHaveCount(1);
});

test('nessun evento con coordinate: vista sulla città', async ({ page }) => {
	await torinoWith(page, [[0, 0], [0, 0]]);
	await expectView(page, 45.07, 7.687, [12, 14]);
	await expect(mapOf(page).locator('.ev-marker-wrap')).toHaveCount(0);
});

// «Vedi nella lista» dall'anteprima: porta alla card come in home.
const SERIE = '/citta/lecce?q=Concerto+sotto';

/** Apre l'elenco delle date dal pin della serie, sceglie la seconda data e preme «Vedi nella lista». Ritorna il suo id. */
async function showSecondDate(page: Page) {
	const pins = mapOf(page).locator('.ev-marker-wrap');
	await expect(pins).toHaveCount(1);
	await pins.focus();
	await page.keyboard.press('Enter');
	const sheet = page.getByTestId('map-sheet');
	await sheet.locator('.pick button').nth(1).click();
	const id = (await sheet.getByRole('link', { name: 'Apri scheda' }).getAttribute('href'))!.split('-').pop()!;
	await sheet.getByRole('button', { name: 'Vedi nella lista' }).click();
	return id;
}

test('«Vedi nella lista» su una data di una serie (filtro attivo): apre l’elenco e le dà il focus', async ({ page }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await page.addInitScript(() => {
		const w = window as unknown as { __scroll: unknown[] };
		w.__scroll = [];
		const original = Element.prototype.scrollIntoView;
		Element.prototype.scrollIntoView = function (arg) {
			if (this.matches('[data-ev-id]')) w.__scroll.push((arg as ScrollIntoViewOptions).behavior);
			original.call(this, arg);
		};
	});
	await page.goto(SERIE);
	const id = await showSecondDate(page);
	await expect(page.locator(`li[data-ev-id="${id}"] a`)).toBeFocused();
	await expect(page.locator('details.dates')).toHaveAttribute('open', '');
	expect(await page.evaluate(() => (window as unknown as { __scroll: unknown[] }).__scroll)).toEqual(['auto']);
});

for (const path of ['/citta/torino', '/citta/torino/gratis']) {
	test(`«Vedi nella lista» oltre la prima pagina, con la card non ancora montata: ${path}`, async ({ page, request }) => {
		const html = await (await request.get(`${path}?pagina=2`)).text();
		const ids = [...html.matchAll(/<article[^>]*data-ev-id="([^"]+)"/g)].slice(2, 4).map((m) => m[1]);
		expect(ids).toHaveLength(2);
		// il riempimento a blocchi non avanza: la card oltre la 24ª resta non montata finché non la chiede il pulsante
		await page.addInitScript(() => {
			window.requestIdleCallback = () => 0;
		});
		// hanno coordinate (le stesse) solo le due card scelte: un solo marker, che le elenca
		await page.route('**/api/citta/torino*', async (route) => {
			const response = await route.fetch();
			const events = (await response.json()) as { id: string }[];
			await route.fulfill({ response, json: events.map((e) => ({ ...e, lat: ids.includes(e.id) ? 45.07 : 0, lng: ids.includes(e.id) ? 7.69 : 0 })) });
		});
		await page.goto(path);
		await expect(mapOf(page)).toHaveAttribute('data-zoom', /\d/);
		await page.getByRole('button', { name: /Mostra altri/ }).click();
		const marker = mapOf(page).locator('.ev-marker-wrap');
		await expect(marker).toHaveCount(1);
		await expect(marker).toHaveAccessibleName(/^2 eventi/);
		await marker.focus();
		await page.keyboard.press('Enter');
		const sheet = page.getByTestId('map-sheet');
		await sheet.locator('.pick button').first().click();
		const id = (await sheet.getByRole('link', { name: 'Apri scheda' }).getAttribute('href'))!.split('-').pop()!;
		expect(ids).toContain(id);
		const card = page.locator(`article[data-ev-id="${id}"]`);
		await expect(card).toHaveCount(0);
		const requests: string[] = [];
		page.on('request', (r) => r.url().includes('/api/') && requests.push(r.url()));
		await sheet.getByRole('button', { name: 'Vedi nella lista' }).click();
		await expect(card.locator('h3 a')).toBeFocused();
		await expect(card).toBeInViewport();
		expect(requests).toEqual([]);
	});
}

// Sotto 1024 px la pagina città non ha la mappa: ci si arriva da «Vedi sulla mappa», sulla home.
test('a 360 px da «Vedi sulla mappa»: il pulsante dà il focus alla riga della serie', async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 640 });
	await page.goto(SERIE);
	await page.getByRole('link', { name: 'Vedi sulla mappa' }).click();
	const id = await showSecondDate(page);
	await expect(page.locator(`li[data-ev-id="${id}"] a`)).toBeFocused();
});
