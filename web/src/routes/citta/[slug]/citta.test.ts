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
