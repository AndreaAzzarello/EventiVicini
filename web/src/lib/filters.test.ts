import { describe, expect, it } from 'vitest';
import { romeTime } from './dates';
import { fromData } from './event';
import { EMPTY_FILTER, applyFilter, filterFromParams, filterToParams, groupingFor, type Filter } from './filters';

const now = romeTime(2026, 10, 28, 12); // mercoledì
const ev = (id: string, over: Record<string, unknown>) =>
	fromData(id, {
		title: id,
		startTime: romeTime(2026, 10, 28, 20),
		endTime: romeTime(2026, 10, 28, 23),
		lat: 44.65,
		lng: 10.93,
		category: 'music',
		priceType: 'low',
		...over
	});

const events = [
	ev('stasera', {}),
	ev('finito', { startTime: now - 7200_000, endTime: now - 3600_000 }),
	ev('sabato', { startTime: romeTime(2026, 10, 31, 10), endTime: romeTime(2026, 10, 31, 12), priceType: 'free' }),
	ev('bimbi', { category: 'kids', startTime: romeTime(2026, 11, 5, 10), endTime: romeTime(2026, 11, 5, 12) }),
	ev('mostra', { title: 'Mostra di foto', category: 'culture', startTime: now - 21 * 86400_000, endTime: romeTime(2026, 12, 20, 18) }),
	ev('lontano', { lat: 41.9, lng: 12.5 }),
	ev('sagra', { title: 'Sagra del Gnocco Fritto', category: 'food', tags: ['family'], startTime: romeTime(2026, 10, 28, 19) })
];
const origin = { lat: 44.6471, lng: 10.9252 };
const ids = (f: Partial<Filter>) => applyFilter(events, { ...EMPTY_FILTER, ...f }, now, origin).map((e) => e.id);

