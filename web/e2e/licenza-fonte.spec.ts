import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import { patchDocument } from './helpers';

// #40: nel dettaglio la fonte comunale CC-BY nomina la licenza con link. Gli eventi si scrivono qui nell'emulatore
// (come amministratore): il seed globale non cambia.
const fields = (title: string, sourceUrl: string) => ({
	title: { stringValue: title },
	shortDescription: { stringValue: 'Prova' },
	category: { stringValue: 'culture' },
	priceType: { stringValue: 'free' },
	startTime: { integerValue: String(Date.now() + 5 * 86_400_000) },
	endTime: { integerValue: String(Date.now() + 5 * 86_400_000 + 3_600_000) },
	venueName: { stringValue: 'Piazza' },
	address: { stringValue: 'Via Roma 1' },
	lat: { doubleValue: 40.78 },
	lng: { doubleValue: 17.24 },
	imageUrl: { stringValue: '' },
	ticketUrl: { stringValue: '' },
	tags: { arrayValue: { values: [] } },
	geohash: { stringValue: 'sr9yz' },
	city: { stringValue: 'Alberobello' },
	citySlug: { stringValue: 'alberobello' },
	province: { stringValue: 'BA' },
	region: { stringValue: 'Puglia' },
	source: { stringValue: 'scraper' },
	sourceUrl: { stringValue: sourceUrl }
});

test.beforeAll(async () => {
	await patchDocument('events/licCcby4', fields('Festa con licenza quattro', 'https://www.comune.alberobello.ba.it/eventi/festa'));
	// #41: solo questo evento ha updatedAt
	await patchDocument('events/licCcby4', { updatedAt: { integerValue: String(Date.parse('2026-11-12T10:00:00Z')) } });
	await patchDocument('events/licCcby3', fields('Mostra con licenza tre', 'https://www.comune.pescia.pt.it/eventi/mostra'));
});

for (const scheme of ['light', 'dark'] as const) {
	test(`dettaglio con fonte CC BY 4.0 a 360 px, tema ${scheme}`, async ({ page }) => {
		await page.setViewportSize({ width: 360, height: 740 });
		await page.emulateMedia({ colorScheme: scheme });
		await page.goto('/eventi/festa-con-licenza-quattro-licCcby4');
		const source = page.getByRole('link', { name: 'Comune di Alberobello' });
		await expect(source).toHaveAttribute('href', 'https://www.comune.alberobello.ba.it/eventi/festa');
		const license = page.getByRole('link', { name: 'CC BY 4.0' });
		await expect(license).toBeVisible();
		await expect(license).toHaveAttribute('href', 'https://creativecommons.org/licenses/by/4.0/deed.it');
		await expect(license).toHaveAttribute('rel', /license/);
		await expect(page.getByText(/Ultimo aggiornamento: 12 nov 2026\. Verifica sempre/)).toBeVisible();
		// niente scorrimento orizzontale
		expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
	});
}

test('la data di aggiornamento è già nell’HTML del server', async ({ request }) => {
	const html = await (await request.get('/eventi/festa-con-licenza-quattro-licCcby4')).text();
	expect(html).toContain('Ultimo aggiornamento: 12 nov 2026.');
});

test('dettaglio con fonte CC BY 3.0 su desktop: licenza giusta e axe senza violazioni gravi', async ({ page }) => {
	await page.setViewportSize({ width: 1280, height: 800 });
	await page.goto('/eventi/mostra-con-licenza-tre-licCcby3');
	const license = page.getByRole('link', { name: 'CC BY 3.0' });
	await expect(license).toHaveAttribute('href', 'https://creativecommons.org/licenses/by/3.0/deed.it');
	await expect(page.getByText(/Ultimo aggiornamento/)).toHaveCount(0); // senza updatedAt non si mostra nulla
	const { violations } = await new AxeBuilder({ page })
		.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
		.disableRules(['color-contrast'])
		.analyze();
	expect(violations.filter((v) => v.impact === 'serious' || v.impact === 'critical')).toEqual([]);
});

test('Modena (licenza non chiara nel registro): nessuna licenza nel dettaglio', async ({ page }) => {
	await page.goto('/eventi/jazz-in-piazza-grande-seedJazz');
	await expect(page.getByRole('link', { name: 'Comune di Modena' })).toBeVisible();
	await expect(page.getByRole('link', { name: /^CC BY/ })).toHaveCount(0);
});
