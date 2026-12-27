import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import { fromData } from '$lib/event';
import EventCard from './EventCard.svelte';

const origin = { lat: 44.6471, lng: 10.9252 };
const now = Date.UTC(2026, 10, 14, 12);
const event = fromData('a', { title: 'Senza posizione', startTime: now, endTime: now + 3_600_000 });
const card = (lat: unknown, lng: unknown) => render(EventCard, { props: { event: { ...event, lat: lat as number, lng: lng as number }, origin, now } }).body;

describe('EventCard con un luogo salvato', () => {
	it('mostra la distanza se l’evento ha una posizione', () => expect(card(44.65, 10.93)).toMatch(/class="km[^>]*>[^<]*km/));
	it('senza posizione (null o 0, 0) non va in errore e non mostra la distanza', () => {
		for (const [lat, lng] of [[null, null], [0, 0]]) expect(card(lat, lng)).not.toContain('class="km');
	});
});

describe('EventCard di una serie di date (#25)', () => {
	const dates = ['a', 'b', 'c'].map((id, i) => ({ ...event, id, title: 'Concerto', venueName: 'Teatro', city: 'Modena', startTime: now + i * 86_400_000, endTime: now + i * 86_400_000 + 3_600_000 }));
	const html = render(EventCard, { props: { event: dates[0], dates, now } }).body.replace(/<!--.*?-->/g, '');

	it('il nome del riepilogo dice quante date e di quale spettacolo, con gli spazi', () => {
		const text = /<summary[^>]*>(.*?)<\/summary>/s.exec(html)![1].replace(/<svg.*?<\/svg>/s, '').replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim();
		expect(text).toBe('3 date · le altre 2 di Concerto, Teatro, Modena');
	});
	it('elenca le date dopo la prima, ognuna col suo collegamento', () => {
		expect([...html.matchAll(/<li data-ev-id="(\w+)"/g)].map((m) => m[1])).toEqual(['b', 'c']);
		expect(html).toContain('href="/eventi/concerto-c"');
	});
	it('in riga il prezzo compare solo se diverso da quello della card', () => {
		const mixed = dates.map((d, i) => ({ ...d, priceType: i === 2 ? ('premium' as const) : ('free' as const) }));
		const rows = render(EventCard, { props: { event: mixed[0], dates: mixed, now } }).body.match(/<li data-ev-id=.*?<\/li>/gs)!;
		expect(rows[0]).not.toContain('class="price');
		expect(rows[1]).toMatch(/class="price[^>]*>A pagamento/);
	});
	it('senza serie non c’è elenco', () => expect(card(44.65, 10.93)).not.toContain('<details'));
});

describe('EventCard di un evento annullato (#41)', () => {
	const html = (title: string) => render(EventCard, { props: { event: { ...event, title }, now } }).body;
	it('etichetta di testo solo per gli annullati', () => {
		expect(html('Concerto annullato')).toMatch(/class="tag-cancelled[^>]*>.*Annullato<\/span>/s);
		expect(html('Concerto')).not.toContain('tag-cancelled');
	});
});
