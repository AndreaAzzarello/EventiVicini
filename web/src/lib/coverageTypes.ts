// Tipi della copertura (comuni con eventi, raggruppati per regione). Solo tipi, nessun import: li usano sia `comuni.ts` sia `places.ts`,
// che così non si importano più a vicenda.

export interface CoverageComune {
	name: string;
	slug: string;
	province: string;
	lat: number;
	lng: number;
	events: number;
	/** Nome nell'altra lingua ufficiale (Bozen, Aoste). */
	alt?: string;
}
export interface CoverageRegion {
	slug: string;
	name: string;
	comuni: CoverageComune[];
}
