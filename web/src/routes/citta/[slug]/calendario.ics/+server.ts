import { error, redirect } from '@sveltejs/kit';
import { siteUrl } from '$lib/config';
import { cityPath, eventPath, slugify } from '$lib/event';
import { buildCityIcs } from '$lib/ics';
import { comuneBySlug } from '$lib/server/comuneSlug';
import { coverage, eventsInCityList } from '$lib/server/firestore';
import type { RequestHandler } from './$types';

// Niente `v` nell'URL (l'abbonamento ha un indirizzo fisso) e un deploy non svuota la cache: un'ora.
const FEED_CACHE = 'public, max-age=3600, s-maxage=3600';

// Un errore, non un calendario vuoto: il client abbonato tiene la copia che ha invece di cancellare gli eventi.
const unavailable = () => new Response('Calendario non disponibile, riprova più tardi.', { status: 503, headers: { 'cache-control': 'no-store', 'retry-after': '3600' } });

// GET /citta/<slug>/calendario.ics: feed iCal con la stessa lista (e la stessa voce di cache) della pagina città.
export const GET: RequestHandler = async ({ params }) => {
	const { slug } = params;
	if (slug !== slugify(slug)) error(404, 'Città non trovata');
	const list = await eventsInCityList(slug).catch((err) => {
		console.warn('feed città non disponibile:', err);
		return null;
	});
	if (!list || (!list.events.length && !list.complete)) return unavailable();
	let city: string | undefined = list.events[0]?.city;
	if (!city) {
		const alias = (await coverage().catch(() => [])).flatMap((r) => r.comuni).find(
			(c) => c.alt && [c.alt, `${c.name} ${c.alt}`, `${c.alt} ${c.name}`].some((n) => slugify(n) === slug)
		);
		if (alias) redirect(301, `${cityPath(alias.slug)}/calendario.ics`);
		city = (await comuneBySlug(slug))?.label;
		if (!city) error(404, 'Città non trovata');
	}
	return new Response(buildCityIcs(list.events, city, (e) => siteUrl() + eventPath(e)), {
		headers: {
			'content-type': 'text/calendar; charset=utf-8',
			'content-disposition': `attachment; filename="eventi-${slug}.ics"`,
			'cache-control': list.complete ? FEED_CACHE : 'no-store',
			'x-robots-tag': 'noindex'
		}
	});
};
