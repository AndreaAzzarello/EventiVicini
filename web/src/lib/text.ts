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
