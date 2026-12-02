// See https://svelte.dev/docs/kit/types#app.d.ts
declare global {
	/** Costante di compilazione (vite.config.ts): vera solo nella build dei test e2e (E2E_HOOKS=1), mai in produzione. */
	const __E2E_HOOKS__: boolean;
	namespace App {
		interface Error {
			message: string;
		}
		/** Shallow routing (lib/eventPanel.ts): l'evento aperto nella scheda sovrapposta e l'id della card o del pin da cui è partito. */
		interface PageState {
			event?: import('$lib/event').Event;
			origin?: string | null;
		}
	}
}

export {};
