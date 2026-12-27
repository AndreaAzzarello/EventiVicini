import { describe, expect, it } from 'vitest';
import { fromData } from './event';
import { romeTime } from './dates';
import { buildCityIcs, buildIcs, foldLine, inFeed } from './ics';
import { xssDue, xssUno } from './hostileEvents';

const bytes = (s: string) => new TextEncoder().encode(s).length;
const unfold = (s: string) => s.split('\r\n').map((l, i) => (i ? l.slice(1) : l)).join('');

describe('foldLine (RFC 5545)', () => {
	it('righe corte intatte', () => expect(foldLine('SUMMARY:Ciao')).toBe('SUMMARY:Ciao'));
	it('spezza a 75 ottetti con spazio di continuazione', () => {
		const text = 'DESCRIPTION:' + 'a'.repeat(200);
		const lines = foldLine(text).split('\r\n');
		expect(lines.every((l) => bytes(l) <= 75)).toBe(true);
		expect(bytes(lines[0])).toBe(75);
		expect(lines.slice(1).every((l) => l.startsWith(' '))).toBe(true);
		expect(unfold(foldLine(text))).toBe(text);
	});
	it('non spezza i caratteri multibyte', () => {
		const text = 'DESCRIPTION:' + 'è€😀'.repeat(40);
		expect(foldLine(text).split('\r\n').every((l) => bytes(l) <= 75)).toBe(true);
		expect(unfold(foldLine(text))).toBe(text);
	});
});

describe('buildIcs', () => {
	const e = fromData('abc', {
		title: 'Concerto; jazz, blues',
		shortDescription: 'Riga 1\nRiga 2',
		startTime: Date.UTC(2026, 10, 14, 20),
		endTime: Date.UTC(2026, 10, 14, 22),
		venueName: 'Teatro',
		address: 'Via Roma 1, Modena',
		lat: 44.6,
		lng: 10.9
	});
	const ics = buildIcs(e, 'https://x.it/eventi/concerto-abc', Date.UTC(2026, 9, 1));
	it('struttura e CRLF', () => {
		expect(ics.startsWith('BEGIN:VCALENDAR\r\n')).toBe(true);
		expect(ics.endsWith('END:VCALENDAR\r\n')).toBe(true);
		expect(ics.replace(/\r\n/g, '')).not.toMatch(/\n/);
	});
	it('date UTC ed escape', () => {
		expect(ics).toContain('DTSTART:20261114T200000Z');
		expect(ics).toContain('DTEND:20261114T220000Z');
		expect(ics).toContain('SUMMARY:Concerto\\; jazz\\, blues');
		expect(ics).toContain('DESCRIPTION:Riga 1\\nRiga 2');
		expect(ics).toContain('UID:abc@eventi-vicini');
	});
});

describe('buildIcs, orari e giorni interi', () => {
	const mk = (startTime: number, endTime: number) =>
		buildIcs(fromData('x', { title: 'T', startTime, endTime, lat: 44, lng: 10 }), 'https://x.it/e', 0);
	it('un giorno intero: fine esclusiva', () => {
		const ics = mk(romeTime(2026, 11, 14), romeTime(2026, 11, 14, 23, 59));
		expect(ics).toContain('DTSTART;VALUE=DATE:20261114');
		expect(ics).toContain('DTEND;VALUE=DATE:20261115');
	});
	it('più giorni interi, a cavallo di fine mese', () => {
		const ics = mk(romeTime(2026, 11, 28), romeTime(2026, 11, 30, 23, 59));
		expect(ics).toContain('DTSTART;VALUE=DATE:20261128');
		expect(ics).toContain('DTEND;VALUE=DATE:20261201');
	});
	it('con orario: UTC con Z', () => {
		const ics = mk(romeTime(2026, 7, 1, 21), romeTime(2026, 7, 1, 23));
		expect(ics).toContain('DTSTART:20260701T190000Z');
		expect(ics).toContain('DTEND:20260701T210000Z');
	});
	it('cambio ora legale (25 ott 2026): giorno intero senza slittamenti', () => {
		const ics = mk(romeTime(2026, 10, 25), romeTime(2026, 10, 25, 23, 59));
		expect(ics).toContain('DTSTART;VALUE=DATE:20261025');
		expect(ics).toContain('DTEND;VALUE=DATE:20261026');
	});
	it('a cavallo del cambio ora con orario', () => {
		const ics = mk(romeTime(2026, 10, 24, 22), romeTime(2026, 10, 25, 4));
		expect(ics).toContain('DTSTART:20261024T200000Z');
		expect(ics).toContain('DTEND:20261025T030000Z');
	});
});

