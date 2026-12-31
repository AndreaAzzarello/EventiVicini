import { expect, test, type Locator, type Page } from '@playwright/test';
import { openMapSheet, openSuggestions, pickFirstEvent, suggestions } from './helpers';

// Pieghevoli, anche con il cambio di postura a pagina aperta. iPhone Duo: viewport CSS del post WebKit «Features for Safari 27.1»;
// gli altri sono valori indicativi da fonti terze. Solo larghezza e altezza: nessuna regola dedicata a un dispositivo.
// Limite: viewport ridimensionato (Chromium e WebKit di Playwright), non il dispositivo; env(safe-area-inset-*) vale 0.
const CLOSED = { width: 382, height: 580 };
const CLOSED_LAND = { width: 594, height: 368 };
const OPEN = { width: 669, height: 867 };
const OPEN_LAND = { width: 951, height: 585 };
const SPLIT = { width: 385, height: 571 };
const OTHERS = [
	{ width: 344, height: 829 }, // Galaxy Z Fold 6, copertina
	{ width: 474, height: 448 }, // Galaxy Z Flip, schermo esterno
	{ width: 436, height: 689 }, // Galaxy Z Fold 8 chiuso
	{ width: 924, height: 698 }, // Galaxy Z Fold 8 aperto
	{ width: 791, height: 820 }, // Pixel Fold aperto
	{ width: 984, height: 1016 } // Galaxy Z Fold 7 aperto
];

async function inViewport(page: Page, loc: Locator) {
	const vp = page.viewportSize()!;
	await expect
		.poll(async () => {
			const b = await loc.boundingBox();
			return !!b && b.x >= -1 && b.y >= -1 && b.x + b.width <= vp.width + 1 && b.y + b.height <= vp.height + 1;
		})
		.toBe(true);
}

/** Le tile di Leaflet coprono l'angolo in basso a destra: la mappa ha seguito il nuovo contenitore. */
const tilesCover = (map: Locator) =>
	expect
		.poll(() =>
			map.evaluate((el) => {
				const r = el.getBoundingClientRect();
				return [...el.querySelectorAll('.leaflet-tile')].some((t) => {
					const b = t.getBoundingClientRect();
					return b.right >= r.right - 2 && b.bottom >= r.bottom - 2;
				});
			})
		)
		.toBe(true);

for (const size of [CLOSED, CLOSED_LAND, OPEN, OPEN_LAND, SPLIT, ...OTHERS]) {
	test(`nessun overflow orizzontale a ${size.width}×${size.height}`, async ({ page }) => {
		await page.setViewportSize(size);
		for (const path of ['/?luogo=modena', '/?luogo=modena&vista=mappa', '/citta/modena', '/eventi/jazz-in-piazza-grande-seedJazz']) {
			await page.goto(path);
			await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
			await page.waitForLoadState('networkidle');
			expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), path).toBeLessThanOrEqual(0);
		}
	});
}

test('aperto in orizzontale lista e mappa sono affiancate; un iPhone sdraiato (956×400) tiene il selettore', async ({ page }) => {
	await page.setViewportSize(OPEN_LAND);
	await page.goto('/?luogo=modena');
	const map = page.getByRole('region', { name: 'Mappa degli eventi' });
	await expect(map).toBeVisible();
	await expect(page.locator('.toolbar')).toBeHidden();
	await expect(page.locator('[data-ev-id]').first()).toBeVisible();
	await page.locator('[data-ev-id]').nth(3).scrollIntoViewIfNeeded();
	await inViewport(page, map);
	await page.setViewportSize({ width: 956, height: 400 });
	await expect(page.locator('.toolbar')).toBeVisible();
});

