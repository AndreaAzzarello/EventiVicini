import { expect, test, type Page } from '@playwright/test';

// Da 1024 px lista (380 px) + mappa riempiono il contenuto largo: margini sinistro e destro uguali a ogni larghezza,
// header allineato alla lista e scheda sovrapposta allineata al bordo destro della mappa.
test.use({ isMobile: false, hasTouch: false });

const VIEWS = [
	{ name: 'home con luogo', path: '/?luogo=modena', grid: '.split' },
	{ name: 'città', path: '/citta/modena', grid: '.cols' },
	{ name: 'regione', path: '/regione/emilia-romagna', grid: '.cols' }
] as const;

async function boxes(page: Page, grid: string) {
	const list = page.locator(`${grid} > :first-child`).first();
	const map = page.locator(`${grid} > :last-child`).first();
	await expect(map).toBeVisible();
	const l = (await list.boundingBox())!;
	const m = (await map.boundingBox())!;
	return { l, m, width: page.viewportSize()!.width };
}

for (const width of [1280, 1600, 1920]) {
	for (const view of VIEWS) {
		test(`${view.name} a ${width} px: margini uguali e lista da 380 px`, async ({ page }) => {
			await page.setViewportSize({ width, height: 900 });
			await page.goto(view.path);
			await expect(page.locator(`${view.grid} > :last-child`).first()).toBeVisible();
			await page.waitForTimeout(300); // la mappa carica dopo il matchMedia
			const { l, m, width: vw } = await boxes(page, view.grid);
			const left = l.x;
			const right = vw - (m.x + m.width);
			expect(Math.abs(left - right), `sinistro ${left}, destro ${right}`).toBeLessThanOrEqual(2);
			expect(Math.abs(l.width - 380)).toBeLessThanOrEqual(1);
			const brand = (await page.locator('.site-header .brand').boundingBox())!;
			expect(Math.abs(brand.x - left), 'header allineato alla lista').toBeLessThanOrEqual(2);
		});
	}

	test(`home a ${width} px: la scheda sovrapposta finisce dove finisce la mappa`, async ({ page }) => {
		await page.setViewportSize({ width, height: 900 });
		await page.goto('/?luogo=modena');
		await page.locator('[data-ev-id] a.stretched').first().click();
		const panel = page.getByTestId('event-panel');
		await expect(panel).toBeVisible();
		await page.waitForTimeout(400); // fine dell'animazione di ingresso
		const p = (await panel.boundingBox())!;
		const { m } = await boxes(page, '.split');
		expect(Math.abs(p.x + p.width - (m.x + m.width))).toBeLessThanOrEqual(2);
	});
}
