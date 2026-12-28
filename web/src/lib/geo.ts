import { distanceBetween, geohashForLocation, geohashQueryBounds } from 'geofire-common';
import { slugify } from './text';

export interface LatLng {
	lat: number;
	lng: number;
}

export const RADII_KM = [10, 25, 50, 100] as const;
export const DEFAULT_RADIUS_KM = 25;
/** Riquadro sull'Italia (isole comprese, con un po' di margine): fuori di qui /api/events non legge nulla. */
export const ITALY = { latMin: 35, latMax: 47.5, lngMin: 6, lngMax: 19 };
export const inItaly = (p: LatLng) => p.lat >= ITALY.latMin && p.lat <= ITALY.latMax && p.lng >= ITALY.lngMin && p.lng <= ITALY.lngMax;
/** Centro di partenza finché l'utente non sceglie: i dati iniziali sono nel modenese. */
export const DEFAULT_PLACE = { lat: 44.6471, lng: 10.9252, label: 'Modena' };

/** Falso per le coordinate mancanti (0, 0) o non numeriche: quegli eventi non entrano nella vista della mappa. */
export const hasCoords = (p: LatLng) => Number.isFinite(p.lat) && Number.isFinite(p.lng) && (p.lat !== 0 || p.lng !== 0);

export const distanceKm = (a: LatLng, b: LatLng) => distanceBetween([a.lat, a.lng], [b.lat, b.lng]);
export const geohashOf = (p: LatLng) => geohashForLocation([p.lat, p.lng]);

/** Intervalli di geohash [inizio, fine] che coprono il cerchio: una query Firestore ciascuno. */
export const radiusBounds = (c: LatLng, km: number) => geohashQueryBounds([c.lat, c.lng], km * 1000);

/** Griglia di 0,05° (~5 km) per la cache delle ricerche: chi è vicino condivide la stessa risposta. */
export const snapCoord = (n: number) => Math.round(n * 20) / 20;
/** Margine da aggiungere al raggio quando si interroga dal punto della griglia (metà diagonale ≈ 3,5 km). */
export const SNAP_MARGIN_KM = 4;

export interface Place {
	city: string;
	citySlug: string;
	province: string;
	region: string;
}

/** Risposta Nominatim con addressdetails=1 → comune, sigla provincia, regione. */
export function placeFromNominatim(address: Record<string, string> | undefined): Place | null {
	if (!address) return null;
	const city =
		address.city || address.town || address.village || address.municipality || address.hamlet || '';
	if (!city) return null;
	const iso = address['ISO3166-2-lvl6'] || '';
	return {
		city,
		citySlug: slugify(city),
		province: iso.startsWith('IT-') ? iso.slice(3) : '',
		region: address.state || address.region || '' // a volte Nominatim dà `region` invece di `state`
	};
}

/** Luogo scelto dall'utente. `slug` c'è solo per comuni e regioni coperti. */
export interface ChosenPlace {
	lat: number;
	lng: number;
	label: string;
	slug?: string;
	region?: string;
	/** Posizione del dispositivo: le coordinate esatte restano nel browser, mai nell'URL né nel profilo. */
	exact?: boolean;
}
