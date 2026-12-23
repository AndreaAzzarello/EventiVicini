import { describe, expect, it } from 'vitest';
import { fromData } from './event';
import { EMPTY_FILTER, applyFilter } from './filters';
import { match } from '../params/taglio';
import { TAGLI, extraParams, indexable, indexableTagli, keepsTaglio, nextWeekend, shareText, taglioDescription, withTaglio } from './tagli';
import { weekendLabel } from './server/tagli';

const ms = (iso: string) => Date.parse(iso);
const FRI = ms('2026-12-25T19:00:00+01:00'); // venerdì sera
const SUN_LATE = ms('2026-12-27T23:00:00+01:00');
const MON = ms('2026-12-28T00:00:00+01:00');

let n = 0;
const ev = (start: string, over: Record<string, unknown> = {}) =>
	fromData(`e${n++}`, { title: `Evento ${n}`, priceType: 'premium', startTime: ms(start), endTime: ms(start) + 3_600_000, ...over });
const many = (k: number, start: string, over: Record<string, unknown> = {}) => Array.from({ length: k }, () => ev(start, over));

describe('tagli', () => {
	it('il matcher accetta solo i tre tagli', () => {
		expect(Object.keys(TAGLI).every(match)).toBe(true);
		for (const s of ['musica', 'Gratis', 'constructor', '']) expect(match(s)).toBe(false);
	});

	it('il filtro del taglio vince sull’URL e sparisce dai parametri della pagina', () => {
		const f = withTaglio({ ...EMPTY_FILTER, when: 'range', from: '2027-01-05', free: true }, 'weekend');
		expect([f.when, f.from, f.free]).toEqual(['weekend', '', true]);
		expect(extraParams(f, 'weekend').toString()).toBe('gratis=1');
		expect(extraParams(f, 'gratis').toString()).toBe('quando=weekend');
		expect(keepsTaglio(f, 'weekend')).toBe(true);
		expect(keepsTaglio({ ...f, when: 'today' }, 'weekend')).toBe(false);
		expect(keepsTaglio({ ...f, free: false }, 'gratis')).toBe(false);
	});

	it('weekend: etichetta anche a cavallo di mese e anno; venerdì sera resta fuori', () => {
		expect(weekendLabel(FRI)).toBe('26–27 dic');
		expect(weekendLabel(SUN_LATE)).toBe('26–27 dic');
		expect(weekendLabel(MON)).toBe('2–3 gen');
		expect(weekendLabel(ms('2026-10-28T12:00:00+01:00'))).toBe('31 ott–1 nov');
		expect(applyFilter([ev('2026-12-25T21:00:00+01:00')], withTaglio(EMPTY_FILTER, 'weekend'), FRI, null)).toEqual([]);
	});

	it('weekend successivo, anche sopra il cambio d’ora', () => {
		expect(nextWeekend(SUN_LATE)).toEqual({ from: '2027-01-02', to: '2027-01-03' });
		expect(nextWeekend(MON)).toEqual({ from: '2027-01-09', to: '2027-01-10' });
		expect(nextWeekend(ms('2027-03-24T12:00:00+01:00'))).toEqual({ from: '2027-04-03', to: '2027-04-04' });
	});

	it('soglia doppia: almeno 3 nel taglio e 3 fuori, senza le mostre lunghe', () => {
		const at = '2027-01-12T10:00:00+01:00';
		const free = (k: number) => many(k, at, { priceType: 'free' });
		expect(indexable([...free(2), ...many(5, at)], 'gratis', FRI)).toBe(false);
		expect(indexable([...free(3), ...many(3, at)], 'gratis', FRI)).toBe(true);
		expect(indexable([...free(9), ...many(2, at)], 'gratis', FRI)).toBe(false); // quasi un doppione della città
		expect(indexable([...free(2), ...many(1, at, { priceType: 'free', longRunning: true }), ...many(5, at)], 'gratis', FRI)).toBe(false);
		expect(indexableTagli([...free(3), ...many(3, at)], FRI)).toEqual(['gratis']);
	});

	it('weekend: la domenica notte conta il successivo, non va in noindex', () => {
		const events = [...many(3, '2027-01-02T10:00:00+01:00'), ...many(3, '2027-01-06T10:00:00+01:00')];
		expect(indexable(events, 'weekend', SUN_LATE)).toBe(true);
		expect(indexable(events, 'weekend', MON)).toBe(true);
		expect(indexable(events, 'weekend', ms('2027-01-04T09:00:00+01:00'))).toBe(false);
	});

	it('description: conteggio, luogo e i primi due titoli', () => {
		const [a, b, c] = many(3, '2027-01-02T10:00:00+01:00');
		expect(taglioDescription('gratis', [a, b, c], 'Modena (MO)')).toBe(`3 eventi gratuiti a Modena (MO): ${a.title}, ${b.title}.`);
		expect(taglioDescription('bambini', [a], 'Modena')).toBe(`Un evento per bambini a Modena: ${a.title}.`);
		expect(taglioDescription('bambini', [], 'Modena')).toBe('Nessun evento per bambini a Modena: guarda gli altri eventi in programma.');
	});
});

describe('testo di «Condividi»', () => {
	const text = (over: Partial<typeof EMPTY_FILTER>) => shareText({ ...EMPTY_FILTER, ...over }, 'Modena');
	it('filtri attivi a parole', () => {
		expect(text({})).toBe('Eventi a Modena');
		expect(shareText(withTaglio({ ...EMPTY_FILTER, kids: true }, 'weekend'), 'Modena')).toBe('Weekend con bambini a Modena');
		expect(text({ free: true })).toBe('Eventi gratis a Modena');
		expect(text({ when: 'tonight', free: true })).toBe('Stasera gratis a Modena');
		expect(text({ when: 'range', from: '2026-11-14' })).toBe('Eventi a Modena, 14 nov');
		expect(text({ when: 'range', from: '2026-11-14', to: '2026-11-16', category: 'music', q: 'jazz' })).toBe('Eventi a Modena dal 14 nov al 16 nov · Musica');
	});
});
