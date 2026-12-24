import { expect, test, type Page } from '@playwright/test';
import { signInByEmail } from './helpers';

for (const [width, height] of [[320, 640], [360, 740], [390, 844]]) {
	test(`header e pagine senza overflow orizzontale a ${width}px`, async ({ page }) => {
		await page.setViewportSize({ width, height });
		for (const path of [
			'/',
			'/?luogo=modena&vista=mappa',
			'/?luogo=bologna', // con la sezione "In corso" compatta
			'/?luogo=modena&q=zzzzqq', // stato vuoto
			'/citta/modena',
			'/regione/emilia-romagna',
			'/eventi/jazz-in-piazza-grande-seedJazz',
			'/eventi/sagra-della-piadina-seedCesena' // luogo da confermare
		]) {
			await page.goto(path);
			await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
			const { sw, cw } = await page.evaluate(() => ({
				sw: document.documentElement.scrollWidth,
				cw: document.documentElement.clientWidth
			}));
			expect(sw, path).toBeLessThanOrEqual(cw);
			const box = await page.getByRole('button', { name: 'Cambia tema chiaro/scuro' }).boundingBox();
			expect(box!.x + box!.width, path).toBeLessThanOrEqual(width);
		}
	});
}

async function brandIntact(page: Page, width: number, label: string) {
	const brand = await page.locator('.brand span').evaluate((el) => ({ sw: el.scrollWidth, cw: el.clientWidth, text: el.textContent }));
	expect(brand.text, label).toBe('Eventi Vicini');
	expect(brand.sw, `${label}: marchio troncato`).toBeLessThanOrEqual(brand.cw);
	const nav = await page.locator('nav[aria-label="Principale"]').boundingBox();
	expect(nav!.x + nav!.width, `${label}: azioni fuori schermo`).toBeLessThanOrEqual(width);
}

for (const width of [360, 390]) {
	test(`il marchio "Eventi Vicini" resta intero a ${width}px, anche con account e admin`, async ({ page }) => {
		await page.setViewportSize({ width, height: 740 });
		await page.goto('/');
		await brandIntact(page, width, 'anonimo');
		await signInByEmail(page, 'eventivicini.info@gmail.com', '/');
		await brandIntact(page, width, 'admin');
		// "Admin" non sta più nell'header stretto: si apre dall'account
		await expect(page.locator('nav[aria-label="Principale"] a[href="/admin"]')).toBeHidden();
		await page.goto('/account');
		await page.getByRole('link', { name: 'Area admin' }).click();
		await expect(page).toHaveURL(/\/admin$/);
	});
}

const overflow = (page: Page) =>
	page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

/** Nodi che escono a destra dal viewport (solo diagnostica: nel messaggio del test compare il colpevole, non un numero). */
const offenders = (page: Page) =>
	page.evaluate(() => {
		const cw = document.documentElement.clientWidth;
		return [...document.querySelectorAll('body *')]
			.filter((el) => el.getBoundingClientRect().width && el.getBoundingClientRect().right > cw + 0.5)
			.slice(0, 5)
			.map((el) => `${el.tagName.toLowerCase()}.${(el as HTMLElement).className} «${(el.textContent ?? '').slice(0, 30)}»`);
	});

test('accedi, proponi, account e tutte le viste admin senza scroll orizzontale a 360px', async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 740 });
	for (const path of ['/accedi', '/proponi', '/proponi?da=social']) {
		await page.goto(path);
		await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
		expect(await overflow(page), path).toBeLessThanOrEqual(0);
	}
	await signInByEmail(page, 'eventivicini.info@gmail.com', '/proponi');
	for (const path of ['/proponi', '/proponi?da=social', '/account', '/admin', '/admin/proposte', '/admin/statistiche', '/admin/stile', '/admin/eventi/nuovo', '/admin/eventi/seedJazz']) {
		await page.goto(path);
		await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
		await page.waitForLoadState('networkidle');
		expect(await overflow(page), `${path}: ${(await offenders(page)).join(' | ')}`).toBeLessThanOrEqual(0);
	}
});

// Su Linux (CI) system-ui è DejaVu Sans, più largo di Segoe UI: con Verdana (stessa larghezza) il difetto si vede anche su Windows (#48).
test('/admin/stile senza scroll orizzontale a 360px anche con un font di sistema largo', async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 740 });
	await signInByEmail(page, 'eventivicini.info@gmail.com', '/admin/stile');
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
	await page.waitForLoadState('networkidle');
	await page.addStyleTag({ content: ':root { --font-body: Verdana, sans-serif !important; } body { font-family: Verdana, sans-serif !important; }' });
	expect(await overflow(page), (await offenders(page)).join(' | ')).toBeLessThanOrEqual(0);
});

const WIDE_FONT = ':root { --font-body: Verdana, sans-serif !important; } body { font-family: Verdana, sans-serif !important; }';

test('scheda evento senza scroll orizzontale a 320px anche con un font di sistema largo', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 640 });
	await page.goto('/eventi/jazz-in-piazza-grande-seedJazz');
	await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
	await page.waitForLoadState('networkidle');
	await page.addStyleTag({ content: WIDE_FONT });
	expect(await overflow(page), (await offenders(page)).join(' | ')).toBeLessThanOrEqual(0);
	// e le etichette che vanno a capo non schiacciano le icone delle azioni
	const icons = await page.locator('.actions.has-ticket svg').evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().width)));
	expect(Math.min(...icons), `larghezze icone: ${icons.join(', ')}`).toBeGreaterThanOrEqual(16);
});

// Il margine sopra la piega non dipende da un riepilogo su una riga: con un nome lungo (o un font largo) va a capo (#48).
test('home a 360×640: prima card intera anche con il riepilogo su due righe', async ({ page }) => {
	await page.setViewportSize({ width: 360, height: 640 });
	await page.goto(`/?nome=${encodeURIComponent("Reggio nell'Emilia")}&lat=44.6471&lng=10.9252`);
	await page.waitForLoadState('networkidle');
	await page.addStyleTag({ content: WIDE_FONT });
	const box = (await page.locator('[data-ev-id]').first().boundingBox())!;
	expect(box.y + box.height).toBeLessThanOrEqual(640);
});

// Riga «Segnala un evento» e modulo dai social: nessuno scroll orizzontale anche a 320 px.
test('segnala dai social, riga in elenco e scheda evento senza scroll orizzontale a 320px', async ({ page }) => {
	await page.setViewportSize({ width: 320, height: 640 });
	for (const path of ['/citta/torino', '/?luogo=modena', '/eventi/jazz-in-piazza-grande-seedJazz', '/proponi?da=social']) {
		await page.goto(path);
		await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
		await page.waitForLoadState('networkidle');
		expect(await overflow(page), `${path}: ${(await offenders(page)).join(' | ')}`).toBeLessThanOrEqual(0);
	}
});
