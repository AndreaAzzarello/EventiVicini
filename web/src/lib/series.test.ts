import { describe, expect, it } from 'vitest';
import { fromData, type Event } from './event';
import { applyFilter, EMPTY_FILTER } from './filters';
import { expandSeries, groupSeries } from './series';

const HOUR = 3_600_000;
const now = Date.now();
const ev = (id: string, over: Partial<Event> = {}) =>
	fromData(id, { title: 'Concerto', venueName: 'Teatro', citySlug: 'modena', startTime: now + HOUR, endTime: now + 2 * HOUR, ...over });
const three = (over: Partial<Event> = {}, prefix = '') => [ev(`${prefix}a`, over), ev(`${prefix}b`, over), ev(`${prefix}c`, over)];
const shape = (events: Event[]) => {
	const { heads, dates } = groupSeries(events);
	return heads.map((h) => (dates.get(h.id) ?? [h]).map((e) => e.id).join('+'));
};

describe('groupSeries', () => {
	it('da 3 date una card sola, con 2 restano separate', () => {
		expect(shape(three())).toEqual(['a+b+c']);
		expect(shape(three().slice(0, 2))).toEqual(['a', 'b']);
	});

	it('due spettacoli lo stesso giorno sono due date', () => {
		expect(shape([ev('a'), ev('b', { startTime: now + 4 * HOUR }), ev('c', { startTime: now + 30 * HOUR })])).toEqual(['a+b+c']);
	});

	it('maiuscole, accenti e punteggiatura non separano', () => {
		expect(shape([ev('a', { title: "L'età" }), ev('b', { title: 'L’ETA' }), ev('c', { title: 'l eta' })])).toEqual(['a+b+c']);
	});

	it('tournée: stesso titolo in luoghi o comuni diversi non si unisce', () => {
		expect(shape([ev('a'), ev('b', { venueName: 'Arena' }), ev('c', { citySlug: 'carpi' })])).toEqual(['a', 'b', 'c']);
	});

	it('numeri, giorni della settimana e titoli lunghi con lo stesso inizio restano distinti', () => {
		const long = 'Rassegna '.repeat(12);
		for (const [x, y] of [['Concerto n. 1', 'Concerto n. 2'], ['Aperitivo del sabato', 'Aperitivo della domenica'], [`${long}primo`, `${long}secondo`]]) {
			const out = shape([...three({ title: x }, 'x'), ...three({ title: y }, 'y')]);
			expect(out).toEqual(['xa+xb+xc', 'ya+yb+yc']);
		}
	});

	it('senza luogo, comune o titolo, e per le rassegne lunghe, mai unire', () => {
		for (const over of [{ venueName: '' }, { citySlug: '' }, { title: '' }, { longRunning: true }] as Partial<Event>[]) {
			expect(shape(three(over))).toEqual(['a', 'b', 'c']);
		}
	});

	it('conserva l’ordine, riespande le date accanto alla prima ed è stabile', () => {
		const list = [ev('a'), ev('x', { title: 'Altro' }), ev('b'), ev('c')];
		const { heads, dates } = groupSeries(list);
		expect(heads.map((e) => e.id)).toEqual(['a', 'x']);
		const flat = expandSeries(heads, dates);
		expect(flat.map((e) => e.id)).toEqual(['a', 'b', 'c', 'x']);
		expect(shape(flat)).toEqual(shape(list));
	});

	it('conta solo le date rimaste dopo il filtro', () => {
		const list = [ev('a', { priceType: 'free' }), ev('b', { priceType: 'free' }), ev('c', { priceType: 'premium' })];
		expect(shape(applyFilter(list, { ...EMPTY_FILTER, free: true }, now, null))).toEqual(['a', 'b']);
	});
});
