import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

// #41: l'evento annullato del seed (Aosta, con biglietti) si riconosce ovunque, non solo dal colore.
const PATH = '/eventi/teatro-in-piazza-spettacolo-annullato-seedAnnullato';

for (const colorScheme of ['light', 'dark'] as const) {
	test(`annullato a 360 px, tema ${colorScheme}: lista, scheda, pagina, mappa e preferiti`, async ({ page }) => {
		await page.emulateMedia({ colorScheme });
		await page.setViewportSize({ width: 360, height: 740 });
		const check = async (name: string) => {
			expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), name).toBeLessThanOrEqual(0);
			const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
			expect(violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => v.id), name).toEqual([]);
			await page.screenshot({ path: `test-results/annullato-${colorScheme}-${name}.png` });
		};

		await page.goto('/citta/aosta');
		const card = page.locator('[data-ev-id="seedAnnullato"]');
		await expect(card.getByText('Annullato', { exact: true })).toBeVisible();
		await card.scrollIntoViewIfNeeded();
		await check('lista');

		await card.locator('a.stretched').click();
		const panel = page.getByTestId('event-panel');
		await expect(panel.getByText('Evento annullato.')).toBeVisible();
		await expect(panel.getByRole('button', { name: 'Aggiungi al calendario' })).toHaveCount(0);
		await check('scheda');

		await page.goto(PATH);
		await expect(page.getByText('Evento annullato.')).toBeVisible();
		await expect(page.getByText('Biglietti non in vendita')).toBeVisible();
		await expect(page.locator('a[href="https://example.org/biglietti-annullato"]')).toHaveCount(0);
		await check('pagina');

		await page.getByRole('button', { name: 'Salva', exact: true }).click();
		await expect(page.getByRole('button', { name: 'Nei preferiti' })).toBeVisible();
		await page.goto('/preferiti');
		await expect(card.getByText('Annullato', { exact: true })).toBeVisible();
		await check('preferiti');

		await page.goto('/?luogo=aosta&vista=mappa');
		// I due eventi di Aosta partono raggruppati: il tocco sul gruppo avvicina e li separa.
		await page.getByRole('button', { name: /2 eventi in quest'area/ }).click();
		const pin = page.locator('.leaflet-marker-icon[title*="ANNULLATO"]');
		await expect(pin.locator('svg.lucide-ban')).toBeAttached();
		await pin.click();
		await expect(page.locator('.sheet').getByText('Annullato', { exact: true })).toBeVisible();
		await check('mappa');
	});
}