describe('applyFilter', () => {
	it('esclude finiti e lontani, ordina per inizio', () => expect(ids({})).toEqual(['sagra', 'stasera', 'mostra', 'sabato', 'bimbi']));
	it('oggi', () => expect(ids({ when: 'today' })).toEqual(['sagra', 'stasera', 'mostra']));
	it('stasera', () => expect(ids({ when: 'tonight' })).toEqual(['sagra', 'stasera'])); // la mostra lunga è in «Oggi» ma non in «Stasera»
	it('stasera: sovrapposizione con le 18–24, anche senza orario di fine', () => {
		const at = (h: number, m = 0, d = 28) => romeTime(2026, 10, d, h, m);
		const list = [
			ev('fino-alle-18', { startTime: at(10), endTime: at(18) }),
			ev('continua', { startTime: at(10), endTime: at(23) }),
			ev('senza-fine-18', { startTime: at(18), endTime: at(18) }),
			ev('senza-fine-17', { startTime: at(17, 59), endTime: at(17, 59) }),
			ev('domani', { startTime: at(0, 0, 29), endTime: at(2, 0, 29) })
		];
		expect(applyFilter(list, { ...EMPTY_FILTER, when: 'tonight' }, now, null).map((e) => e.id)).toEqual(['continua', 'senza-fine-18']);
	});
	it('weekend', () => expect(ids({ when: 'weekend' })).toEqual(['sabato', 'mostra'])); // la mostra lunga conta dal sabato e va dopo gli altri
	it('gratis', () => expect(ids({ free: true })).toEqual(['sabato']));
	it('bambini (categoria o tag family)', () => expect(ids({ kids: true })).toEqual(['sagra', 'bimbi']));
	it('domani', () => expect(ids({ when: 'tomorrow' })).toEqual(['mostra']));
	it('prossimi 7 giorni', () => expect(ids({ when: 'week' })).toEqual(['sagra', 'stasera', 'mostra', 'sabato']));
	it('periodo: include gli eventi in corso che si sovrappongono', () => {
		expect(ids({ when: 'range', from: '2026-11-05', to: '' })).toEqual(['bimbi', 'mostra']);
		expect(ids({ when: 'range', from: '2026-10-31', to: '2026-11-01' })).toEqual(['sabato', 'mostra']);
	});
	it('periodo e altri filtri si combinano', () => {
		expect(ids({ when: 'range', from: '2026-10-31', to: '2026-11-06', free: true })).toEqual(['sabato']);
		expect(ids({ when: 'range', from: '2026-10-31', to: '2026-11-06', kids: true })).toEqual(['bimbi']);
	});
	it('ricerca e chip trovano una mostra lunga (caso Doisneau, Modena 25 km)', () => {
		const doisneau = ev('doisneau', {
			title: 'Robert Doisneau in mostra a Modena', category: 'culture',
			startTime: romeTime(2026, 9, 24, 10), endTime: romeTime(2027, 1, 24, 18)
		});
		expect(doisneau.longRunning).toBe(true); // ricavato dalla durata anche senza il flag
		const f = { ...EMPTY_FILTER, radiusKm: 25 };
		expect(applyFilter([doisneau], { ...f, q: 'Doisneau' }, now, origin)).toHaveLength(1);
	});
	it('categoria', () => expect(ids({ category: 'food' })).toEqual(['sagra']));
	it('ricerca senza accenti', () => expect(ids({ q: 'gnòcco' })).toEqual(['sagra']));
	it("ricerca: maiuscole e accenti non contano, ma apostrofi e spazi restano com'erano (caratterizzazione di norm)", () => {
		const uva = ev('uva', { title: "Sagra dell'Uva" });
		const citta = ev('citta', { title: 'Festa in Città' });
		const search = (q: string) => applyFilter([uva, citta], { ...EMPTY_FILTER, q }, now, origin).map((e) => e.id);
		expect(search("DELL'UVA")).toEqual(['uva']);
		expect(search('CITTÀ')).toEqual(['citta']);
		expect(search('citta')).toEqual(['citta']);
		expect(search('dell uva')).toEqual([]); // diverso da fold: l'apostrofo non diventa spazio
	});
	it('Roma resta fuori anche a 100 km', () => expect(ids({ radiusKm: 100 })).not.toContain('lontano'));
	it('un evento senza posizione non rompe il filtro di distanza e ne resta fuori', () => {
		const nowhere = { ...ev('senza', {}), lat: null as unknown as number, lng: null as unknown as number };
		expect(applyFilter([nowhere], EMPTY_FILTER, now, origin)).toEqual([]);
		expect(applyFilter([nowhere], EMPTY_FILTER, now, null)).toEqual([nowhere]);
	});
	it('senza origine niente filtro di distanza', () =>
		expect(applyFilter(events, EMPTY_FILTER, now, null).map((e) => e.id)).toContain('lontano'));
});

