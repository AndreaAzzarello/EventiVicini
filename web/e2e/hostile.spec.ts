import { readFileSync } from 'node:fs';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { patchDocument, signInByEmail } from './helpers';

// Contenuto ostile (seed SEED_XSS: eventi xssUno e xssDue) reso nel browser vero. Parte solo con SEED_XSS=1:
// `npm run test:e2e:hostile` (emulators:exec, si chiude da solo). Senza la variabile i test sono saltati.
test.skip(!process.env.SEED_XSS, 'serve SEED_XSS=1: eventi ostili solo sull’emulatore');

async function spy(page: Page) {
	const problems: string[] = [];
	const dialogs: string[] = [];
	page.on('dialog', async (d) => (dialogs.push(d.message()), await d.dismiss()));
	page.on('console', (m) => /Content Security Policy|violates the following|hydration_mismatch/i.test(m.text()) && problems.push(m.text()));
	page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
	await page.addInitScript(() => {
		// i payload di prova chiamano alert(n): qui nessuno deve arrivare a eseguire codice
		(window as unknown as { __xss?: number[] }).__xss = [];
	});
	return { problems, dialogs };
}

/** Dopo il rendering: nessun elemento iniettato, nessun URL pericoloso negli attributi. */
async function assertClean(page: Page) {
	const bad = await page.evaluate(() => {
		const out: string[] = [];
		for (const s of document.querySelectorAll('script')) {
			const t = s.textContent ?? '';
			// un <script> iniettato conterrebbe il payload come codice; nel payload di idratazione di SvelteKit e nel JSON-LD compare solo dentro stringhe
			if (/^\s*alert\(\d+\)\s*;?\s*$/.test(t)) out.push(`script iniettato: ${t.slice(0, 60)}`);
		}
		if (document.querySelector('img[onerror], svg[onload], [onload], [onerror]')) out.push('attributo on* iniettato');
		for (const el of document.querySelectorAll('[href],[src],[action],[formaction]')) {
			for (const a of ['href', 'src', 'action', 'formaction']) {
				const v = el.getAttribute(a);
				if (v && /^\s*(javascript|data|vbscript):/i.test(v) && !(a === 'src' && /^data:image\//i.test(v))) out.push(`${a}=${v.slice(0, 40)}`);
			}
		}
		// immagini solo https (safeImageUrl): né src né candidati di srcset in chiaro
		for (const el of document.querySelectorAll('img[src], img[srcset], source[srcset]')) {
			const cands = [el.getAttribute('src'), ...(el.getAttribute('srcset') ?? '').split(',').map((s) => s.trim().split(/\s+/)[0])];
			for (const c of cands) if (c && /^http:/i.test(c)) out.push(`immagine http: ${c.slice(0, 60)}`);
		}
		for (const a of document.querySelectorAll('a[target="_blank"]')) {
			if (!/noopener/.test(a.getAttribute('rel') ?? '')) out.push(`target=_blank senza noopener: ${a.getAttribute('href')}`);
		}
		const g = window as unknown as { __xss?: number[]; alert: unknown };
		if (typeof g.alert !== 'function') out.push('alert sostituito');
		return out;
	});
	expect(bad).toEqual([]);
}

// Lo slug iniziale non conta: l'evento si risolve dall'id finale (idFromSlug).
const detailPath = async (_page: Page, id: string) => `/eventi/x-${id}`;

test('home e città: titoli ostili come testo, nessun codice eseguito', async ({ page }) => {
	const { problems, dialogs } = await spy(page);
	for (const url of ['/?luogo=modena', '/citta/modena']) {
		await page.goto(url);
		await page.waitForLoadState('networkidle');
		await expect(page.locator('body')).toContainText('Prova');
		// il testo del payload compare letterale, non come elemento
		await expect(page.locator('main img[src="x"]')).toHaveCount(0);
		await assertClean(page);
	}
	expect(dialogs).toEqual([]);
	expect(problems).toEqual([]);
});

test.describe('dettaglio', () => {
	for (const id of ['xssUno', 'xssDue']) {
		test(`evento ${id}: nessun dialog, nessun elemento iniettato, JSON-LD valido`, async ({ page }) => {
			const { problems, dialogs } = await spy(page);
			await page.goto(await detailPath(page, id));
			await page.waitForLoadState('networkidle');
			await expect(page.locator('h1')).toBeVisible();
			await assertClean(page);

			const ld = await page.locator('script[type="application/ld+json"]').allTextContents();
			expect(ld.length).toBeGreaterThan(0);
			for (const t of ld) {
				expect(() => JSON.parse(t)).not.toThrow();
				expect(t).not.toMatch(/<\/script/i);
				expect(t).not.toContain('<!--');
				// i campi che sono URL (url, image, offers.url) non portano schemi pericolosi; l'indirizzo di prova «data:text/html…» è solo testo
				const urls: unknown[] = [];
				JSON.parse(t, (k, v) => (['url', 'image', 'sameAs'].includes(k) && urls.push(v), v));
				for (const u of urls.flat()) expect(String(u)).not.toMatch(/^\s*(javascript|data|vbscript):/i);
			}
			expect(dialogs).toEqual([]);
			expect(problems).toEqual([]);
		});
	}

	test('xssUno: i link ostili (biglietti, fonte) non diventano href pericolosi', async ({ page }) => {
		await spy(page);
		await page.goto(await detailPath(page, 'xssUno'));
		const hrefs = await page.locator('main a[href]').evaluateAll((as) => as.map((a) => a.getAttribute('href') ?? ''));
		expect(hrefs.filter((h) => /^\s*(javascript|data):/i.test(h))).toEqual([]);
		await expect(page.locator('main img[src^="javascript:"]')).toHaveCount(0);
	});

	test('xssDue: il file .ics scaricato non ha righe né eventi iniettati', async ({ page }) => {
		await spy(page);
		await page.goto(await detailPath(page, 'xssDue'));
		const [download] = await Promise.all([
			page.waitForEvent('download'),
			page.getByRole('button', { name: 'Aggiungi al calendario' }).click()
		]);
		const text = readFileSync((await download.path())!, 'utf8');
		const lines = text.split('\r\n').filter(Boolean);
		expect(lines.filter((l) => l === 'BEGIN:VEVENT')).toHaveLength(1);
		expect(lines.filter((l) => l === 'END:VEVENT')).toHaveLength(1);
		expect(lines.some((l) => /^ATTENDEE/i.test(l))).toBe(false);
		expect(lines.some((l) => /^SUMMARY:iniettato/i.test(l))).toBe(false);
	});
});

// xssTre è l'unico evento ostile i cui link sopravvivono a safeUrl (il parser li codifica): qui si prova rel/target di infoUrl e fonte.
// xssUno e xssDue hanno infoUrl scartati (javascript:, host non valido): il link non deve esistere.
const INFO = 'Sito dell’organizzatore';
const TITLE_UNO = 'Prova <img src=x onerror=alert(1)> </script><script>alert(2)</script>';
const TITLE_TRE = 'Prova tre </title><script>alert(15)</script>';

async function expectInfoLink(scope: Locator, infoName: string) {
	const info = scope.getByRole('link', { name: infoName });
	await expect(info).toHaveCount(1);
	await expect(info).toHaveAttribute('target', '_blank');
	await expect(info).toHaveAttribute('rel', 'noopener noreferrer nofollow');
	expect(await info.getAttribute('href')).toMatch(/^https:\/\/example\.org\/[^"<>\s]*$/);
}

// Scheda sovrapposta: le righe dei bundle non portano source/sourceUrl, quindi niente fonte né licenza, mai «Redazione», e il rimando alla pagina.
// TODO con source/sourceUrl in FIELDS: nel pannello si verificheranno anche fonte e licenza (come expectTreLinks).
async function expectTrePanelLinks(panel: Locator) {
	await expectInfoLink(panel, INFO);
	const full = panel.getByRole('link', { name: 'vedi pagina completa', exact: true });
	await expect(full).toHaveCount(1);
	expect(await full.getAttribute('href')).toMatch(/^\/eventi\/[^"<>\s]*-xssTre$/);
	await expect(panel.getByText('Redazione di Eventi Vicini')).toHaveCount(0);
	await expect(panel.locator('svg[onload], img[onerror]')).toHaveCount(0);
}

async function expectTreLinks(scope: Locator, infoName: string) {
	await expectInfoLink(scope, infoName);
	const src = scope.getByRole('link', { name: 'Comune di Firenze' });
	await expect(src).toHaveCount(1);
	await expect(src).toHaveAttribute('target', '_blank');
	await expect(src).toHaveAttribute('rel', /noopener/);
	expect(await src.getAttribute('href')).toMatch(/^https:\/\/www\.destinationflorence\.com\/it\/eventi\/x[^"<>\s]*$/);
	await expect(scope.getByRole('link', { name: 'CC BY 4.0' })).toHaveAttribute('rel', /license/);
	await expect(scope.locator('svg[onload], img[onerror]')).toHaveCount(0);
}

test.describe('infoUrl e fonte', () => {
	for (const id of ['xssUno', 'xssDue']) {
		test(`pagina ${id}: nessun link al sito dell’organizzatore`, async ({ page }) => {
			await spy(page);
			await page.goto(await detailPath(page, id));
			await expect(page.locator('h1')).toBeVisible();
			await expect(page.getByText(INFO)).toHaveCount(0);
		});
	}

	test('pagina xssTre: link dell’organizzatore e della fonte solo http(s), con target e rel giusti', async ({ page }) => {
		const { problems, dialogs } = await spy(page);
		await page.goto(await detailPath(page, 'xssTre'));
		await expect(page.locator('h1')).toBeVisible();
		await expectTreLinks(page.locator('main'), 'example.org');
		await assertClean(page);
		expect(dialogs).toEqual([]);
		expect(problems).toEqual([]);
	});

	// La scheda sovrapposta legge le righe dei bundle (rowToEvent), non il documento: percorso diverso dalla pagina.
	for (const [label, size] of [['telefono', null], ['desktop 1280 px', { width: 1280, height: 800 }]] as const) {
		for (const id of ['xssUno', 'xssDue', 'xssTre']) {
			test(`scheda sovrapposta (${label}) ${id}: nessun elemento iniettato, link giusti`, async ({ page }) => {
				const { problems, dialogs } = await spy(page);
				if (size) await page.setViewportSize(size);
				await page.goto('/?luogo=modena');
				await page.locator(`[data-ev-id="${id}"] a.stretched`).first().click();
				const panel = page.getByTestId('event-panel');
				await expect(panel).toBeVisible();
				await expect(panel).toHaveAttribute('aria-modal', size ? 'false' : 'true');
				if (id === 'xssTre') await expectTrePanelLinks(panel);
				else await expect(panel.getByText(INFO)).toHaveCount(0);
				await assertClean(page);
				expect(dialogs).toEqual([]);
				expect(problems).toEqual([]);
			});
		}
	}
});

test.describe('title, meta e og', () => {
	for (const [id, title] of [['xssUno', TITLE_UNO], ['xssTre', TITLE_TRE]] as const) {
		test(`evento ${id}: titolo e descrizione restano testo (HTML del server e DOM)`, async ({ page }) => {
			await spy(page);
			const html = await (await page.request.get(await detailPath(page, id))).text();
			expect(html.match(/<title[ >]/g)).toHaveLength(1);
			// «<meta …»: la descrizione finisce anche come testo in <p class="desc"> e Svelte non escapa «"» nel testo
			expect(html.match(/<meta property="og:title"/g)).toHaveLength(1);
			for (const raw of ['<script>alert(', '<svg onload', '<img src=x', '</title><script', '<meta property="og:title" content="falso"'])
				expect(html, raw).not.toContain(raw);

			await page.goto(await detailPath(page, id));
			expect(await page.title()).toContain(title);
			await expect(page.locator('meta[property="og:title"]')).toHaveCount(1);
			await expect(page.locator('meta[property="og:title"]')).toHaveAttribute('content', title);
			await expect(page.locator('meta[name="description"]')).toHaveCount(1);
			const image = (await page.locator('meta[property="og:image"]').getAttribute('content')) ?? '';
			expect(image).not.toMatch(/^\s*(javascript|data|vbscript):/i);
			if (id === 'xssTre') expect(image).toBe('https://example.org/tre.jpg'); // l'http dell'immagine diventa https
		});
	}

	test('xssDue (a capo nel titolo): un solo title, og:title e description', async ({ page }) => {
		await spy(page);
		const html = await (await page.request.get(await detailPath(page, 'xssDue'))).text();
		expect(html.match(/<title[ >]/g)).toHaveLength(1);
		expect(html.match(/<meta property="og:title"/g)).toHaveLength(1);
		expect(html.match(/name="description"/g)).toHaveLength(1);
	});
});

test('immagini http: mai richieste né rese in chiaro (home, evento con http, xssTre)', async ({ page }) => {
	const { problems, dialogs } = await spy(page);
	const insecure: string[] = [];
	page.on('request', (r) => r.resourceType() === 'image' && /^http:\/\/(?!localhost|127\.0\.0\.1)/.test(r.url()) && insecure.push(r.url()));
	for (const url of ['/?luogo=modena', await detailPath(page, 'seedMercato'), await detailPath(page, 'xssTre')]) {
		await page.goto(url);
		await page.waitForLoadState('networkidle');
		await assertClean(page);
	}
	expect(insecure).toEqual([]);
	expect(dialogs).toEqual([]);
	expect(problems).toEqual([]);
});

// Solo il ripiego di /sitemap.xml: nell'emulatore non ci sono i bundle sm_*, quindi sm_eventi_N risponde 404 e non si prova.
test('sitemap.xml: XML valido, solo URL assoluti http(s) della stessa origine, senza caratteri pericolosi', async ({ page }) => {
	const res = await page.request.get('/sitemap.xml');
	expect(res.ok()).toBe(true);
	const { broken, locs } = await page.evaluate((xml) => {
		const d = new DOMParser().parseFromString(xml, 'application/xml');
		return { broken: !!d.querySelector('parsererror'), locs: [...d.querySelectorAll('loc')].map((l) => l.textContent ?? '') };
	}, await res.text());
	expect(broken).toBe(false);
	expect(locs.length).toBeGreaterThan(0);
	for (const l of locs) {
		expect(l, l).not.toMatch(/["<>\s]|javascript:/i);
		expect(['http:', 'https:']).toContain(new URL(l).protocol);
	}
	expect(new Set(locs.map((l) => new URL(l).origin)).size).toBe(1);
	for (const id of ['xssUno', 'xssDue', 'xssTre']) expect(locs.some((l) => l.endsWith(`-${id}`)), id).toBe(true);
});

// Fonti Firenze e Calabria (CC BY 4.0): link e licenza solo per l'host giusto. Eventi scritti nell'emulatore come amministratore.
test.describe('fonti Firenze e Calabria', () => {
	const fields = (title: string, sourceUrl: string) => ({
		title: { stringValue: title },
		shortDescription: { stringValue: 'Prova' },
		category: { stringValue: 'culture' },
		priceType: { stringValue: 'free' },
		startTime: { integerValue: String(Date.now() + 5 * 86_400_000) },
		endTime: { integerValue: String(Date.now() + 5 * 86_400_000 + 3_600_000) },
		venueName: { stringValue: 'Piazza' },
		address: { stringValue: 'Via Roma 1' },
		lat: { doubleValue: 39.3 },
		lng: { doubleValue: 16.25 },
		imageUrl: { stringValue: '' },
		ticketUrl: { stringValue: '' },
		tags: { arrayValue: { values: [] } },
		geohash: { stringValue: 'sovv' },
		city: { stringValue: 'Cosenza' },
		citySlug: { stringValue: 'cosenza' },
		province: { stringValue: 'CS' },
		region: { stringValue: 'Calabria' },
		source: { stringValue: 'scraper' },
		sourceUrl: { stringValue: sourceUrl }
	});

	test.beforeAll(async () => {
		await patchDocument('events/fonteCalabria', fields('Fonte Calabria', 'https://calabriastraordinaria.it/e/1"><svg onload=alert(19)>'));
		await patchDocument('events/fonteFinta', fields('Fonte finta', 'https://calabriastraordinaria.it.evil.example/e/1'));
		await patchDocument('events/fonteJs', fields('Fonte javascript', 'javascript://calabriastraordinaria.it/%0aalert(20)'));
	});

	test('Calabria: link codificato e licenza CC BY 4.0', async ({ page }) => {
		const { dialogs } = await spy(page);
		await page.goto(await detailPath(page, 'fonteCalabria'));
		const link = page.getByRole('link', { name: 'Calabria Straordinaria' });
		await expect(link).toHaveAttribute('rel', /noopener/);
		expect(await link.getAttribute('href')).toMatch(/^https:\/\/calabriastraordinaria\.it\/e\/1[^"<>\s]*$/);
		await expect(page.getByRole('link', { name: 'CC BY 4.0' })).toBeVisible();
		await assertClean(page);
		expect(dialogs).toEqual([]);
	});

	test('host ingannevole (calabriastraordinaria.it.evil.example): niente nome della fonte né licenza', async ({ page }) => {
		await spy(page);
		await page.goto(await detailPath(page, 'fonteFinta'));
		await expect(page.getByRole('link', { name: 'calabriastraordinaria.it.evil.example' })).toBeVisible();
		await expect(page.getByRole('link', { name: 'Calabria Straordinaria' })).toHaveCount(0);
		await expect(page.getByRole('link', { name: /^CC BY/ })).toHaveCount(0);
	});

	test('fonte javascript:// con host giusto: nessun link, nessuna licenza', async ({ page }) => {
		await spy(page);
		await page.goto(await detailPath(page, 'fonteJs'));
		await expect(page.locator('h1')).toBeVisible();
		await expect(page.getByRole('link', { name: 'Calabria Straordinaria' })).toHaveCount(0);
		await expect(page.getByRole('link', { name: /^CC BY/ })).toHaveCount(0);
		await assertClean(page);
	});
});

// Accesso reale (link via email dell'emulatore) con next ostile: si atterra in home sul sito, mai su evil.com.
// Il caso `/.//evil.com` è nei test unitari di safeNext (auth.test.ts): signInByEmail non lo supporta e non si aggiungono helper.
test('accesso reale con next=//evil.com: si resta sul sito, in home', async ({ page }) => {
	const { problems } = await spy(page);
	await signInByEmail(page, 'next-ostile@example.org', '//evil.com');
	const u = new URL(page.url());
	expect(u.origin).toBe('http://localhost:4300');
	expect(u.pathname).toBe('/');
	expect(problems).toEqual([]);
});

test('accedi: next ostile non porta fuori dal sito né rompe la pagina', async ({ page }) => {
	const { problems } = await spy(page);
	for (const next of ['/.//evil.com', '/..//evil.com', '//evil.com', 'https://evil.com', 'javascript:alert(1)']) {
		await page.goto(`/accedi?next=${encodeURIComponent(next)}`);
		await expect(page.locator('h1')).toBeVisible();
		expect(new URL(page.url()).origin).toBe('http://localhost:4300');
	}
	expect(problems).toEqual([]);
});
