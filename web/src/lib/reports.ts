// Segnalazioni di contenuti (DSA, art. 16). Regole e limiti: firebase/firestore.rules, collezione `reports`.
import { errorMessage, isVerifyError } from './errors';
import { dayNum } from './favLimits';
import { session } from './session.svelte';
import { KEYS, readJson, writeJson } from './storage';

export const REASONS = {
	illegal: 'Contenuto illegale',
	misleading: 'Informazioni false o ingannevoli',
	personal: 'Dati personali miei o di altri',
	other: 'Altro'
} as const;
export type Reason = keyof typeof REASONS;

export const REPORT_LIMITS = { textMin: 10, textMax: 1000, decisionMin: 3, decisionMax: 500 } as const;

export interface ReportInput {
	eventId: string;
	reason: Reason;
	text: string;
	email: string;
}

/** Controlli prima dell'invio: gli stessi delle regole, per dire all'utente cosa correggere. */
export function validateReport(r: ReportInput): string | null {
	const text = r.text.trim();
	if (text.length < REPORT_LIMITS.textMin) return `Spiega in almeno ${REPORT_LIMITS.textMin} caratteri cosa non va.`;
	if (text.length > REPORT_LIMITS.textMax) return `Massimo ${REPORT_LIMITS.textMax} caratteri.`;
	const email = r.email.trim();
	if (email && (email.length > 254 || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email))) return 'L’indirizzo email non sembra valido.';
	return null;
}

/** Un dispositivo, una segnalazione per evento: freno leggero contro i duplicati (non è una difesa dagli abusi). */
export const alreadyReported = (eventId: string) => readJson<string[]>(KEYS.reported, []).includes(eventId);
const remember = (eventId: string) => writeJson(KEYS.reported, [...new Set([...readJson<string[]>(KEYS.reported, []), eventId])].slice(-200));

/** Come nelle regole: l'id è AAAAMMGG_0…199 (giorno UTC), quindi al massimo 200 segnalazioni al giorno in tutto. */
const SLOTS_PER_DAY = 200;

/** Id da provare in ordine: 5 posti a caso di oggi, poi ieri e domani per un orologio sfasato a cavallo di mezzanotte. */
export const reportIds = (now: number, random = Math.random) =>
	[0, 0, 0, 0, 0, -1, 1].map((d) => `${dayNum(now + d * 86_400_000)}_${Math.floor(random() * SLOTS_PER_DAY)}`);

const isDenied = (e: unknown) => (e as { code?: string } | null)?.code === 'permission-denied';

/** `permission-denied` arriva dal tetto giornaliero, da App Check o da un evento rimosso: il testo vale per tutti. */
export function reportErrorMessage(e: unknown): string {
	return errorMessage(
		e,
		isDenied(e)
			? 'In questo momento il modulo non riesce a ricevere la segnalazione: non dipende da ciò che hai scritto. Scrivici all’indirizzo qui sotto.'
			: 'Non sono riuscito a inviare la segnalazione. Riprova tra poco, oppure scrivici all’indirizzo qui sotto.'
	);
}

export async function sendReport(r: ReportInput): Promise<void> {
	const { fs, db } = await session.start();
	const data = {
		eventId: r.eventId,
		reason: r.reason,
		text: r.text.trim(),
		email: r.email.trim(),
		status: 'open',
		createdAt: fs.serverTimestamp()
	};
	const ids = reportIds(Date.now());
	for (let i = 0; ; i++) {
		try {
			// Un posto già occupato sarebbe un update, che le regole negano: si prova il successivo.
			await fs.setDoc(fs.doc(db, 'reports', ids[i]), data);
			break;
		} catch (e) {
			// Con la verifica del browser fallita ogni tentativo sarebbe negato: ci si ferma al primo.
			if (!isDenied(e) || isVerifyError(e) || i === ids.length - 1) throw e;
		}
	}
	remember(r.eventId);
}

export interface Report {
	id: string;
	eventId: string;
	reason: Reason;
	text: string;
	email: string;
	createdAt: number;
}

export function reportFromSnap(id: string, d: Record<string, unknown>): Report {
	const reason = d.reason as Reason;
	return {
		id,
		eventId: String(d.eventId ?? ''),
		reason: reason in REASONS ? reason : 'other',
		text: String(d.text ?? ''),
		email: String(d.email ?? ''),
		createdAt: (d.createdAt as { toMillis?: () => number } | undefined)?.toMillis?.() ?? 0
	};
}

/** L'esito va comunicato a chi ha segnalato (DSA, art. 17): l'email è facoltativa, quindi non sempre c'è. */
export const replyMailto = (email: string, title: string, remove: boolean, why: string) =>
	`mailto:${encodeURIComponent(email)}?subject=${encodeURIComponent('La tua segnalazione su Eventi Vicini')}&body=${encodeURIComponent(
		`Ciao, abbiamo esaminato la tua segnalazione su “${title}”.\n\nEsito: ${remove ? 'evento rimosso' : 'segnalazione respinta'}.\nMotivo: ${why}\n\nSe non sei d’accordo rispondi a questa email: riesaminiamo la decisione.`
	)}`;
