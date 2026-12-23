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
