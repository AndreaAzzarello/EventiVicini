import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

// Scheda evento sovrapposta (shallow routing): gira su mobile (Pixel 7: pannello dal basso, modale) e su desktop (pannello a destra, non modale).
const isWide = (page: Page) => (page.viewportSize()?.width ?? 0) >= 960;

async function firstCard(page: Page) {
	await page.goto('/?luogo=modena');
	const card = page.locator('[data-ev-id]').first();
	await expect(card).toBeVisible();
	const link = card.locator('a.stretched');
	return { card, link, title: (await link.innerText()).trim(), href: (await link.getAttribute('href'))! };
}

test('la card apre la scheda sul posto: URL dell’evento, titolo col focus, nessuna richiesta di dati', async ({ page }) => {
	const { link, title, href } = await firstCard(page);
	const requests: string[] = [];
	page.on('request', (r) => requests.push(new URL(r.url()).pathname));
	await link.click();
	const panel = page.getByTestId('event-panel');
	await expect(panel).toBeVisible();
	await expect(page).toHaveURL(new RegExp(`${href}$`));
	await expect(panel.getByRole('heading', { name: title })).toBeFocused();
	await expect(panel).toHaveAttribute('aria-modal', isWide(page) ? 'false' : 'true');
	// l'evento era già in memoria: nessuna pagina né dato dell'evento richiesti al server
	expect(requests.filter((p) => p.startsWith('/eventi/') || p.startsWith('/api/event'))).toEqual([]);
	// la lista sotto è ancora lì
	expect(new URL(page.url()).pathname).toBe(href);
	await expect(page.locator('h1')).toContainText('Cosa succede');
});

// Le righe dei bundle portano la fonte: la scheda la mostra senza aprire la pagina, e non dice «Redazione di Eventi Vicini» per un evento altrui.
test('la scheda di un evento da bundle mostra la fonte, mai «Redazione» né «vedi pagina completa»', async ({ page }) => {
	await page.goto('/?luogo=modena');
	await page.locator('[data-ev-id="seedJazz"] a.stretched').first().click();
	const panel = page.getByTestId('event-panel');
	await expect(panel).toBeVisible();
	await expect(panel.getByRole('link', { name: 'Comune di Modena' })).toHaveAttribute('href', 'https://www.comune.modena.it/eventi/jazz-in-piazza');
	await expect(panel.getByRole('link', { name: 'vedi pagina completa' })).toHaveCount(0);
	await expect(panel.getByText('Redazione di Eventi Vicini')).toHaveCount(0);
});

// #169: il link sta nella riga del bundle
test('la scheda di un evento con biglietti mostra il pulsante', async ({ page }) => {
	await page.goto('/?luogo=modena');
	await page.locator('[data-ev-id="seedJazz"] a.stretched').first().click();
	const panel = page.getByTestId('event-panel');
	await expect(panel.getByRole('link', { name: 'Biglietti' })).toHaveAttribute('href', 'https://example.org/biglietti');
});

test('con biglietti fuori vendita la scheda lo dice e non offre il link', async ({ page }) => {
	await page.goto('/?luogo=bologna');
	await page.locator('[data-ev-id="seedMostra"] a.stretched').first().click();
	const panel = page.getByTestId('event-panel');
	await expect(panel.getByText('Biglietti non in vendita')).toBeVisible();
	await expect(panel.locator('a[href="https://example.org/biglietti-mostra"]')).toHaveCount(0);
});

test('Esc e Indietro chiudono la scheda e riportano alla stessa vista, col focus sulla card', async ({ page }) => {
	const { link, href } = await firstCard(page);
	await link.click();
	const panel = page.getByTestId('event-panel');
	await expect(panel).toBeVisible();
	await page.keyboard.press('Escape');
	await expect(panel).toBeHidden();
	await expect(page).toHaveURL(/\/\?luogo=modena/);
	await expect(link).toBeFocused();

	await link.click();
	await expect(panel).toBeVisible();
	await page.goBack();
	await expect(panel).toBeHidden();
	await expect(page).toHaveURL(/\/\?luogo=modena/);
	await page.goForward();
	await expect(panel).toBeVisible();
	await expect(page).toHaveURL(new RegExp(`${href}$`));
});

test('il link diretto all’evento dà la pagina intera, senza scheda', async ({ page }) => {
	const { href } = await firstCard(page);
	await page.goto(href);
	await expect(page.getByTestId('event-panel')).toHaveCount(0);
	await expect(page.locator('h1')).toBeVisible();
	await expect(page.getByRole('link', { name: /Eventi a |Tutti gli eventi/ }).first()).toBeVisible();
});

test('Ctrl+clic apre la pagina dell’evento in una scheda del browser, non la scheda sovrapposta', async ({ page, context }) => {
	const { link } = await firstCard(page);
	const popup = context.waitForEvent('page');
	await link.click({ modifiers: ['Control'] });
	const tab = await popup;
	await expect(tab).toHaveURL(/\/eventi\//);
	await expect(page.getByTestId('event-panel')).toHaveCount(0);
});

test('su telefono la scheda è modale: il resto della pagina è inert; su desktop no', async ({ page }) => {
	const { link } = await firstCard(page);
	await link.click();
	await expect(page.getByTestId('event-panel')).toBeVisible();
	if (isWide(page)) await expect(page.locator('#main')).not.toHaveAttribute('inert', /.*/);
	else {
		await expect(page.locator('#main')).toHaveAttribute('inert', /.*/);
		await page.getByRole('button', { name: 'Chiudi scheda' }).first().click();
		await expect(page.getByTestId('event-panel')).toBeHidden();
		await expect(page.locator('#main')).not.toHaveAttribute('inert', /.*/);
	}
});

test('nessuna violazione seria di accessibilità, tema chiaro e scuro', async ({ page }) => {
	for (const theme of ['light', 'dark']) {
		await page.addInitScript((t) => localStorage.setItem('ev:theme', JSON.stringify(t)), theme);
		const { link } = await firstCard(page);
		await link.click();
		const panel = page.getByTestId('event-panel');
		await expect(panel).toBeVisible();
		const { violations } = await new AxeBuilder({ page })
			.include('[data-testid="event-panel"]')
			.withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
			.analyze();
		expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(' | ')}`), theme).toEqual([]);
	}
});
