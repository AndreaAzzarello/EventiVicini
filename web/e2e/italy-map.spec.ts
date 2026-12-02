import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

// Mappa dell'Italia nella scelta del luogo (da 1024 px): bolle per regione, poi per comune. Senza luogo salvato.
test.use({ storageState: { cookies: [], origins: [] }, viewport: { width: 1280, height: 800 } });

test('regioni, poi comuni, poi il luogo: la mappa porta alla lista', async ({ page }) => {
	const requests: string[] = [];
	page.on('request', (r) => requests.push(new URL(r.url()).pathname));
	await page.goto('/');
	const map = page.getByRole('region', { name: /Mappa dell’Italia/ });
	await expect(map).toBeVisible();
	const region = map.locator('.ev-marker-wrap[aria-label*="Emilia-Romagna"]');
	await expect(region).toBeVisible();
	await expect(region).toHaveAttribute('aria-label', /Emilia-Romagna, \d+ event.*: mostra i comuni/);

	await region.click();
	await expect(page.getByTestId('italy-info')).toContainText('Emilia-Romagna');
	const modena = page.getByRole('region', { name: /Mappa dei comuni/ }).locator('.ev-marker-wrap[aria-label^="Modena"]');
	await expect(modena).toBeVisible();
	// la mappa Italia usa solo la copertura già letta: nessuna richiesta di eventi finché non si sceglie il luogo
	expect(requests.filter((p) => p.startsWith('/api/events'))).toEqual([]);
	await modena.click();

	await expect(page).toHaveURL(/luogo=modena/);
	await expect(page.getByRole('link', { name: 'Jazz in Piazza Grande' })).toBeVisible();
});

test('«Tutta l’Italia» torna alle regioni e «Cerca in tutta la regione» sceglie la regione intera', async ({ page }) => {
	await page.goto('/');
	await page.locator('.ev-marker-wrap[aria-label*="Emilia-Romagna"]').click();
	await page.getByRole('button', { name: /Tutta l’Italia/ }).click();
	await expect(page.locator('.ev-marker-wrap[aria-label*="Emilia-Romagna"]')).toBeVisible();
	await page.locator('.ev-marker-wrap[aria-label*="Emilia-Romagna"]').click();
	await page.getByRole('button', { name: 'Cerca in tutta la regione' }).click();
	await expect(page).toHaveURL(/luogo=emilia-romagna/);
});

test('da tastiera: Tab raggiunge una bolla e Invio apre la regione', async ({ page }) => {
	await page.goto('/');
	const region = page.locator('.ev-marker-wrap[aria-label*="Emilia-Romagna"]');
	await region.focus();
	await page.keyboard.press('Enter');
	await expect(page.getByTestId('italy-info')).toBeVisible();
});

test('senza movimento: nessun volo, la vista cambia subito', async ({ page }) => {
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await page.goto('/');
	await page.locator('.ev-marker-wrap[aria-label*="Emilia-Romagna"]').click();
	await expect(page.getByTestId('italy-info')).toBeVisible();
	await expect(page.locator('.leaflet-zoom-anim')).toHaveCount(0);
});

test('nessuna violazione seria di accessibilità, tema chiaro e scuro', async ({ page }) => {
	for (const theme of ['light', 'dark']) {
		await page.addInitScript((t) => localStorage.setItem('ev:theme', JSON.stringify(t)), theme);
		await page.goto('/');
		await expect(page.locator('.ev-marker-wrap[aria-label*="Emilia-Romagna"]')).toBeVisible();
		const { violations } = await new AxeBuilder({ page })
			.include('.first-map')
			.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
			.analyze();
		expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`), theme).toEqual([]);
	}
});

test('sotto i 1024 px non c’è la mappa dell’Italia', async ({ page }) => {
	await page.setViewportSize({ width: 800, height: 900 });
	await page.goto('/');
	await expect(page.getByRole('region', { name: 'Dove cerchi eventi?' })).toBeVisible();
	await expect(page.getByRole('region', { name: /Mappa dell’Italia/ })).toHaveCount(0);
});
