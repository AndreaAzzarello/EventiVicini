import { describe, expect, it, vi } from 'vitest';
import { fromData, type Event } from '$lib/event';

let list: { events: Event[]; complete: boolean } | Error;
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_SITE_URL: 'https://x.it' } }));
vi.mock('$lib/server/firestore', () => ({
	eventsInCityList: async () => {
		if (list instanceof Error) throw list;
		return { ...list, version: '1' };
	},
	coverage: async () => [{ slug: 't', name: 'T', comuni: [{ name: 'Bolzano', slug: 'bolzano', alt: 'Bozen' }] }]
}));
vi.mock('$lib/server/comuneSlug', () => ({
	comuneBySlug: async (slug: string) => (slug === 'alghero' ? { label: 'Alghero', lat: 40.5, lng: 8.3, slug } : null)
}));

const soon = Date.now() + 86_400_000;
const ev = (id: string, over: Record<string, unknown> = {}) =>
	fromData(id, { title: 'Festa', city: 'Alghero', startTime: soon, endTime: soon + 1000, lat: 40.5, lng: 8.3, source: 'manual', ...over });

async function get(slug: string) {
	const { GET } = await import('./+server');
	const headers: Record<string, string> = {};
	try {
		const res = (await GET({ params: { slug } } as never)) as Response;
		res.headers.forEach((v, k) => (headers[k] = v));
		return { status: res.status, headers, body: await res.text(), location: '' };
	} catch (e) {
		const x = e as { status: number; location?: string };
		return { status: x.status, headers, body: '', location: x.location ?? '' };
	}
}

describe('/citta/[slug]/calendario.ics', () => {
	it('lista completa: 200 text/calendar, in cache un’ora, non indicizzata', async () => {
		list = { events: [ev('a')], complete: true };
		const r = await get('alghero');
		expect(r.status).toBe(200);
		expect(r.headers['content-type']).toBe('text/calendar; charset=utf-8');
		expect(r.headers['content-disposition']).toBe('attachment; filename="eventi-alghero.ics"');
		expect(r.headers['cache-control']).toBe('public, max-age=3600, s-maxage=3600');
		expect(r.headers['x-robots-tag']).toBe('noindex');
		expect(r.body).toContain('UID:a@eventi-vicini');
		expect(r.body).toContain('URL:https://x.it/eventi/festa-a');
	});

	it('comune vero senza eventi ammessi: 200 vuoto', async () => {
		list = { events: [], complete: true };
		const r = await get('alghero');
		expect(r.status).toBe(200);
		expect(r.body).toContain('Eventi a Alghero');
		expect(r.body).toContain('BEGIN:VTIMEZONE');
	});

	it('lista parziale non vuota: 200 senza cache', async () => {
		list = { events: [ev('a')], complete: false };
		expect((await get('alghero')).headers['cache-control']).toBe('no-store');
	});

	it('vuota e incompleta, o Firestore in errore: 503, mai un calendario vuoto', async () => {
		for (const bad of [{ events: [], complete: false }, new Error('Firestore 500')]) {
			list = bad;
			const r = await get('alghero');
			expect(r.status).toBe(503);
			expect(r.headers['cache-control']).toBe('no-store');
			expect(r.body).not.toContain('VCALENDAR');
		}
	});

	it('slug sconosciuto o non valido: 404; alias bilingue: 301 al feed italiano', async () => {
		list = { events: [], complete: true };
		expect((await get('cittainventata')).status).toBe(404);
		expect((await get('Alghero')).status).toBe(404);
		const r = await get('bozen');
		expect([r.status, r.location]).toEqual([301, '/citta/bolzano/calendario.ics']);
	});
});
