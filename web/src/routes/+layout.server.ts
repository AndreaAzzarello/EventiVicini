import { legalInfo } from '$lib/server/legal';
import type { LayoutServerLoad } from './$types';

// Il contatto serve alla scheda evento sovrapposta (segnalazioni), che sta nel layout: solo una variabile d'ambiente, nessuna lettura.
export const load: LayoutServerLoad = () => ({ contact: legalInfo().email });
