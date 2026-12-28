import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const cfg = vi.hoisted(() => ({ env: {} as Record<string, string | undefined> }));
vi.mock('$env/dynamic/private', () => cfg);
vi.mock('$env/dynamic/public', () => ({ env: { PUBLIC_FIREBASE_PROJECT_ID: 'p', PUBLIC_FIREBASE_API_KEY: 'k' } }));

const H = 3_600_000;
const center = { lat: 44.65, lng: 10.95 };
const row = (id: string) => [
	{
		document: {
			name: `projects/p/databases/(default)/documents/events/${id}`,
			fields: {
				title: { stringValue: id },
				startTime: { integerValue: String(Date.now() + H) },
				endTime: { integerValue: String(Date.now() + 2 * H) },
				lat: { doubleValue: center.lat },
				lng: { doubleValue: center.lng },
				geohash: { stringValue: 'srbj0000' }
			}
		}
	}
];

/** Cache API finta, condivisa tra "isolate" (i moduli ricaricati) come quella di un data center. */
const store = new Map<string, Response>();
const fakeCaches = {
	default: {
		match: async (r: Request) => store.get(r.url)?.clone(),
		put: async (r: Request, res: Response) => void store.set(r.url, res)
	}
};

let fetchMock: ReturnType<typeof vi.fn>;
let status = 200;
beforeEach(() => {
	cfg.env = {};
	store.clear();
	status = 200;
	vi.resetModules();
	vi.useFakeTimers({ toFake: ['Date'] });
	vi.stubGlobal('caches', fakeCaches);
	fetchMock = vi.fn(async (_u: string, init?: { body?: string }) =>
		!init?.body ? new Response('{}', { status: 404 }) : // bundles/coverage assente: si usano le query
		status === 200 ? new Response(JSON.stringify(row('e1'))) : new Response('quota', { status })
	);
	vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe('cache dei dati Firestore', () => {
	it('un altro isolate (moduli nuovi) legge dalla Cache API: zero richieste a Firestore', async () => {
		await (await import('./firestore')).eventsAround(center, 25);
		const calls = fetchMock.mock.calls.length;
		expect(calls).toBeGreaterThan(0);
		vi.resetModules();
		const again = await (await import('./firestore')).eventsAround(center, 25);
		expect(again.events[0].id).toBe('e1');
		expect(fetchMock.mock.calls.length).toBe(calls);
	});

	it('home e /api/events usano la stessa chiave: due punti vicini della stessa cella costano una volta sola', async () => {
		const f = await import('./firestore');
		const a = await f.eventsAround({ lat: 44.64, lng: 10.93 }, 25);
		const calls = fetchMock.mock.calls.length;
		const b = await f.eventsAround({ lat: 44.66, lng: 10.96 }, 25);
		expect(b.fetched).toEqual(a.fetched);
		expect(fetchMock.mock.calls.length).toBe(calls);
	});

	it('quota esaurita (429) dopo la scadenza: serve l’ultima copia e per 10 minuti non richiama Firestore', async () => {
		const f = await import('./firestore');
		await f.eventsAround(center, 25);
		vi.setSystemTime(Date.now() + 7 * H); // oltre la freschezza
		status = 429;
		fetchMock.mockClear();
		const stale = await f.eventsAround(center, 25);
		expect(stale.events[0].id).toBe('e1');
		const afterFail = fetchMock.mock.calls.length;
		expect(afterFail).toBeGreaterThan(0);
		await f.eventsAround(center, 25);
		expect(fetchMock.mock.calls.length).toBe(afterFail); // interruttore aperto
	});

	it('429 senza nessuna copia: l’errore arriva a chi chiama (la home mostra «riprova tra poco»)', async () => {
		status = 429;
		const f = await import('./firestore');
		await expect(f.eventsAround(center, 25)).rejects.toThrow('429');
	});

	it('429 sulla query degli eventi lunghi non diventa una lista vuota in cache', async () => {
		const f = await import('./firestore');
		fetchMock.mockImplementation(async (_u: string, init?: { body?: string }) =>
			!init?.body ? new Response('{}', { status: 404 }) : init.body.includes('longRunning') ? new Response('quota', { status: 429 }) : new Response(JSON.stringify(row('e1')))
		);
		await expect(f.eventsAround(center, 25)).rejects.toThrow('429');
		expect([...store.keys()].some((k) => k.includes('near'))).toBe(false); // nessuna lista in cache
	});

	describe('token dell’account di servizio rifiutato', () => {
		/** Account con chiave usa e getta; lo scambio del token risponde come dice `ok`, Firestore come sopra. */
		async function withAccount() {
			const pair = await crypto.subtle.generateKey({ name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' }, true, ['sign', 'verify']);
			const der = new Uint8Array(await crypto.subtle.exportKey('pkcs8', pair.privateKey));
			cfg.env = { FIREBASE_READER_SA: JSON.stringify({ client_email: 'reader@demo', private_key: btoa(String.fromCharCode(...der)) }) };
			const token = { ok: true };
			const firestore = fetchMock.getMockImplementation() as (u: string, init?: { body?: string }) => Promise<Response>;
			fetchMock.mockImplementation(async (u: string, init?: { body?: string }) => {
				if (!u.startsWith('https://oauth2.googleapis.com/')) return firestore(u, init);
				return token.ok ? new Response(JSON.stringify({ access_token: 't', expires_in: 3600 })) : new Response('{}', { status: 400 });
			});
			return token;
		}
		const firestoreCalls = () => fetchMock.mock.calls.filter(([u]) => String(u).includes('firestore.googleapis.com'));

		it('con una copia scaduta si serve la copia, senza ripiegare sulla chiave web', async () => {
			const token = await withAccount();
			const f = await import('./firestore');
			await f.eventsAround(center, 25);
			vi.setSystemTime(Date.now() + 7 * H); // scaduti sia la lista sia il token
			token.ok = false;
			fetchMock.mockClear();
			expect((await f.eventsAround(center, 25)).events[0].id).toBe('e1');
			expect(fetchMock).toHaveBeenCalled(); // il rinnovo è stato tentato
			expect(firestoreCalls()).toEqual([]);
		});

		it('senza copia l’errore arriva a chi chiama, senza ripiegare sulla chiave web', async () => {
			(await withAccount()).ok = false;
			const f = await import('./firestore');
			await expect(f.eventsAround(center, 25)).rejects.toThrow('HTTP 400');
			expect(firestoreCalls()).toEqual([]);
		});
	});

	describe('limiti anti-abuso', () => {
		const coverageDoc = {
			name: 'projects/p/databases/(default)/documents/bundles/coverage',
			fields: { json: { stringValue: JSON.stringify([{ slug: 'lazio', name: 'Lazio', comuni: [{ name: 'Roma', slug: 'roma' }] }]) } }
		};
		/** Con il bundle coverage presente ogni altra lettura è tracciata in `reads`. */
		const withCoverage = () => {
			const reads: string[] = [];
			fetchMock.mockImplementation(async (u: string, init?: { body?: string }) => {
				if (u.includes('/bundles/coverage') && !init?.body) return new Response(JSON.stringify(coverageDoc));
				reads.push(u + (init?.body ?? ''));
				return new Response(init?.body ? '[]' : '{}', { status: init?.body ? 200 : 404 });
			});
			return reads;
		};

		it('getEvents: al massimo 25 id, e lo stesso insieme in ordine diverso costa una sola lettura', async () => {
			const f = await import('./firestore');
			const ids = Array.from({ length: 40 }, (_, i) => `e${String(i).padStart(2, '0')}`);
			await f.getEvents(ids);
			const body = JSON.parse(fetchMock.mock.calls.at(-1)![1].body);
			expect(body.documents).toHaveLength(25);
			const calls = fetchMock.mock.calls.length;
			await f.getEvents([...ids].reverse());
			await f.getEvents([...ids, ...ids]);
			expect(fetchMock.mock.calls.length).toBe(calls);
		});

		it('regione fuori dalla copertura: nessuna lettura oltre al bundle coverage', async () => {
			const reads = withCoverage();
			const f = await import('./firestore');
			expect(await f.regionCoverage('inventata')).toBeNull();
			expect(reads).toEqual([]);
			expect((await f.regionCoverage('lazio'))?.name).toBe('Lazio');
		});

		it('evento inesistente (404): la seconda richiesta non richiama Firestore', async () => {
			const f = await import('./firestore');
			expect(await f.getEvent('nonEsiste')).toBeNull();
			const calls = fetchMock.mock.calls.length;
			expect(await f.getEvent('nonEsiste')).toBeNull();
			expect(fetchMock.mock.calls.length).toBe(calls);
		});

		it('raggio enorme: troppe celle, errore senza leggere i bundle', async () => {
			const reads = withCoverage();
			const f = await import('./firestore');
			await expect(f.eventsNear(center, 5000)).rejects.toThrow('Troppe celle');
			expect(reads).toEqual([]);
		});
	});
});
