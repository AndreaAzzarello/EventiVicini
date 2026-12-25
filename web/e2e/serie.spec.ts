import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// Serie di date (#25). Seed grande, Lecce: «Concerto sotto le stelle» ha 25 date, «Serata di poesia» 2, più la festa del barocco.
const CITY = '/citta/lecce';
// La ricerca lascia sulla mappa la sola serie: stesse coordinate per tutte le date, quindi un pin.
const MAP = '/?nome=Lecce&lat=40.35&lng=18.17&r=25&q=Concerto+sotto&vista=mappa';
const summary = (page: Page) => page.locator('article.series summary');
const rows = (page: Page) => page.locator('details.dates li');

test('HTML del server: una card per la serie, due separate per la coppia, totale in eventi', async ({ request }) => {
	const html = await (await request.get(CITY)).text();
	expect(html.match(/<article/g)?.length).toBe(4);
	expect(html).toContain('28 eventi in programma');
	expect(html).toContain('25 date');
});

test('tastiera: l’elenco si apre, ogni data ha il suo collegamento e il suo preferito', async ({ page }) => {
	const problems: string[] = [];
	page.on('console', (m) => /hydration_mismatch/i.test(m.text()) && problems.push(m.text()));
	await page.goto(CITY);
	await expect(summary(page)).toHaveAccessibleName(/25 date · le altre 24 di Concerto sotto le stelle, Teatro Romano, Lecce/);
	await expect(rows(page).first()).toBeHidden();
	await summary(page).focus();
	await page.keyboard.press('Enter');
	await expect(rows(page)).toHaveCount(24);
	await expect(rows(page).first()).toBeVisible();
	const hrefs = await rows(page).locator('a').evaluateAll((a) => a.map((x) => x.getAttribute('href')));
	expect(new Set(hrefs).size).toBe(24);
	const favs = await rows(page).locator('button').evaluateAll((b) => b.map((x) => x.getAttribute('aria-label')));
	expect(new Set(favs).size).toBe(24);
	expect(problems).toEqual([]);
});

test('una data dell’elenco apre la sua scheda; Esc la chiude e le ridà il focus', async ({ page }) => {
	await page.goto(CITY);
	await summary(page).click();
	const row = rows(page).nth(2);
	const id = (await row.getAttribute('data-ev-id'))!;
	await row.locator('a').click();
	await expect(page.getByTestId('event-panel')).toBeVisible();
	await expect(page).toHaveURL(new RegExp(`-${id}$`));
	await page.keyboard.press('Escape');
	await expect(row.locator('a')).toBeFocused();
});

test('senza JavaScript l’elenco si apre lo stesso', async ({ browser }) => {
	const ctx = await browser.newContext({ javaScriptEnabled: false });
	const page = await ctx.newPage();
	await page.goto(CITY);
	await summary(page).click();
	await expect(rows(page).first().locator('a')).toBeVisible();
	await ctx.close();
});

test('a 360 px, a elenco aperto: niente scorrimento orizzontale, bersagli alti, nessuna violazione axe (chiaro e scuro)', async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 640 });
	for (const theme of ['light', 'dark']) {
		await page.addInitScript((t) => localStorage.setItem('ev:theme', JSON.stringify(t)), theme);
		await page.goto(CITY);
		await summary(page).click();
		await expect(rows(page).first()).toBeVisible();
		expect(await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)).toBe(false);
		expect((await summary(page).boundingBox())!.height).toBeGreaterThanOrEqual(44);
		expect((await rows(page).first().locator('a').boundingBox())!.height).toBeGreaterThanOrEqual(44);
		const { violations } = await new AxeBuilder({ page }).include('article.series').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
		expect(violations.map((v) => v.id), theme).toEqual([]);
		await page.screenshot({ path: `test-results/serie-360-${theme}.png`, fullPage: true });
	}
});

test('mappa: un pin per la serie; «Vedi nella lista» su una data non prima apre l’elenco e le dà il focus', async ({ page }) => {
	await page.goto(MAP);
	const pins = page.locator('.leaflet-marker-icon');
	await expect(pins).toHaveCount(1);
	await expect(pins).toHaveAccessibleName('Concerto sotto le stelle, 25 date: mostra elenco');
	await pins.focus();
	await page.keyboard.press('Enter');
	const sheet = page.getByTestId('map-sheet');
	await sheet.locator('.pick button').nth(1).click();
	const id = (await sheet.getByRole('link', { name: 'Apri scheda' }).getAttribute('href'))!.split('-').pop()!;
	await sheet.getByRole('button', { name: 'Vedi nella lista' }).click();
	await expect(page.locator(`li[data-ev-id="${id}"] a`)).toBeFocused();
});
