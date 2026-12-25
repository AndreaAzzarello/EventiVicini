import { HTML_CACHE } from '$lib/server/cache';
import { error, redirect } from '@sveltejs/kit';
import { cityPath, slugify } from '$lib/event';
import { applyFilter, filterFromParams, groupingFor } from '$lib/filters';
import { hasCoords } from '$lib/geo';
import { inFeed } from '$lib/ics';
import { sections } from '$lib/sections';
import { expandSeries, groupSeries } from '$lib/series';
import { EMPTY_FILTER } from '$lib/filters';
import { indexable, indexableTagli, nextWeekend, taglioDescription, taglioParams, withTaglio, type Taglio } from '$lib/tagli';
import { taglioH1 } from '$lib/server/tagli';
import { comuneBySlug } from '$lib/server/comuneSlug';
import { coverage, eventsInCityList, regionCoverage } from '$lib/server/firestore';
import type { PageServerLoad } from './$types';

/** Card per pagina: tante nell'HTML (e poi «Mostra altri»), perché renderne centinaia costa CPU al Worker (#51). */
const PAGE_SIZE = 24;
/** Stesso tetto di eventsInCity (limit = 100): se la lista lo raggiunge, gli eventi in più non sono qui (la home li mostra). */
const CITY_LIMIT = 100;

export const load = (async ({ params, setHeaders, url }) => {
	if (params.slug !== slugify(params.slug)) error(404, 'Città non trovata');
	// Stessa load per /citta/<slug> e /citta/<slug>/<taglio> (matcher in src/params/taglio.ts).
	const taglio = (params as { taglio?: Taglio }).taglio;
	const { events, complete, version } = await eventsInCityList(params.slug);
	// Senza eventi non sappiamo nemmeno il nome della città: 404 vero, non una pagina vuota indicizzata.
	if (!events.length) {
		// /citta/bozen o /citta/bolzano-bozen: l'indirizzo canonico è quello col nome italiano
		const alias = (await coverage().catch(() => [])).flatMap((r) => r.comuni).find(
			(c) => c.alt && [c.alt, `${c.name} ${c.alt}`, `${c.alt} ${c.name}`].some((n) => slugify(n) === params.slug)
		);
		if (alias) redirect(301, cityPath(alias.slug) + (taglio ? `/${taglio}` : ''));
		// Comune vero ma senza eventi propri: 302 (non 301) perché domani potrebbe averne; la home mostra gli eventi vicini.
		if (await comuneBySlug(params.slug)) redirect(302, `/?luogo=${params.slug}${taglio ? `&${taglioParams(taglio)}` : ''}`);
		error(404, 'Nessun evento in programma per questa città.');
	}
	// Lista possibilmente parziale (import a metà, query fallita, vuoto sospetto): niente cache del bordo né del browser, come la home.
	setHeaders({ 'cache-control': complete ? HTML_CACHE : 'no-store' });
	const { city, province, region } = events[0];
	// Link alla pagina regione solo se esiste (regione coperta): niente breadcrumb che portano a un 404.
	const regionSlug = region ? slugify(region) : '';
	const regionPage = regionSlug ? await regionCoverage(regionSlug).catch(() => null) : null;
	const cityAlt = events.find((e) => e.cityAlt)?.cityAlt ?? '';
	// Centro della mappa senza pin: dalla lista intera, perché nelle città grandi il browser ha solo una pagina già filtrata.
	const placed = events.filter(hasCoords);
	const center = placed.length
		? { lat: placed.reduce((n, e) => n + e.lat, 0) / placed.length, lng: placed.reduce((n, e) => n + e.lng, 0) / placed.length }
		: await comuneBySlug(params.slug).catch(() => null);
	// `version`: il browser la rimanda a /api/citta (parametro v) per leggere la stessa lista dell'HTML.
	const meta = { center, version, slug: params.slug, capped: events.length >= CITY_LIMIT, city, cityAlt, province, region, regionSlug: regionPage ? regionSlug : '' };
	const now = Date.now();
	const liveCount = events.filter((e) => e.endTime >= now).length;
	// Il link al feed compare solo se ci entra qualcosa (si decide sulla lista intera, non sulla pagina di card).
	const feed = events.some((e) => inFeed(e, now));
	// Tagli: link solo verso pagine indicizzabili. Con una lista parziale non si deduce nessun noindex.
	const tagli = indexableTagli(events, now);
	const where = `${cityAlt ? `${city} / ${cityAlt}` : city}${province ? ` (${province})` : ''}`;
	let landing = null;
	if (taglio) {
		const next = nextWeekend(now);
		const matching = applyFilter(events, withTaglio(EMPTY_FILTER, taglio), now, null);
		landing = {
			h1: taglioH1(taglio, cityAlt ? `${city} / ${cityAlt}` : city, now),
			description: taglioDescription(taglio, matching, where),
			count: matching.length,
			noindex: complete && !indexable(events, taglio, now),
			// Stato vuoto del weekend: si rimanda al successivo, se ha qualcosa.
			next: taglio === 'weekend' && applyFilter(events, { ...EMPTY_FILTER, when: 'range', ...next }, now, null).length ? next : null
		};
	}
	const common = { ...meta, feed, taglio, tagli, landing };
	// Città piccola: tutto nell'HTML, il browser filtra come sempre.
	if (liveCount <= PAGE_SIZE) return { ...common, events, all: true, total: liveCount, cards: 0, liveCount, pagina: 1, pages: 1, sectionCounts: null };

	// Città grande: la pagina ?pagina=N della lista già filtrata (filtri dell'URL, più il taglio) e ordinata per sezioni.
	const filter = withTaglio(filterFromParams(url.searchParams), taglio);
	const matching = applyFilter(events, filter, now, null);
	const { heads, dates } = groupSeries(matching);
	const groups = sections(heads, now, groupingFor(filter, now));
	// Si pagina per card: una serie di date non si spezza tra due pagine.
	const list = groups.flatMap((g) => g.events);
	const pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
	const asked = Number(url.searchParams.get('pagina'));
	const pagina = Number.isInteger(asked) && asked >= 1 ? asked : 1;
	if (pagina > pages) {
		const to = new URL(url);
		if (pages > 1) to.searchParams.set('pagina', String(pages));
		else to.searchParams.delete('pagina');
		redirect(302, to.pathname + to.search);
	}
	const sectionCounts = Object.fromEntries(groups.map((g) => [g.key, g.events.length]));
	const shown = expandSeries(list.slice((pagina - 1) * PAGE_SIZE, pagina * PAGE_SIZE), dates);
	return { ...common, events: shown, all: false, total: matching.length, cards: list.length, liveCount, pagina, pages, sectionCounts };
}) satisfies PageServerLoad;
