import { describe, expect, it } from 'vitest';
import { deaccent, fold, slugify } from './text';

describe('deaccent', () => {
	it("toglie gli accenti e abbassa le maiuscole, lasciando il resto com'è", () => {
		expect(deaccent('FORLÌ')).toBe('forli');
		expect(deaccent('Café')).toBe('cafe');
		expect(deaccent("Sagra dell'Uva")).toBe("sagra dell'uva");
		expect(deaccent('  a   b  ')).toBe('  a   b  ');
	});
});

describe('fold', () => {
	it('è deaccent più punteggiatura e spazi ridotti', () => {
		expect(fold("Reggio nell'Emilia")).toBe('reggio nell emilia');
		expect(fold('  Emilia-Romagna ')).toBe('emilia romagna');
		expect(fold('S.Giovanni')).toBe('s giovanni');
	});
});

describe('slugify', () => {
	it('è deaccent più solo a-z, 0-9 e trattini', () => {
		expect(slugify("Sagra dell'Uva & Città")).toBe('sagra-dell-uva-citta');
		expect(slugify('  --  ')).toBe('');
	});
});
