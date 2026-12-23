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
