import { expect, test } from '@playwright/test';

// #101: nella ricerca del luogo, i risultati fuori copertura (Nominatim, kind=city) mostrano sotto il nome una seconda riga
// con provincia e regione; la riga della provincia (place: null) non c'è più. Verificato a 360 px, il caso stretto.
test.use({ storageState: { cookies: [], origins: [] }, viewport: { width: 360, height: 640 } });

test('risultato remoto: seconda riga con provincia e regione, dentro lo schermo e senza scroll orizzontale', async ({ page }) => {
	await page.route('**/api/geocode**', (route) =>
		route.fulfill({
			json: [
				{
					label: 'Qwertyville (MO)',
					detail: 'Provincia di Modena · Emilia-Romagna',
					lat: 44.6,
					lng: 10.9,
					place: { city: 'Qwertyville', citySlug: 'qwertyville', province: 'MO', region: 'Emilia-Romagna' }
				}
			]
		})
	);
	await page.goto('/?luogo=modena');
	const box = page.getByRole('combobox', { name: 'Cerca eventi o luoghi' });
	await box.fill('Qwertyville');
	const option = page.getByRole('option', { name: /Qwertyville/ });
	await expect(option).toBeVisible({ timeout: 10_000 });
	await expect(option.locator('.sub')).toHaveText('Provincia di Modena · Emilia-Romagna');
	await expect(option.locator('.name')).toHaveText('Qwertyville');
	const b = (await option.boundingBox())!;
	expect(b.x).toBeGreaterThanOrEqual(0);
	expect(b.x + b.width).toBeLessThanOrEqual(360);
	expect(b.y + b.height).toBeLessThanOrEqual(640);
	expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
	await page.screenshot({ path: 'test-results/ricerca-seconda-riga-360.png' });
});

// Suggerimenti locali («Comune o regione», prima visita): nome in grassetto, sotto «Provincia di … · Regione»; per i nomi bilingui
// l'altro nome apre la seconda riga. Nessun risultato è solo una provincia. Larghezze 320/360/390 nei due temi.
for (const colorScheme of ['light', 'dark'] as const) {
	for (const width of [320, 360, 390]) {
		test(`«mo»: due righe per luogo, righe uniformi, dentro lo schermo (${width} px, tema ${colorScheme})`, async ({ page }) => {
			await page.emulateMedia({ colorScheme });
			await page.setViewportSize({ width, height: 700 });
			await page.goto('/');
			const box = page.getByRole('combobox', { name: 'Comune o regione' });
			await box.fill('mo');
			const places = page.getByRole('group', { name: 'Luoghi' }).getByRole('option');
			await expect(places.first()).toBeVisible({ timeout: 10_000 });
			const n = await places.count();
			expect(n).toBeGreaterThan(0);
			for (let i = 0; i < n; i++) {
				const o = places.nth(i);
				await expect(o.locator('.name')).not.toBeEmpty();
				await expect(o.locator('.sub')).toHaveText(/^(Regione|(.+ · )?(Provincia di .+|Prov\. .+)( · .+)?|.+)$/);
				const b = (await o.boundingBox())!;
				expect(b.height).toBeGreaterThanOrEqual(44);
				expect(b.x).toBeGreaterThanOrEqual(0);
				expect(b.x + b.width).toBeLessThanOrEqual(width);
				// il nome sta su una riga: nessun a capo (altezza del nome = una riga)
				const nameH = await o.locator('.name').evaluate((el) => el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight));
				expect(nameH).toBeLessThan(1.5);
			}
			expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
			await page.screenshot({ path: `test-results/ricerca-mo-${width}-${colorScheme}.png` });
		});
	}
}

test('nome bilingue: nome principale sopra, altro nome + provincia + regione sotto', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 700 });
	await page.goto('/');
	await page.getByRole('combobox', { name: 'Comune o regione' }).fill('moso in passiria');
	const option = page.getByRole('option', { name: /Moso in Passiria/ });
	await expect(option).toBeVisible({ timeout: 10_000 });
	await expect(option.locator('.name')).toHaveText('Moso in Passiria');
	await expect(option.locator('.sub')).toHaveText('Moos in Passeier · Provincia di Bolzano · Trentino-Alto Adige');
	await page.screenshot({ path: 'test-results/ricerca-bilingue-320.png' });
});
