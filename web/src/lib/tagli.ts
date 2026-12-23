// Pagine di atterraggio /citta/<slug>/<taglio> (#21, ADR 0006): una tabella sola. Un taglio è un filtro fisso sulla pagina città.
import { dayInput, parseDay, romeParts, romeTime, shortDate, windowRange, type DateWindow } from './dates';
import { CATEGORIES, type Event } from './event';
import { EMPTY_FILTER, applyFilter, filterToParams, type Filter } from './filters';
import { fmtNum } from './format';

/** Eventi nel taglio, ed eventi della città fuori dal taglio, sotto i quali la pagina è `noindex` (sottile o doppione della città). */
export const MIN_IN = 3;
export const MIN_OUT = 3;

export const TAGLI = {
	bambini: {
		patch: { kids: true },
		link: 'Per bambini',
		one: 'Un evento per bambini',
		many: 'eventi per bambini',
		empty: (city: string) => `Nessun evento per bambini a ${city}`
	},
	gratis: {
		patch: { free: true },
		link: 'Gratis',
		one: 'Un evento gratuito',
		many: 'eventi gratuiti',
		empty: (city: string) => `Nessun evento gratuito a ${city}`
	},
	weekend: {
		patch: { when: 'weekend', from: '', to: '' },
		link: 'Weekend',
		one: 'Un evento nel weekend',
		many: 'eventi nel weekend',
		empty: (city: string) => `Nessun evento a ${city} in questo weekend`
	}
} satisfies Record<string, { patch: Partial<Filter>; link: string; one: string; many: string; empty: (city: string) => string }>;

export type Taglio = keyof typeof TAGLI;

/** Sabato e domenica del weekend dopo quello di riferimento, come valori di ?dal= e ?al=. */
export function nextWeekend(now: number): { from: string; to: string } {
	const p = romeParts(windowRange('weekend', now)![0]);
	// a mezzogiorno, così il cambio d'ora non sposta il giorno
	return { from: dayInput(romeTime(p.year, p.month, p.day + 7, 12)), to: dayInput(romeTime(p.year, p.month, p.day + 8, 12)) };
}

/** Il filtro della pagina: quello dell'URL con sopra la regola del taglio, che vince. */
export const withTaglio = (f: Filter, taglio: Taglio | undefined): Filter => (taglio ? { ...f, ...TAGLI[taglio].patch } : f);

/** False se l'utente ha tolto o cambiato il filtro del taglio: la pagina non può più chiamarsi così. */
export const keepsTaglio = (f: Filter, taglio: Taglio) => Object.entries(TAGLI[taglio].patch).every(([k, v]) => f[k as keyof Filter] === v);

/** I soli parametri del taglio ("gratis=1"). */
export const taglioParams = (taglio: Taglio) => filterToParams(withTaglio(EMPTY_FILTER, taglio));

/** I parametri dell'URL di una pagina taglio: quello implicito nel percorso si toglie. */
export function extraParams(f: Filter, taglio: Taglio | undefined): URLSearchParams {
	const p = filterToParams(f);
	if (taglio) for (const k of [...taglioParams(taglio).keys()]) p.delete(k);
	return p;
}

/** Vale la pena indicizzare la pagina? Il conto è sul solo taglio, senza mostre e rassegne lunghe. Per il weekend basta il corrente o il successivo. */
export function indexable(events: Event[], taglio: Taglio, now: number): boolean {
	const pool = events.filter((e) => !e.longRunning && e.endTime >= now);
	const enough = (f: Filter) => {
		const n = applyFilter(pool, f, now, null).length;
		return n >= MIN_IN && pool.length - n >= MIN_OUT;
	};
	const base = withTaglio(EMPTY_FILTER, taglio);
	return enough(base) || (taglio === 'weekend' && enough({ ...EMPTY_FILTER, when: 'range', ...nextWeekend(now) }));
}

export const indexableTagli = (events: Event[], now: number) => (Object.keys(TAGLI) as Taglio[]).filter((t) => indexable(events, t, now));

const WHEN_TEXT: Partial<Record<DateWindow, string>> = { today: 'Oggi', tonight: 'Stasera', tomorrow: 'Domani', weekend: 'Weekend', week: 'Prossimi 7 giorni' };

const dayText = (v: string) => {
	const [y, m, d] = parseDay(v)!;
	return shortDate(romeTime(y, m, d, 12));
};

/** Testo di «Condividi» per città e taglio: i filtri attivi a parole. La ricerca scritta resta solo nel link. */
export function shareText(f: Filter, city: string): string {
	const head = `${WHEN_TEXT[f.when] ?? 'Eventi'}${f.kids ? ' con bambini' : ''}${f.free ? ' gratis' : ''} a ${city}`;
	const dates = f.when !== 'range' || !f.from ? '' : f.to && f.to !== f.from ? ` dal ${dayText(f.from)} al ${dayText(f.to)}` : `, ${dayText(f.from)}`;
	return `${head}${dates}${f.category ? ` · ${CATEGORIES[f.category]}` : ''}`;
}

/** Meta description: conteggio, luogo e i primi due titoli veri. */
export function taglioDescription(taglio: Taglio, events: Event[], where: string): string {
	const t = TAGLI[taglio];
	if (!events.length) return `${t.empty(where)}: guarda gli altri eventi in programma.`;
	const count = events.length === 1 ? t.one : `${fmtNum(events.length)} ${t.many}`;
	return `${count} a ${where}: ${events.slice(0, 2).map((e) => e.title).join(', ')}.`;
}