describe('URL', () => {
	it('andata e ritorno', () => {
		const f: Filter = { q: 'jazz', when: 'weekend', from: '', to: '', free: true, kids: true, category: 'music', radiusKm: 50 };
		expect(filterFromParams(filterToParams(f))).toEqual(f);
		expect(filterToParams(EMPTY_FILTER).toString()).toBe('');
	});
	it('preset relativi: quando=oggi|domani|weekend|7giorni', () => {
		for (const [q, when] of [['oggi', 'today'], ['stasera', 'tonight'], ['domani', 'tomorrow'], ['weekend', 'weekend'], ['7giorni', 'week']] as const) {
			const f = filterFromParams(new URLSearchParams(`quando=${q}`));
			expect(f.when).toBe(when);
			expect(filterToParams(f).toString()).toBe(`quando=${q}`);
		}
	});
	it('periodo: dal/al andata e ritorno', () => {
		const f: Filter = { ...EMPTY_FILTER, when: 'range', from: '2026-11-14', to: '2026-11-16' };
		expect(filterToParams(f).toString()).toBe('dal=2026-11-14&al=2026-11-16');
		expect(filterFromParams(filterToParams(f))).toEqual(f);
		const one: Filter = { ...EMPTY_FILTER, when: 'range', from: '2026-11-14', to: '' };
		expect(filterToParams(one).toString()).toBe('dal=2026-11-14');
		expect(filterFromParams(filterToParams(one))).toEqual(one);
	});
	it('dal/al vincono su quando; valori non validi vengono ignorati', () => {
		expect(filterFromParams(new URLSearchParams('quando=oggi&dal=2026-11-14')).when).toBe('range');
		expect(filterFromParams(new URLSearchParams('dal=2026-02-30&al=2026-03-01'))).toEqual(EMPTY_FILTER);
		expect(filterFromParams(new URLSearchParams('al=2026-11-16'))).toEqual(EMPTY_FILTER);
		expect(filterFromParams(new URLSearchParams('dal=2026-11-14&al=2026-11-10')).to).toBe('');
	});
	it('il vecchio inCorso=1 viene ignorato', () => expect(filterFromParams(new URLSearchParams('inCorso=1'))).toEqual(EMPTY_FILTER));
	it('valori sconosciuti tornano ai default', () =>
		expect(filterFromParams(new URLSearchParams('cat=party&r=7&quando=ieri'))).toEqual(EMPTY_FILTER));
	it('i vecchi link con cat=kids diventano il filtro rapido Bambini', () =>
		expect(filterFromParams(new URLSearchParams('cat=kids'))).toEqual({ ...EMPTY_FILTER, kids: true }));
});

describe('groupingFor', () => {
	it('nessun filtro di date, «Oggi» o «Stasera»: raggruppamento per tempo come prima', () => {
		expect(groupingFor({ ...EMPTY_FILTER, when: 'tonight' }, now)).toBeNull();
		expect(groupingFor(EMPTY_FILTER, now)).toBeNull();
		expect(groupingFor({ ...EMPTY_FILTER, when: 'today' }, now)).toBeNull();
	});
	it('Domani, Weekend, 7 giorni e Scegli date: l’intervallo scelto', () => {
		expect(groupingFor({ ...EMPTY_FILTER, when: 'weekend' }, now)).toEqual({ range: [romeTime(2026, 10, 31), romeTime(2026, 11, 2)], when: 'weekend' });
		expect(groupingFor({ ...EMPTY_FILTER, when: 'tomorrow' }, now)?.when).toBe('tomorrow');
		expect(groupingFor({ ...EMPTY_FILTER, when: 'range', from: '2026-11-02' }, now)?.when).toBe('range');
	});
});

describe('applyFilter con il weekend', () => {
	const list = [
		ev('lungo', { startTime: romeTime(2026, 10, 20, 10), endTime: romeTime(2026, 11, 3, 18) }), // attraversa il weekend
		ev('solo-sabato', { startTime: romeTime(2026, 10, 31, 10), endTime: romeTime(2026, 10, 31, 12) }),
		ev('finito-venerdi', { startTime: romeTime(2026, 10, 30, 18), endTime: romeTime(2026, 10, 30, 23) }),
		ev('giovedi-sabato', { startTime: romeTime(2026, 10, 29, 20), endTime: romeTime(2026, 10, 31, 9) })
	];
	const weekend = { ...EMPTY_FILTER, when: 'weekend' as const };
	const out = () => applyFilter(list, weekend, now, null).map((e) => e.id);
	it('evento lungo che attraversa il weekend e uno che finisce sabato: dentro; finito venerdì: fuori', () => {
		expect(out()).toContain('lungo');
		expect(out()).toContain('giovedi-sabato');
		expect(out()).toContain('solo-sabato');
		expect(out()).not.toContain('finito-venerdi');
	});
	it('l’ordine parte dall’inizio del weekend, non da oggi', () => {
		// gli eventi già iniziati contano dal sabato 00:00: stesso giorno, poi per inizio reale (giovedì, sabato) e per ultimo il lungo (14 giorni: longRunning)
		expect(out()).toEqual(['giovedi-sabato', 'solo-sabato', 'lungo']);
	});
});