describe('buildIcs: contenuto ostile (payload di xssUno/xssDue)', () => {
	const logical = (s: string) => s.replace(/\r\n /g, '').split('\r\n').filter(Boolean);
	it('xssDue: a capo, punto e virgola, virgole e backslash non aprono righe né proprietà nuove', () => {
		const out = buildIcs(xssDue(), 'https://example.test/eventi/x');
		const lines = logical(out);
		expect(lines.filter((l) => l === 'BEGIN:VEVENT')).toHaveLength(1);
		expect(lines.filter((l) => l === 'END:VEVENT')).toHaveLength(1);
		expect(lines.some((l) => l.startsWith('ATTENDEE'))).toBe(false);
		expect(lines.find((l) => l.startsWith('SUMMARY:'))).toBe('SUMMARY:Titolo\\nBEGIN:VEVENT\\nSUMMARY:iniettato\\nEND:VEVENT');
		expect(lines.find((l) => l.startsWith('LOCATION:'))).toContain('Luogo\\; con\\, virgole\\\\e\\nnuova riga');
		expect(out.split('\r\n').every((l) => bytes(l) <= 75)).toBe(true);
		expect(lines.find((l) => l.startsWith('UID:'))).toBe('UID:xssDue@eventi-vicini');
	});
	it('xssUno: U+2028, U+2029 e <!-- restano testo in una sola proprietà', () => {
		const out = buildIcs(xssUno(), 'https://example.test/eventi/x');
		const lines = logical(out);
		expect(lines.filter((l) => l.startsWith('DESCRIPTION:'))).toHaveLength(1);
		expect(lines.find((l) => l.startsWith('DESCRIPTION:'))).toContain('<!-- fine');
		expect(lines.filter((l) => l === 'BEGIN:VEVENT')).toHaveLength(1);
		expect(out.endsWith('\r\n')).toBe(true);
		expect(out.split('\r\n').every((l) => bytes(l) <= 75)).toBe(true);
	});
	it('un CR da solo (senza LF) non resta nel file: alcuni lettori lo trattano come fine riga', () => {
		const e = fromData('cr', { title: 'A\rBEGIN:VEVENT\rSUMMARY:x', shortDescription: 'p\rq', venueName: 'v\ru', startTime: 1, endTime: 2, lat: 44, lng: 10 });
		const out = buildIcs(e, 'https://x.it/e');
		expect(out.replace(/\r\n/g, '')).not.toMatch(/[\r\n]/);
	});
});

const DAY = 86_400_000;
const NOW = Date.UTC(2026, 10, 1, 9);
const COMUNE = 'https://www.comune.alghero.ss.it/eventi/festa'; // host in fonti-licenze.ts: CC BY 4.0
const feedEvent = (id: string, over: Record<string, unknown> = {}) =>
	fromData(id, { title: `Evento ${id}`, startTime: NOW + DAY, endTime: NOW + DAY + 3_600_000, venueName: 'Piazza', address: 'Via Roma 1', city: 'Alghero', lat: 40.5, lng: 8.3, source: 'scraper', sourceUrl: COMUNE, ...over });
const logicalLines = (s: string) => s.replace(/\r\n /g, '').split('\r\n').filter(Boolean);
const feed = (events: ReturnType<typeof feedEvent>[]) => buildCityIcs(events, 'Alghero', (e) => `https://x.it/eventi/e-${e.id}`, NOW);
const uids = (ics: string) => logicalLines(ics).filter((l) => l.startsWith('UID:')).map((l) => l.slice(4).split('@')[0]);

/** Controlli RFC 5545 senza dipendenze: CRLF, 75 ottetti, blocchi annidati e chiusi, un componente almeno. */
function expectValid(ics: string) {
	expect(ics.endsWith('\r\n')).toBe(true);
	expect(ics.replace(/\r\n/g, '')).not.toMatch(/[\r\n]/);
	expect(ics.split('\r\n').every((l) => bytes(l) <= 75)).toBe(true);
	const stack: string[] = [];
	let components = 0;
	for (const l of logicalLines(ics)) {
		expect(l).toMatch(/^[A-Z][A-Z0-9-]*[;:]/);
		if (l.startsWith('BEGIN:')) {
			if (stack.length === 1) components++;
			stack.push(l.slice(6));
		} else if (l.startsWith('END:')) expect(stack.pop()).toBe(l.slice(4));
	}
	expect(stack).toEqual([]);
	expect(components).toBeGreaterThan(0);
}

