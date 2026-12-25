// Serie di date (#25): più date dello stesso spettacolo diventano una card sola. Solo lettura, nel web: stessa funzione su server
// e client, dopo il filtro e prima delle sezioni.
import type { Event } from './event';
import { fold } from './text';

/** Sotto questa soglia le date restano card separate. */
export const MIN_DATES = 3;

type Grouped = Pick<Event, 'id' | 'title' | 'venueName' | 'citySlug' | 'longRunning'>;

/** Titolo, luogo e comune; vuota (mai unire) se uno manca o per mostre e rassegne lunghe. */
function seriesKey(e: Grouped): string {
	if (e.longRunning || !e.citySlug) return '';
	const title = fold(e.title);
	const venue = fold(e.venueName);
	return title && venue ? `${title}\n${venue}\n${e.citySlug}` : '';
}

/**
 * `heads`: le card, nell'ordine ricevuto (di una serie resta la prima data). `dates`: per id della prima data, tutte le date
 * della serie (lei compresa). Lineare: due passaggi sulla lista.
 */
export function groupSeries<T extends Grouped>(events: T[]): { heads: T[]; dates: Map<string, T[]> } {
	const keys = events.map(seriesKey);
	const byKey = new Map<string, T[]>();
	events.forEach((e, i) => {
		if (!keys[i]) return;
		const list = byKey.get(keys[i]);
		if (list) list.push(e);
		else byKey.set(keys[i], [e]);
	});
	const heads: T[] = [];
	const dates = new Map<string, T[]>();
	events.forEach((e, i) => {
		const list = byKey.get(keys[i]);
		if (!list || list.length < MIN_DATES) heads.push(e);
		else if (list[0] === e) {
			heads.push(e);
			dates.set(e.id, list);
		}
	});
	return { heads, dates };
}

/** Le card riportate a eventi: ogni prima data seguita dalle altre della sua serie. */
export const expandSeries = <T extends Pick<Event, 'id'>>(heads: T[], dates: Map<string, T[]>): T[] => heads.flatMap((e) => dates.get(e.id) ?? [e]);
