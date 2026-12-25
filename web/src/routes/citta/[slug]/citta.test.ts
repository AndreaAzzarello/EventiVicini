import { describe, expect, it, vi } from 'vitest';
import { fromData } from '$lib/event';

const calls: string[] = [];
let override: ReturnType<typeof fromData>[] | null = null;
let complete = true;
const ev = (id: string, locality: string) =>
	fromData(id, { city: 'Terre del Reno', citySlug: 'terre-del-reno', province: 'FE', locality, startTime: 1 });
vi.mock('$lib/server/comuneSlug', () => ({
	comuneBySlug: async (slug: string) => (slug === 'modena' ? { label: 'Modena', lat: 44.65, lng: 10.93, slug } : null)
}));
vi.mock('$lib/server/firestore', () => ({
	eventsInCityList: async (slug: string) => (
		calls.push(slug),
		{ events: override ?? [ev('a', "Sant'Agostino"), ev('b', 'Mirabello')], complete, version: '1700000000000' }
	),
	regionCoverage: async (slug: string) => (slug === 'emilia-romagna' ? { slug, name: 'Emilia-Romagna', comuni: [] } : null),
	coverage: async () => [
		{ slug: 'trentino-alto-adige', name: 'Trentino-Alto Adige', comuni: [{ name: 'Bolzano', slug: 'bolzano', alt: 'Bozen' }] }
	]
}));