describe('buildCityIcs', () => {
	it('formato, nome del calendario, rinfresco, UID stabili', () => {
		const ics = feed([feedEvent('a'), feedEvent('b')]);
		expectValid(ics);
		const lines = logicalLines(ics);
		expect(lines).toContain('X-WR-CALNAME:Eventi a Alghero · Eventi Vicini');
		expect(lines).toContain('NAME:Eventi a Alghero · Eventi Vicini');
		expect(lines).toContain('REFRESH-INTERVAL;VALUE=DURATION:PT12H');
		expect(lines).toContain('X-PUBLISHED-TTL:PT12H');
		expect(lines.filter((l) => l === 'TRANSP:TRANSPARENT')).toHaveLength(2);
		expect(uids(ics)).toEqual(['a', 'b']);
	});

	it('ogni evento porta fonte, URL, licenza e scheda; mai il link ai biglietti', () => {
		const ics = feed([feedEvent('a', { ticketUrl: 'https://www.ticketmaster.it/x' }), feedEvent('b')]);
		const desc = logicalLines(ics).filter((l) => l.startsWith('DESCRIPTION:'));
		expect(desc).toHaveLength(2);
		for (const d of desc) {
			expect(d).toContain('Fonte: Comune di Alghero');
			expect(d).toContain(COMUNE);
			expect(d).toContain('Licenza CC BY 4.0: https://creativecommons.org/licenses/by/4.0/deed.it');
		}
		expect(desc[0]).toContain('https://x.it/eventi/e-a');
		expect(ics).not.toContain('ticketmaster');
	});

	it('esclude Ticketmaster, proposte degli utenti, fonte ignota, scraper senza licenza, mostre, eventi finiti e oltre 60 giorni', () => {
		const out = [
			feedEvent('tm', { sourceUrl: 'https://app.ticketmaster.com/discovery/v2/events/1' }),
			feedEvent('tmAdmin', { source: 'manual', sourceUrl: 'https://app.ticketmaster.com/discovery/v2/events/2' }),
			Object.assign(feedEvent('vecchio'), { sourceUnknown: true as const }),
			feedEvent('senzaLicenza', { sourceUrl: 'https://www.comune.modena.it/eventi/x' }),
			feedEvent('senzaUrl', { sourceUrl: '' }),
			feedEvent('mostra', { endTime: NOW + 40 * DAY }),
			feedEvent('finito', { startTime: NOW - 2 * DAY, endTime: NOW - DAY }),
			feedEvent('lontano', { startTime: NOW + 61 * DAY, endTime: NOW + 61 * DAY })
		];
		const ok = [
			feedEvent('licenza'),
			feedEvent('redazione', { source: 'manual', sourceUrl: '' })
		];
		// /termini autorizza le proposte «nell'agenda», non in calendari di terzi: fuori anche con un link a una fonte con licenza
		out.push(feedEvent('utente', { source: 'user', sourceUrl: 'https://example.org/post' }), feedEvent('utenteComune', { source: 'user' }));
		expect(out.filter((e) => inFeed(e, NOW))).toEqual([]);
		expect(uids(feed([...out, ...ok]))).toEqual(['licenza', 'redazione']);
	});

	// L'admin che modifica un evento importato lo rende «manual», ma sourceUrl resta: decide la licenza della fonte.
	it('con un sourceUrl entra solo se la fonte ha una licenza nota, anche se manual', () => {
		const senza = feedEvent('senza', { source: 'manual', sourceUrl: 'https://www.comune.modena.it/eventi/x' });
		const con = feedEvent('con', { source: 'manual' });
		expect(uids(feed([senza, con]))).toEqual(['con']);
	});

	it('posizione approssimata: niente GEO, solo la città', () => {
		const lines = logicalLines(feed([feedEvent('a', { approxLocation: true })]));
		expect(lines.some((l) => l.startsWith('GEO:'))).toBe(false);
		expect(lines).toContain('LOCATION:Alghero');
	});

	it('DTEND sempre dopo DTSTART, altrimenti assente', () => {
		const same = logicalLines(feed([feedEvent('a', { endTime: NOW + DAY })]));
		expect(same.some((l) => l.startsWith('DTEND'))).toBe(false);
		const day = romeTime(2026, 11, 14);
		const allDayBack = logicalLines(feed([feedEvent('b', { startTime: day, endTime: day - DAY })]));
		expect(allDayBack).toContain('DTEND;VALUE=DATE:20261115');
	});

	it('nessun evento: calendario valido con il solo fuso', () => {
		const ics = feed([]);
		expectValid(ics);
		expect(ics).toContain('BEGIN:VTIMEZONE');
		expect(ics).not.toContain('BEGIN:VEVENT');
	});

	it('contenuto ostile: niente righe nuove, caratteri di controllo o URL non http', () => {
		const hostile = [xssUno(), xssDue(), feedEvent('ctl', { title: 'a\u0000b\u000bc\u007fd\te' })].map((e) =>
			Object.assign(e, { source: 'manual' as const, sourceUrl: '', startTime: NOW + DAY, endTime: NOW + DAY + 1000 })
		);
		const ics = feed(hostile);
		expectValid(ics);
		const lines = logicalLines(ics);
		expect(lines.filter((l) => l === 'BEGIN:VEVENT')).toHaveLength(3);
		expect(lines.some((l) => l.startsWith('ATTENDEE'))).toBe(false);
		expect(lines).toContain('SUMMARY:abcd\te');
		expect(lines.filter((l) => l.startsWith('URL:')).every((l) => l.startsWith('URL:https://x.it/'))).toBe(true);
		expect(ics).not.toContain('javascript:');
	});
});

describe('buildIcs: annullato', () => {
	const ics = (title: string) => buildIcs(fromData('a', { title, startTime: romeTime(2026, 11, 1, 20), endTime: romeTime(2026, 11, 1, 22) }), 'https://example.test/x');
	it('STATUS:CANCELLED solo per gli annullati', () => {
		expect(ics('Concerto annullato')).toContain('\r\nSTATUS:CANCELLED\r\n');
		expect(ics('Concerto')).not.toContain('STATUS:');
	});
});
