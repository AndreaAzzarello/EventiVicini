// Parità tra i CSV del registro fonti e data/fonti-licenze.ts (#40). Il file lo genera
// tools/importer/build_source_licenses.py; lo controlla anche tools/importer/tests/test_source_licenses.py.
// Se cambi `stato` o `licenza` in un CSV, rilancia lo script (docs/importer.md).
import { readdirSync, readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { fontiLicenze as fonti } from './data/fonti-licenze';
import { eventSource } from './event';

const DIR = new URL('../../../tools/importer/sources/', import.meta.url);

/** CSV con «;» e virgolette (le note contengono «;» e a capo): solo quanto serve a leggere il registro. */
function parseCsv(text: string): string[][] {
	const rows: string[][] = [];
	let row: string[] = [];
	let cell = '';
	let quoted = false;
	for (let i = 0; i < text.length; i++) {
		const c = text[i];
		if (quoted) {
			if (c === '"' && text[i + 1] === '"') {
				cell += '"';
				i++;
			} else if (c === '"') {
				quoted = false;
			} else {
				cell += c;
			}
		} else if (c === '"') {
			quoted = true;
		} else if (c === ';') {
			row.push(cell);
			cell = '';
		} else if (c === '\n' || c === '\r') {
			if (c === '\r' && text[i + 1] === '\n') i++;
			row.push(cell);
			cell = '';
			if (row.some(Boolean)) rows.push(row);
			row = [];
		} else {
			cell += c;
		}
	}
	if (cell || row.length) {
		row.push(cell);
		rows.push(row);
	}
	return rows;
}

const hostOf = (url: string) => {
	try {
		return new URL(url.trim()).hostname.toLowerCase().replace(/^www\./, '');
	} catch {
		return '';
	}
};

function fromRegistry() {
	const found: Record<string, Set<string>> = { 'CC-BY-4.0': new Set(), 'CC-BY-3.0': new Set() };
	for (const name of readdirSync(DIR).filter((n) => n.endsWith('.csv'))) {
		const [head, ...rows] = parseCsv(readFileSync(new URL(name, DIR), 'utf8').replace(/^\uFEFF/, ''));
		const col = (n: string) => head.indexOf(n);
		for (const r of rows) {
			const lic = r[col('licenza')];
			if (r[col('stato')] !== 'attivo' || !found[lic]) continue;
			for (const c of ['sito', 'url_eventi']) {
				const h = hostOf(r[col(c)] ?? '');
				if (h) found[lic].add(h);
			}
		}
	}
	return Object.fromEntries(Object.entries(found).map(([k, v]) => [k, [...v].sort()]));
}

describe('fonti-licenze.ts', () => {
	it('coincide con il registro delle fonti attive', () => {
		expect(fonti).toEqual(fromRegistry());
	});

	it('ogni host ha una sola licenza ed è scritto senza www', () => {
		const all = [...fonti['CC-BY-4.0'], ...fonti['CC-BY-3.0']];
		expect(new Set(all).size).toBe(all.length);
		expect(all.filter((h) => h.startsWith('www.') || h !== h.toLowerCase())).toEqual([]);
	});

	it('ogni host della tabella dà la licenza nel dettaglio', () => {
		for (const h of fonti['CC-BY-4.0'].slice(0, 50)) {
			expect(eventSource({ source: 'scraper', sourceUrl: `https://${h}/eventi/x` }).license?.text).toBe('CC BY 4.0');
		}
		for (const h of fonti['CC-BY-3.0']) {
			expect(eventSource({ source: 'scraper', sourceUrl: `https://${h}/eventi/x` }).license?.text).toBe('CC BY 3.0');
		}
	});
});