describe('/citta/[slug]', () => {
	it('interroga per citySlug e titola col comune, non con la frazione', async () => {
		const { load } = await import('./+page.server');
		const r = (await load({ params: { slug: 'terre-del-reno' }, setHeaders() {} } as never)) as { city: string };
		expect(calls).toEqual(['terre-del-reno']);
		expect(r.city).toBe('Terre del Reno');
	});

	it('cache HTML solo per liste complete; la version dei dati va nella pagina', async () => {
		const { load } = await import('./+page.server');
		const run = async (ok: boolean) => {
			complete = ok;
			const headers: Record<string, string> = {};
			const r = (await load({ params: { slug: 'terre-del-reno' }, setHeaders: (h: Record<string, string>) => Object.assign(headers, h) } as never)) as { version: string };
			return { headers, version: r.version };
		};
		const ok = await run(true);
		expect(ok.headers['cache-control']).toMatch(/s-maxage=300/);
		expect(ok.version).toBe('1700000000000');
		expect((await run(false)).headers['cache-control']).toBe('no-store');
		complete = true;
	});

	it('il link al feed si decide sulla lista intera, non sulle 24 card della pagina', async () => {
		const { load } = await import('./+page.server');
		const at = Date.now() + 86_400_000;
		const mk = (id: string, days: number, source: string) =>
			fromData(id, { city: 'Lecco', citySlug: 'lecco', source, startTime: at + days * 86_400_000, endTime: at + days * 86_400_000 + 1000 });
		const run = async () =>
			(await load({ params: { slug: 'lecco' }, url: new URL('https://x.it/citta/lecco'), setHeaders() {} } as never)) as { feed: boolean; events: { id: string }[] };
		const unlicensed = Array.from({ length: 24 }, (_, i) => mk(`s${i}`, 0, 'scraper'));
		override = unlicensed;
		expect((await run()).feed).toBe(false);
		override = [mk('u', 0, 'user')];
		expect((await run()).feed).toBe(false);
		override = [...unlicensed, mk('ok', 5, 'manual')];
		const r = await run();
		expect(r.events.some((e) => e.id === 'ok')).toBe(false);
		expect(r.feed).toBe(true);
		override = null;
	});

	it('il breadcrumb porta alla pagina regione solo se la regione è coperta', async () => {
		const { load } = await import('./+page.server');
		const run = async (region: string) => {
			override = [fromData('x', { city: 'Lecco', citySlug: 'lecco', region, startTime: 1 })];
			return (await load({ params: { slug: 'lecco' }, setHeaders() {} } as never)) as { regionSlug: string };
		};
		expect((await run('Emilia-Romagna')).regionSlug).toBe('emilia-romagna');
		expect((await run('Lombardia')).regionSlug).toBe('');
	});

	it('il centro mappa ignora gli eventi senza coordinate; se non ne resta nessuno, il centro del comune', async () => {
		const { load } = await import('./+page.server');
		const run = async (...points: [number, number][]) => {
			override = points.map(([lat, lng], i) => fromData(`p${i}`, { city: 'Modena', citySlug: 'modena', lat, lng, startTime: 1 }));
			return ((await load({ params: { slug: 'modena' }, setHeaders() {} } as never)) as { center: { lat: number; lng: number } }).center;
		};
		expect(await run([45, 10], [0, 0], [46, 12])).toEqual({ lat: 45.5, lng: 11 });
		expect(await run([0, 0])).toMatchObject({ lat: 44.65, lng: 10.93 });
		override = null;
	});

	it("l'alias dei comuni bilingui porta al nome italiano (301) e il titolo li mostra entrambi", async () => {
		const { load } = await import('./+page.server');
		override = [];
		for (const slug of ['bozen', 'bolzano-bozen']) {
			await expect(load({ params: { slug }, setHeaders() {} } as never)).rejects.toMatchObject({ status: 301, location: '/citta/bolzano' });
		}
		await expect(load({ params: { slug: 'bozenx' }, setHeaders() {} } as never)).rejects.toMatchObject({ status: 404 });
		override = [fromData('b', { city: 'Bolzano', citySlug: 'bolzano', cityAlt: 'Bozen', startTime: 1 })];
		const r = (await load({ params: { slug: 'bolzano' }, setHeaders() {} } as never)) as { city: string; cityAlt: string };
		expect([r.city, r.cityAlt]).toEqual(['Bolzano', 'Bozen']);
	});

	it('un comune vero senza eventi rimanda alla home con 302, uno slug inesistente resta 404', async () => {
		const { load } = await import('./+page.server');
		override = [];
		await expect(load({ params: { slug: 'modena' }, setHeaders() {} } as never)).rejects.toMatchObject({ status: 302, location: '/?luogo=modena' });
		await expect(load({ params: { slug: 'cittainventata' }, setHeaders() {} } as never)).rejects.toMatchObject({ status: 404 });
	});

	it('gli slug di regioni e comuni con accenti e apostrofi sono stabili', async () => {
		const { slugify } = await import('$lib/event');
		expect(slugify("Valle d'Aosta")).toBe('valle-d-aosta');
		expect(slugify('Trentino-Alto Adige')).toBe('trentino-alto-adige');
		expect(slugify('Friuli Venezia Giulia')).toBe('friuli-venezia-giulia');
		expect(slugify("Sant'Orso")).toBe('sant-orso');
		expect(slugify('Forlì')).toBe('forli');
		expect(slugify('Bozen')).toBe('bozen');
		expect(slugify('Aoste')).toBe('aoste');
	});
});

