import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

// #24: «Condividi» nelle pagine città e taglio, con testo pronto e link con i filtri attivi.
test('senza Web Share copia il link con i filtri scelti', async ({ page, context }) => {
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	await page.goto('/citta/modena');
	await page.evaluate(() => Object.defineProperty(navigator, 'share', { value: undefined }));
	await page.getByRole('group', { name: 'Filtri' }).getByRole('button', { name: 'Domani' }).click();
	await page.getByRole('button', { name: 'Condividi' }).click();
	await expect(page.getByText('Link copiato negli appunti.')).toBeVisible();
	expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(/\/citta\/modena\?quando=domani$/);
});

test('con Web Share passa testo leggibile e link del taglio', async ({ page }) => {
	await page.addInitScript(() => {
		Object.defineProperty(navigator, 'share', { value: async (d: ShareData) => Object.assign(window, { shared: d }) });
	});
	await page.goto('/citta/torino/weekend');
	const chip = page.getByRole('group', { name: 'Filtri' }).getByRole('button', { name: 'Bambini' });
	await chip.click();
	await expect(chip).toHaveAttribute('aria-pressed', 'true');
	await page.getByRole('button', { name: 'Condividi' }).click();
	const shared = await page.evaluate(() => (window as unknown as { shared: ShareData }).shared);
	expect(shared.text).toBe('Weekend con bambini a Torino');
	expect(shared.url).toMatch(/\/citta\/torino\/weekend\?bambini=1$/);
});

for (const colorScheme of ['light', 'dark'] as const) {
	test(`360 px senza overflow e axe, tema ${colorScheme}`, async ({ page }) => {
		await page.emulateMedia({ colorScheme });
		await page.setViewportSize({ width: 360, height: 740 });
		for (const path of ['/citta/modena', '/citta/torino/gratis', '/?luogo=modena&quando=stasera']) {
			await page.goto(path);
			await expect(page.getByRole('button', { name: 'Stasera', exact: true })).toBeVisible();
			expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), path).toBeLessThanOrEqual(0);
			const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
			expect(violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => v.id), path).toEqual([]);
			await page.screenshot({ path: `test-results/condividi-${colorScheme}-${path.replace(/\W+/g, '-')}.png` });
		}
	});
}
