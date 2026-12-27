import { MAX_DAYS, allDay, romeParts } from './dates';
import { eventSource, isCancelled, type Event } from './event';

/** RFC 5545 §3.1: righe di al massimo 75 ottetti, le continuazioni iniziano con uno spazio. Non spezza i caratteri UTF-8. */
export function foldLine(line: string): string {
	const out: string[] = [];
	let start = 0;
	let bytes = 0;
	let max = 75;
	// Ottetti UTF-8 dal code point: TextEncoder per carattere costa troppa CPU su un feed intero.
	for (let i = 0; i < line.length; ) {
		const c = line.codePointAt(i)!;
		const n = c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
		if (bytes + n > max) {
			out.push(line.slice(start, i));
			start = i;
			bytes = 0;
			max = 74; // lo spazio iniziale della continuazione conta
		}
		bytes += n;
		i += c > 0xffff ? 2 : 1;
	}
	out.push(line.slice(start));
	return out.join('\r\n ');
}

/** Testo (§3.3.11): escape, e via i caratteri di controllo (ammesso solo il tab). */
const esc = (s: string) =>
	s
		.replace(/\\/g, '\\\\')
		.replace(/;/g, '\\;')
		.replace(/,/g, '\\,')
		.replace(/\r\n|\r|\n/g, '\\n')
		.replace(/[^\P{Cc}\t]/gu, '');

const utc = (ms: number) => new Date(ms).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');

const ymd = (y: number, m: number, d: number) => new Date(Date.UTC(y, m - 1, d)).toISOString().slice(0, 10).replace(/-/g, '');

/** DTSTART/DTEND: per gli eventi senza orario date intere nel fuso italiano, con fine esclusiva. DTEND solo se dopo DTSTART. */
function when(e: Event): string[] {
	if (!allDay(e.startTime, e.endTime))
		return [`DTSTART:${utc(e.startTime)}`, ...(e.endTime > e.startTime ? [`DTEND:${utc(e.endTime)}`] : [])];
	const s = romeParts(e.startTime);
	const l = romeParts(Math.max(e.startTime, e.endTime));
	return [`DTSTART;VALUE=DATE:${ymd(s.year, s.month, s.day)}`, `DTEND;VALUE=DATE:${ymd(l.year, l.month, l.day + 1)}`];
}

function vevent(e: Event, url: string, description: string, now: number, extra: string[] = []): string[] {
	// Posizione solo al centro del comune: come il sito, niente indirizzo né coordinate precise.
	const location = e.approxLocation ? e.city : [e.venueName, e.address].filter(Boolean).join(', ');
	return [
		'BEGIN:VEVENT',
		`UID:${esc(e.id)}@eventi-vicini`,
		`DTSTAMP:${utc(now)}`,
		...when(e),
		`SUMMARY:${esc(e.title)}`,
		isCancelled(e) ? 'STATUS:CANCELLED' : '',
		description && `DESCRIPTION:${esc(description)}`,
		location && `LOCATION:${esc(location)}`,
		e.approxLocation ? '' : `GEO:${e.lat.toFixed(6)};${e.lng.toFixed(6)}`,
		`URL:${url}`,
		...extra,
		'END:VEVENT'
	].filter(Boolean);
}

const calendar = (lines: string[]) =>
	['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Eventi Vicini//IT', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH', ...lines, 'END:VCALENDAR']
		.map(foldLine)
		.join('\r\n') + '\r\n';

/** File iCalendar con un solo evento. */
export function buildIcs(e: Event, url: string, now = Date.now()): string {
	return calendar(vevent(e, url, [e.shortDescription, url].filter(Boolean).join('\n\n'), now));
}

/**
 * Cosa entra nel feed di città (ADR 0005): solo ciò che si può ridistribuire. Con un sourceUrl serve una licenza aperta nota,
 * qualunque sia `source` (l'evento importato e poi modificato dall'admin diventa «manual»); senza, entra solo la redazione.
 * Mai Ticketmaster (termini), mai proposte degli utenti (/termini le autorizza solo nell'agenda) né righe di bundle senza
 * fonte. Fuori le mostre lunghe, i conclusi e oltre MAX_DAYS.
 */
export function inFeed(e: Event, now: number): boolean {
	if (e.source === 'user' || e.sourceUnknown || e.longRunning || e.endTime < now || e.startTime > now + MAX_DAYS * 86_400_000) return false;
	const source = eventSource(e);
	return source.text !== 'Ticketmaster' && (e.sourceUrl ? !!source.license : e.source === 'manual');
}

/** Attribuzione come sul sito: fonte, indirizzo, licenza. Poi la scheda. */
function attribution(e: Event, url: string): string {
	const s = eventSource(e);
	return [
		`Fonte: ${s.text}`,
		s.href,
		s.license && `Licenza ${s.license.text}: ${s.license.href}`,
		`Scheda: ${url}`
	]
		.filter(Boolean)
		.join('\n');
}

// Un calendario vuoto deve avere comunque un componente (§3.6): il fuso italiano.
const ROME_ZONE = [
	'BEGIN:VTIMEZONE',
	'TZID:Europe/Rome',
	'BEGIN:DAYLIGHT',
	'DTSTART:19700329T020000',
	'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU',
	'TZOFFSETFROM:+0100',
	'TZOFFSETTO:+0200',
	'END:DAYLIGHT',
	'BEGIN:STANDARD',
	'DTSTART:19701025T030000',
	'RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU',
	'TZOFFSETFROM:+0200',
	'TZOFFSETTO:+0100',
	'END:STANDARD',
	'END:VTIMEZONE'
];

/** Feed di una città, a cui abbonarsi. Filtra da sé con `inFeed`. */
export function buildCityIcs(events: Event[], city: string, urlOf: (e: Event) => string, now = Date.now()): string {
	const name = esc(`Eventi a ${city} · Eventi Vicini`);
	const items = events.filter((e) => inFeed(e, now)).flatMap((e) => vevent(e, urlOf(e), attribution(e, urlOf(e)), now, ['TRANSP:TRANSPARENT']));
	return calendar([
		`NAME:${name}`,
		`X-WR-CALNAME:${name}`,
		'REFRESH-INTERVAL;VALUE=DURATION:PT12H',
		'X-PUBLISHED-TTL:PT12H',
		...(items.length ? items : ROME_ZONE)
	]);
}
