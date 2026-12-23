import { toast } from './toast.svelte';

/** Condivisione di sistema (Web Share API); dove non c'è si copia il solo link. Niente identificativi né tracciamento. */
export async function shareLink(data: { title: string; text: string; url: string }) {
	if (navigator.share) {
		try {
			await navigator.share(data);
		} catch {
			// condivisione annullata dall'utente
		}
		return;
	}
	try {
		await navigator.clipboard.writeText(data.url);
		toast('Link copiato negli appunti.');
	} catch {
		toast('Non sono riuscito a copiarlo: seleziona l’indirizzo dalla barra del browser.');
	}
}