describe('/citta/[slug]/[taglio] (#21)', () => {
	type Landing = { tagli: string[]; total: number; events: { id: string }[]; landing: { h1: string; noindex: boolean; count: number } };
	const at = Date.now() + 2 * 86_400_000;
	const mk = (id: string, priceType: string) => fromData(id, { city: 'Lecco', citySlug: 'lecco', province: 'LC', priceType, startTime: at, endTime: at + 1000 });
	const list = (free: number, paid: number) => [
		...Array.from({ length: free }, (_, i) => mk(`f${i}`, 'free')),
		...Array.from({ length: paid }, (_, i) => mk(`p${i}`, 'premium'))
	];
	const run = async (query = '', slug = 'lecco', taglio = 'gratis') => {
		const { load } = await import('./+page.server');
		const url = new URL(`https://x.it/citta/${slug}/${taglio}${query}`);
		return (await load({ params: { slug, taglio }, url, setHeaders() {} } as never)) as unknown as Landing;
	};

	it('città piccola: conteggio, h1 e noindex sono decisi sul server', async () => {
		override = list(3, 3);
		const r = await run();
		expect([r.landing.h1, r.landing.count, r.landing.noindex, r.tagli]).toEqual(['Eventi gratis a Lecco', 3, false, ['gratis']]);
		override = list(2, 3);
		expect((await run()).landing.noindex).toBe(true);
		override = null;
	});

	it('lista incompleta: nessun noindex dedotto', async () => {
		override = list(1, 0);
		complete = false;
		expect((await run()).landing.noindex).toBe(false);
		complete = true;
		override = null;
	});

	it('città grande: la pagina è filtrata dal taglio, che vince sull’URL', async () => {
		override = list(30, 10);
		const r = await run('?pagina=2');
		expect([r.total, r.events.length]).toEqual([30, 6]);
		expect(r.events.every((e) => e.id.startsWith('f'))).toBe(true);
		// orario fisso: mercoledì, eventi di sabato
		vi.useFakeTimers({ toFake: ['Date'] });
		vi.setSystemTime(new Date('2026-12-23T12:00:00+01:00'));
		const sat = Date.parse('2026-12-26T10:00:00+01:00');
		override = Array.from({ length: 30 }, (_, i) => fromData(`s${i}`, { city: 'Lecco', citySlug: 'lecco', startTime: sat, endTime: sat + 1000 }));
		expect((await run('?quando=oggi', 'lecco', 'weekend')).total).toBe(30);
		vi.useRealTimers();		override = null;
	});

	it('si pagina per card: una serie a cavallo della 24ª non si spezza', async () => {
		const mkAt = (id: string, h: number, over = {}) =>
			fromData(id, { city: 'Lecco', citySlug: 'lecco', priceType: 'free', startTime: Date.now() + h * 3_600_000, endTime: Date.now() + (h + 1) * 3_600_000, ...over });
		// 23 singoli, la prima data di una serie di 5 (le altre in coda), 5 singoli: 33 eventi, 29 card
		override = [
			...Array.from({ length: 23 }, (_, i) => mkAt(`a${i}`, i + 1)),
			mkAt('serie0', 24, { title: 'Serie', venueName: 'Teatro' }),
			...Array.from({ length: 5 }, (_, i) => mkAt(`b${i}`, 25 + i)),
			...Array.from({ length: 4 }, (_, i) => mkAt(`serie${i + 1}`, 100 + i, { title: 'Serie', venueName: 'Teatro' }))
		];
		const { load } = await import('./+page.server');
		const run = async (query: string) =>
			(await load({ params: { slug: 'lecco' }, url: new URL(`https://x.it/citta/lecco${query}`), setHeaders() {} } as never)) as unknown as
				{ events: { id: string }[]; total: number; cards: number; pages: number };
		const one = await run('');
		expect([one.total, one.cards, one.pages, one.events.length]).toEqual([33, 29, 2, 28]);
		expect(one.events.slice(23).map((e) => e.id)).toEqual(['serie0', 'serie1', 'serie2', 'serie3', 'serie4']);
		expect((await run('?pagina=2')).events.map((e) => e.id)).toEqual(['b0', 'b1', 'b2', 'b3', 'b4']);
		override = null;
	});

	it('alias e comune senza eventi conservano il taglio', async () => {
		override = [];
		await expect(run('', 'bozen')).rejects.toMatchObject({ status: 301, location: '/citta/bolzano/gratis' });
		await expect(run('', 'modena')).rejects.toMatchObject({ status: 302, location: '/?luogo=modena&gratis=1' });
		await expect(run('', 'modena', 'weekend')).rejects.toMatchObject({ status: 302, location: '/?luogo=modena&quando=weekend' });
		await expect(run('', 'cittainventata')).rejects.toMatchObject({ status: 404 });
		override = null;
	});
});
