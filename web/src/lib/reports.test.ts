import { beforeEach, describe, expect, it, vi } from 'vitest';
import { VERIFY_MESSAGE, noteAppCheck, resetAppCheckNote } from './errors';
import { replyMailto, reportErrorMessage, reportIds, sendReport } from './reports';

const setDoc = vi.hoisted(() => vi.fn());
vi.mock('./session.svelte', () => ({
	session: { start: async () => ({ db: {}, fs: { doc: (_db: unknown, _c: string, id: string) => id, setDoc, serverTimestamp: () => 'ts' } }) }
}));

beforeEach(() => {
	resetAppCheckNote();
	setDoc.mockReset();
});

describe('invio: posto occupato o verifica fallita', () => {
	const report = { eventId: 'e1', reason: 'other' as const, text: 'Segnalazione di prova.', email: '' };
	const denied = Object.assign(new Error('x'), { code: 'permission-denied' });

	it('posto occupato: prova il successivo finché uno passa', async () => {
		setDoc.mockRejectedValueOnce(denied).mockRejectedValueOnce(denied).mockResolvedValue(undefined);
		await sendReport(report);
		expect(setDoc).toHaveBeenCalledTimes(3);
	});
	it('tutti negati: 7 tentativi, poi l’errore', async () => {
		setDoc.mockRejectedValue(denied);
		await expect(sendReport(report)).rejects.toBe(denied);
		expect(setDoc).toHaveBeenCalledTimes(7);
	});
	it('verifica del browser fallita: un solo tentativo', async () => {
		noteAppCheck(false);
		setDoc.mockRejectedValue(denied);
		await expect(sendReport(report)).rejects.toBe(denied);
		expect(setDoc).toHaveBeenCalledTimes(1);
	});
});

describe('id delle segnalazioni (tetto giornaliero nelle regole)', () => {
	const now = Date.UTC(2026, 11, 31, 23, 59);
	it('5 posti di oggi, poi ieri e domani, sempre tra 0 e 199', () => {
		expect(reportIds(now, () => 0)).toEqual([...Array(5).fill('20261231_0'), '20261230_0', '20270101_0']);
		expect(reportIds(now, () => 0.9999)[0]).toBe('20261231_199');
	});
});

describe('messaggio quando il modulo non riesce a inviare', () => {
	const denied = Object.assign(new Error('x'), { code: 'permission-denied' });
	const CLOSED =
		'In questo momento il modulo non riesce a ricevere la segnalazione: non dipende da ciò che hai scritto. Scrivici all’indirizzo qui sotto.';

	it('tetto raggiunto, con verifica riuscita o non tentata: invito a scrivere', () => {
		expect(reportErrorMessage(denied)).toBe(CLOSED);
		noteAppCheck(true);
		expect(reportErrorMessage(denied)).toBe(CLOSED);
	});
	it('verifica del browser fallita: resta il suo messaggio', () => {
		noteAppCheck(false);
		expect(reportErrorMessage(denied)).toBe(VERIFY_MESSAGE);
	});
	it('rete: il testo di sempre', () => {
		expect(reportErrorMessage(new TypeError('Failed to fetch'))).toContain('Riprova tra poco');
	});
});

describe('risposta a chi ha segnalato', () => {
	it('il link codifica l’indirizzo: un solo destinatario, oggetto e testo del sito', () => {
		const email = 'a+b@b.it?x=1&subject=Altro';
		const url = new URL(replyMailto(email, 'Sagra', true, 'Annullata.'));
		expect(decodeURIComponent(url.pathname)).toBe(email);
		expect([...url.searchParams.keys()]).toEqual(['subject', 'body']);
		expect(url.searchParams.get('subject')).toBe('La tua segnalazione su Eventi Vicini');
		expect(url.searchParams.get('body')).toContain('Esito: evento rimosso.\nMotivo: Annullata.');
	});
});
