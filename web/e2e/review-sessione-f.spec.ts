import { expect, test } from '@playwright/test';
import { mkdirSync } from 'node:fs';

// Fotogrammi di revisione della sessione F (non fanno parte dei test): REVIEW_SHOTS=<cartella> → web/.review/<cartella>/
// Home, scheda aperta, prima visita (con la mappa dell'Italia da 1024 px), città e regione, a 320/360/390/1280 px, nei due temi.
const OUT = process.env.REVIEW_SHOTS;
test.skip(!OUT, 'impostare REVIEW_SHOTS=<cartella>');
test.use({ isMobile: false, hasTouch: false });

for (const w of [320, 360, 390, 1280, 1600, 1920]) {
	for (const theme of ['light', 'dark']) {
		test(`sessione F ${w}px ${theme}`, async ({ page, context }) => {
			const dir = `.review/${OUT}`;
			mkdirSync(dir, { recursive: true });
			const h = w >= 1024 ? 800 : 780;
			await page.setViewportSize({ width: w, height: h });
			await page.addInitScript((t) => localStorage.setItem('ev:theme', JSON.stringify(t)), theme);
			const shot = (name: string) => page.screenshot({ path: `${dir}/${name}-${w}-${theme}.png` });

			await page.goto('/?luogo=modena');
			await expect(page.locator('[data-ev-id]').first()).toBeVisible();
			await page.waitForTimeout(800);
			await shot('home');
			await page.locator('[data-ev-id] a.stretched').first().click();
			await expect(page.getByTestId('event-panel')).toBeVisible();
			await page.waitForTimeout(500);
			await shot('scheda');

			await page.goto('/citta/modena');
			await page.waitForTimeout(1200);
			await shot('citta');
			await page.goto('/regione/emilia-romagna');
			await page.waitForTimeout(1200);
			await shot('regione');

			// prima visita: nessun luogo salvato
			await context.clearCookies();
			await page.evaluate(() => localStorage.removeItem('ev:place'));
			await page.goto('/');
			await page.waitForTimeout(1500);
			await shot('prima-visita');
		});
	}
}