for (const size of [CLOSED_LAND, ...OTHERS]) {
	test(`selettore o affiancate, scheda evento, date e ricerca usabili a ${size.width}×${size.height}`, async ({ page }) => {
		await page.setViewportSize(size);
		await page.goto('/?luogo=modena');
		await page.waitForLoadState('networkidle');
		const map = page.getByRole('region', { name: 'Mappa degli eventi' });
		const toolbar = page.locator('.toolbar');
		if (size.width >= 960) {
			await expect(toolbar).toBeHidden();
			await expect(page.locator('[data-ev-id]').first()).toBeVisible();
			await map.scrollIntoViewIfNeeded();
			await inViewport(page, map);
		} else {
			await page.getByRole('tab', { name: 'Mappa' }).click();
			await expect(map).toBeVisible();
			await map.evaluate((el) => el.scrollIntoView({ block: 'end' }));
			await inViewport(page, map);
			const bar = (await toolbar.boundingBox())!;
			expect((await map.boundingBox())!.y).toBeGreaterThanOrEqual(bar.y + bar.height);
			await page.getByRole('tab', { name: 'Lista' }).click();
		}

		await page.locator('[data-ev-id="seedJazz"] a.stretched').first().click();
		const panel = page.getByTestId('event-panel');
		await expect(panel).toBeVisible();
		await inViewport(page, panel);
		const tickets = panel.getByRole('link', { name: 'Biglietti' });
		await tickets.scrollIntoViewIfNeeded();
		await inViewport(page, tickets);
		await panel.getByRole('button', { name: 'Chiudi scheda' }).click();
		await expect(panel).toBeHidden();

		await page.getByRole('button', { name: 'Scegli date' }).click();
		const dialog = page.getByRole('dialog', { name: 'Scegli le date' });
		await inViewport(page, dialog);
		const apply = dialog.getByRole('button', { name: 'Applica' });
		await apply.scrollIntoViewIfNeeded();
		await inViewport(page, apply);
		await dialog.getByRole('button', { name: 'Annulla' }).click();

		await openSuggestions(page);
		await inViewport(page, page.locator('.pop'));
		await inViewport(page, suggestions(page).first());
	});
}

test('scheda evento aperta mentre il telefono si chiude e si riapre', async ({ page }) => {
	await page.setViewportSize(OPEN_LAND);
	await page.goto('/?luogo=modena');
	const link = page.locator('[data-ev-id] a.stretched').first();
	await link.click();
	const panel = page.getByTestId('event-panel');
	await expect(panel).toHaveAttribute('aria-modal', 'false');
	await link.focus();
	await page.setViewportSize(CLOSED);
	await expect(panel).toHaveAttribute('aria-modal', 'true');
	await expect(page.locator('#main')).toHaveAttribute('inert', /.*/);
	await expect(panel.locator('[data-detail-title]')).toBeFocused();
	await inViewport(page, panel);
	await page.setViewportSize(OPEN_LAND);
	await expect(panel).toHaveAttribute('aria-modal', 'false');
	await expect(page.locator('#main')).not.toHaveAttribute('inert', /.*/);
	await panel.getByRole('button', { name: 'Chiudi scheda' }).click();
	await expect(panel).toBeHidden();
});

test('mappa e anteprima attraversano le posture senza ricarica', async ({ page }) => {
	await page.setViewportSize(CLOSED);
	await page.goto('/?luogo=modena&vista=mappa');
	const { map, sheet } = await openMapSheet(page);
	await pickFirstEvent(sheet);
	for (const size of [OPEN, OPEN_LAND, CLOSED]) {
		await page.setViewportSize(size);
		await map.evaluate((el) => el.scrollIntoView({ block: 'center' }));
		await tilesCover(map);
		await expect(sheet).toBeVisible();
		if (size === OPEN_LAND) await expect(sheet).toHaveAttribute('data-side', /top|bottom/);
		else await expect(sheet).not.toHaveAttribute('data-side', /.*/);
		await expect
			.poll(async () => {
				const m = (await map.boundingBox())!;
				const s = (await sheet.boundingBox())!;
				return s.x >= m.x - 1 && s.x + s.width <= m.x + m.width + 1 && s.y >= m.y - 1 && s.y + s.height <= m.y + m.height + 1;
			})
			.toBe(true);
	}
});

test('scheda aperta dall’anteprima, poi il telefono si apre: l’anteprima si chiude, la scheda resta', async ({ page }) => {
	await page.setViewportSize(CLOSED);
	await page.goto('/?luogo=modena&vista=mappa');
	const { sheet } = await openMapSheet(page);
	await pickFirstEvent(sheet);
	await sheet.getByRole('link', { name: 'Apri scheda' }).click();
	const panel = page.getByTestId('event-panel');
	await expect(panel).toBeVisible();
	await page.setViewportSize(OPEN_LAND);
	await expect(panel).toHaveAttribute('aria-modal', 'false');
	await expect(sheet).toHaveCount(0);
	await expect(page.locator('#main')).not.toHaveAttribute('inert', /.*/);
	await page.setViewportSize(CLOSED);
	await expect(panel).toHaveAttribute('aria-modal', 'true');
	await panel.getByRole('button', { name: 'Chiudi scheda' }).click();
	await expect(panel).toBeHidden();
});
