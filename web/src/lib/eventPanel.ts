import { pushState, replaceState } from '$app/navigation';
import { page } from '$app/state';
import { eventPath, type Event } from '$lib/event';

/** Chiave del contesto Svelte: le pagine che montano le card e la scheda sovrapposta la impostano, altrove le card navigano come link. */
export const PANEL_CONTEXT = 'eventPanel';

/** Clic semplice col tasto principale: Ctrl/Cmd/Maiusc/Alt e tasto centrale restano al browser (nuova scheda). */
export const isPlainClick = (e: MouseEvent) => e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;

/**
 * Apre l'evento nella scheda sovrapposta (shallow routing): l'URL diventa quello dell'evento, la pagina sotto resta dov'è.
 * L'evento è già in memoria (lista o mappa): nessuna richiesta al server. Con una scheda già aperta la voce di cronologia si sostituisce,
 * così «Indietro» la chiude sempre in un passo.
 */
export function openEvent(event: Event, origin: string | null = event.id) {
	const state = { event, origin: page.state.event ? (page.state.origin ?? origin) : origin };
	if (page.state.event) replaceState(eventPath(event), state);
	else pushState(eventPath(event), state);
}

/** Chiude la scheda tornando alla voce di cronologia sotto (la stessa vista, con lo stesso scroll). */
export function closeEvent() {
	if (page.state.event) history.back();
}
