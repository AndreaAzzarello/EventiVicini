// Pagine taglio (#21): stessi casi di tools/importer/tests/test_sitemap.py (docs/schema/parity.json, `tagliCases`).
// Si passa dalla vera eventsInCityList: ordine e tetto di 100 stanno lì, non in indexable.
import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { indexableTagli } from '../tagli';
import { FIELDS } from './bundles';

vi.mock('$env/dynamic/private', () => ({ env: {} }));
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_FIREBASE_PROJECT_ID: 'p', PUBLIC_FIREBASE_API_KEY: 'k' } }));

type Group = { count: number; start: string; end?: string; priceType?: string; category?: string; tags?: string[] };
const PARITY = JSON.parse(readFileSync(new URL('../../../../docs/schema/parity.json', import.meta.url), 'utf8')) as {
	tagliCases: { name: string; now: string; events: Group[]; expect: string[] }[];
};

const rows = (groups: Group[]) => {
	let n = 0;
	return groups.flatMap(({ count, start, end, ...over }) =>
		Array.from({ length: count }, () => {
			const id = `e${String(++n).padStart(4, '0')}`;
			const startTime = Date.parse(start);
			const e: Record<string, unknown> = {
				id, title: `Evento ${id}`, city: 'Modena', citySlug: 'modena', priceType: 'premium', category: 'music', tags: [],
				startTime, endTime: end ? Date.parse(end) : startTime + 3_600_000, ...over
			};
			return FIELDS.map((f) => e[f] ?? '');
		})
	);
};

afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe('tagli indicizzabili: parità con l’importer', () => {
	it.each(PARITY.tagliCases)('$name', async ({ now, events, expect: expected }) => {
		vi.resetModules();
		vi.useFakeTimers({ toFake: ['Date'] });
		vi.setSystemTime(Date.parse(now));
		const str = (stringValue: string) => ({ stringValue });
		vi.stubGlobal('fetch', vi.fn(async (url: string) => {
			if (url.includes('/bundles/coverage')) return new Response(JSON.stringify({ name: 'x', fields: { json: str('[]') } }));
			const name = 'projects/p/databases/(default)/documents/bundles/c_modena';
			return new Response(JSON.stringify([{ found: { name, fields: { json: str(JSON.stringify(rows(events))) } } }]));
		}));
		const { eventsInCityList } = await import('./firestore');
		const list = await eventsInCityList('modena');
		expect(indexableTagli(list.events, Date.now())).toEqual(expected);
	});
});
