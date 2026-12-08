// Normalizzazione dei testi: un solo punto di partenza per la ricerca (filtri, admin), per i nomi dei luoghi (`fold`) e per gli slug.
// Nessun import: lo possono usare tutti i moduli di `lib` senza creare cicli né trascinare altro codice nei chunk.

/** Senza accenti e minuscolo ("Forlì" → "forli"). Apostrofi, spazi e punteggiatura restano: la ricerca nei filtri usa solo questo. */
export const deaccent = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** Senza accenti, minuscolo; apostrofi, punti e trattini diventano spazi ("Reggio nell'Emilia" = "reggio nell emilia"). */
export const fold = (s: string) =>
	deaccent(s)
		.replace(/['’`´.-]/g, ' ')
		.replace(/\s+/g, ' ')
		.trim();

/** Per URL e chiavi: solo a-z, 0-9 e trattini, al massimo 70 caratteri. Allineata a `slugify` di tools/importer/geo.py sui casi di docs/schema/parity.json (test di parità, #18). */
export function slugify(s: string): string {
	return deaccent(s)
		.replace(/[^a-z0-9]+/g, '-')
		.replace(/^-+|-+$/g, '')
		.slice(0, 70)
		.replace(/-+$/, '');
}
