import { expect, test, type Page } from '@playwright/test';
import { mkdirSync } from 'node:fs';

// Schermate del README (non fanno parte dei test): README_SHOTS=1 → docs/screenshots/<vista>-<chiaro|scuro>.png, PNG a DPR 1.
// Dati: solo il seed degli emulatori (global-setup), luogo Modena dallo storageState della config. Comando in DESIGN.md
// («Screenshot di revisione»). Le date nelle card seguono il giorno in cui si lanciano.
test.skip(!process.env.README_SHOTS, 'impostare README_SHOTS=1');

const OUT = '../docs/screenshots';
const THEMES = [
	['light', 'chiaro'],
	['dark', 'scuro']
] as const;
const MODENA = { lat: 44.6471, lng: 10.9252 };

async function prepare(page: Page, theme: string) {
	mkdirSync(OUT, { recursive: true });
	await page.addInitScript((t) => localStorage.setItem('ev:theme', JSON.stringify(t)), theme);
}

/** Aspetta lista, mappa e tile: la schermata non deve avere riquadri grigi. */
async function settle(page: Page) {
	await expect(page.locator('[data-ev-id]').first()).toBeVisible();
	await page.waitForLoadState('networkidle');
	await page.waitForTimeout(800);
}

async function openPanel(page: Page) {
	await page.locator('[data-ev-id] a.stretched').first().click();
	await expect(page.getByTestId('event-panel')).toBeVisible();
	await page.waitForLoadState('networkidle');
	await page.waitForTimeout(600); // transizione del pannello (--dur-view, 250 ms) e foto in dissolvenza
}

test.describe('desktop 1280x800', () => {
	test.use({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1, isMobile: false, hasTouch: false });

	for (const [theme, name] of THEMES) {
		test(`home e scheda ${name}`, async ({ page }) => {
			await prepare(page, theme);
			await page.goto('/?luogo=modena');
			await settle(page);
			await page.screenshot({ path: `${OUT}/home-desktop-${name}.png` });
			await openPanel(page);
			await page.screenshot({ path: `${OUT}/scheda-desktop-${name}.png` });
		});

		test(`anteprima mappa ${name}`, async ({ page }) => {
			await prepare(page, theme);
			// Come e2e/map-popover.spec.ts: nel seed nessun evento condivide le coordinate, quindi solo nel browser di questa prova
			// gli eventi di Modena si portano sullo stesso punto. Il popover si apre su un gruppo di eventi nello stesso luogo.
			await page.route('**/api/events?**', async (route) => {
				const res = await route.fetch();
				const list = (await res.json()) as { lat: number; lng: number }[];
				for (const e of list)
					if (Math.abs(e.lat - MODENA.lat) < 0.02 && Math.abs(e.lng - MODENA.lng) < 0.02) Object.assign(e, MODENA);
				await route.fulfill({ response: res, json: list });
			});
			await page.goto('/?luogo=modena');
			await settle(page);
			const reply = page.waitForResponse((r) => r.url().includes('/api/events?') && r.url().includes('r=50'));
			await page.getByLabel('Distanza massima').selectOption({ label: 'Entro 50 km' });
			await reply;
			const map = page.getByRole('region', { name: 'Mappa degli eventi' });
			const sheet = page.getByTestId('map-sheet');
			// Un clic su un gruppo di luoghi diversi fa zoom; si riprova finché resta il gruppo di Modena, che apre il popover.
			for (let i = 0; i < 8 && !(await sheet.isVisible()); i++) {
				await page.waitForTimeout(700);
				const cluster = map.locator('.ev-cluster').first();
				if (!(await cluster.isVisible())) break;
				await cluster.click();
				await page.waitForTimeout(700);
			}
			await expect(sheet, 'nessun popover: nessun gruppo di eventi nello stesso luogo sulla mappa').toBeVisible();
			await page.waitForLoadState('networkidle');
			await page.waitForTimeout(600);
			await page.screenshot({ path: `${OUT}/anteprima-mappa-desktop-${name}.png` });
		});
	}
});

test.describe('telefono 390x844', () => {
	test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, isMobile: true, hasTouch: true });

	for (const [theme, name] of THEMES) {
		test(`scheda ${name}`, async ({ page }) => {
			await prepare(page, theme);
			await page.goto('/?luogo=modena');
			await settle(page);
			await openPanel(page);
			await page.screenshot({ path: `${OUT}/scheda-telefono-${name}.png` });
		});
	}
});
