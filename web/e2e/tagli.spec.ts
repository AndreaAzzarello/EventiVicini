import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

// Pagine di atterraggio /citta/<slug>/<taglio> (#21). Torino (seed grande): 60 eventi, di cui 40 gratis e 15 per bambini.
test('HTML del server: h1, canonical, card filtrate, briciole in JSON-LD', async ({ request }) => {
	const html = await (await request.get('/citta/torino/gratis')).text();
	expect(html).toMatch(/<h1[^>]*>Eventi gratis a Torino<\/h1>/);
	expect(html).toMatch(/rel="canonical" href="[^"]*\/citta\/torino\/gratis"/);
	expect(html).not.toContain('name="robots"');
	expect(html).toContain('40 eventi gratuiti');
	expect(html.match(/<article/g)?.length).toBe(24);
	expect(html).toContain('"@type":"BreadcrumbList"');
	expect(html).not.toContain('calendario.ics');
	const p2 = await (await request.get('/citta/torino/gratis?pagina=2')).text();
	expect(p2.match(/<article/g)?.length).toBe(16);
	expect(p2).toMatch(/rel="canonical" href="[^"]*\/citta\/torino\/gratis\?pagina=2"/);
});

test('sotto soglia: noindex senza canonical; taglio sconosciuto 404', async ({ request }) => {
	// A Modena nel seed non ci sono eventi per bambini: pagina vuota.
	const html = await (await request.get('/citta/modena/bambini')).text();
	expect(html).toContain('<meta name="robots" content="noindex"');
	expect(html).not.toContain('rel="canonical"');
	expect(html).toContain('Nessun evento per bambini a Modena');
	// il link alla città compare una volta sola (nello stato vuoto), oltre alle briciole
	expect(html.match(/>Tutti gli eventi a Modena</g)?.length).toBe(1);
	expect((await request.get('/citta/modena/musica')).status()).toBe(404);
});

test('link reciproci e navigazione tra tagli senza filtro rimasto', async ({ page }) => {
	await page.goto('/citta/torino');
	const related = page.getByRole('navigation', { name: 'Guarda anche' });
	await related.getByRole('link', { name: 'Gratis' }).click();
	await expect(page.getByRole('heading', { level: 1, name: 'Eventi gratis a Torino' })).toBeVisible();
	await related.getByRole('link', { name: 'Per bambini' }).click();
	await expect(page.getByRole('heading', { level: 1, name: 'Eventi per bambini a Torino' })).toBeVisible();
	const filters = page.getByRole('group', { name: 'Filtri' });
	await expect(filters.getByRole('button', { name: 'Bambini' })).toHaveAttribute('aria-pressed', 'true');
	await expect(filters.getByRole('button', { name: 'Gratis' })).toHaveAttribute('aria-pressed', 'false');
	await expect(page.getByText('15 eventi per bambini')).toBeVisible();
	await related.getByRole('link', { name: 'Tutti gli eventi a Torino' }).click();
	await expect(page).toHaveURL(/\/citta\/torino$/);
	await expect(page.getByText('60 eventi in programma')).toBeVisible();
});

test('un filtro extra resta nel taglio; togliere il filtro del taglio porta alla città', async ({ page }) => {
	await page.goto('/citta/torino/gratis');
	const filters = page.getByRole('group', { name: 'Filtri' });
	await filters.getByRole('button', { name: 'Bambini' }).click();
	await expect(page).toHaveURL(/\/citta\/torino\/gratis\?bambini=1$/);
	await filters.getByRole('button', { name: 'Gratis' }).click();
	await expect(page).toHaveURL(/\/citta\/torino\?bambini=1$/);
	await expect(page.getByRole('heading', { level: 1, name: 'Eventi a Torino' })).toBeVisible();
});

test('360 px senza overflow e axe', async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 740 });
	for (const path of ['/citta/torino/gratis', '/citta/torino/weekend', '/citta/modena/bambini']) {
		await page.goto(path);
		await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
		expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), path).toBeLessThanOrEqual(0);
		const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).disableRules(['color-contrast']).analyze();
		expect(violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => v.id), path).toEqual([]);
	}
});
