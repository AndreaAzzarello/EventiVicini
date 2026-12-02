import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import raw from './data/comuni.json';
import { PROVINCE, placeLine, provinceLabel } from './province';

describe('provinceLabel', () => {
	it('«Provincia di X» dal nome per esteso', () => {
		expect(provinceLabel('MO')).toBe('Provincia di Modena');
		expect(provinceLabel('FC')).toBe('Provincia di Forlì-Cesena');
		expect(provinceLabel('AQ')).toBe("Provincia di L'Aquila");
	});
	it('Valle d’Aosta (nessuna provincia) e sigla vuota: niente; sigla ignota: «Prov. XX»', () => {
		expect(provinceLabel('AO')).toBe('');
		expect(provinceLabel('')).toBe('');
		expect(provinceLabel('ZZ')).toBe('Prov. ZZ');
	});
});

describe('placeLine', () => {
	it('provincia e regione per esteso', () => {
		expect(placeLine({ province: 'MO', region: 'Emilia-Romagna' })).toBe('Provincia di Modena · Emilia-Romagna');
	});
	it('nome bilingue: l’altro nome apre la seconda riga', () => {
		expect(placeLine({ alt: 'Moos in Passeier', province: 'BZ', region: 'Trentino-Alto Adige' })).toBe('Moos in Passeier · Provincia di Bolzano · Trentino-Alto Adige');
	});
	it('senza le parti mancanti non restano separatori', () => {
		expect(placeLine({ region: 'Lombardia' })).toBe('Lombardia');
		expect(placeLine({ province: 'MO' })).toBe('Provincia di Modena');
		expect(placeLine({ alt: 'Aoste', province: 'AO', region: "Valle d'Aosta" })).toBe("Aoste · Valle d'Aosta");
		expect(placeLine({})).toBe('');
	});
});

describe('tabella PROVINCE', () => {
	const importer = JSON.parse(readFileSync('../tools/importer/provinces.json', 'utf-8')) as Record<string, [string, string]>;
	it('ha le stesse sigle di tools/importer/provinces.json', () => {
		expect(Object.keys(PROVINCE).sort()).toEqual(Object.keys(importer).sort());
	});
	it('stessi nomi (i caratteri non ASCII del file sono rovinati: si confronta il resto)', () => {
		for (const [sigla, [name]] of Object.entries(importer)) {
			if (name.includes('�') || !name.split('').every((ch) => ch.charCodeAt(0) < 128)) continue;
			expect(PROVINCE[sigla], sigla).toBe(name);
		}
	});
	it('copre ogni sigla del dataset dei comuni', () => {
		const sigle = new Set((raw as unknown as { c: (string | number)[][] }).c.map((r) => r[2] as string));
		for (const s of sigle) expect(PROVINCE[s], s).toBeTruthy();
	});
});
