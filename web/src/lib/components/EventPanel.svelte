<script lang="ts">
	import X from '@lucide/svelte/icons/x';
	import { onMount, tick, untrack } from 'svelte';
	import { page } from '$app/state';
	import { closeEvent } from '$lib/eventPanel';
	import { eventPath } from '$lib/event';
	import { sheet, WIDE } from '$lib/motion';
	import EventDetail from './EventDetail.svelte';

	// Scheda evento sovrapposta (shallow routing, vedi lib/eventPanel.ts). Da 960 px è un pannello a destra non modale: lista e mappa restano
	// usabili. Sotto è un pannello dal basso modale: il resto della pagina è inert. Ha il suo URL: ricaricare o aprire il link dà la pagina intera.
	let { contact }: { contact: string } = $props();

	const ev = $derived(page.state.event ?? null);
	let wide = $state(true);
	let root = $state<HTMLElement>();
	let origin: string | null = null;
	let wasOpen = false;

	onMount(() => {
		const mq = matchMedia(WIDE);
		wide = mq.matches;
		mq.onchange = (e) => (wide = e.matches);
		return () => (mq.onchange = null);
	});

	// Focus al titolo a ogni evento mostrato; alla chiusura torna alla card da cui si era partiti.
	$effect(() => {
		const id = ev?.id;
		untrack(() => {
			if (id) {
				if (!wasOpen) origin = page.state.origin ?? id;
				wasOpen = true;
				void tick().then(() => {
					root?.querySelector('.body')?.scrollTo({ top: 0 });
					root?.querySelector<HTMLElement>('[data-detail-title]')?.focus({ preventScroll: true });
				});
			} else if (wasOpen) {
				wasOpen = false;
				const back = origin ? document.querySelector<HTMLElement>(`[data-ev-id="${CSS.escape(origin)}"] a`) : null;
				back?.closest('details')?.setAttribute('open', ''); // data di una serie: l'elenco può essere chiuso
				origin = null;
				// su telefono la pagina è ancora inert finché l'altro effetto non la libera: il focus si dà dopo
				void tick().then(() => back?.focus({ preventScroll: true }));
			}
		});
	});

	// Su telefono la scheda è modale: intestazione, contenuto e piè di pagina non ricevono né focus né tocchi.
	$effect(() => {
		if (!ev || wide) return;
		// Se la finestra si stringe con il focus nella pagina, inert lo farebbe perdere: passa al titolo della scheda.
		if (!root?.contains(document.activeElement)) root?.querySelector<HTMLElement>('[data-detail-title]')?.focus({ preventScroll: true });
		const parts = [document.querySelector('.site-header'), document.getElementById('main'), document.querySelector('.site-footer')].filter(
			(n): n is HTMLElement => !!n
		);
		parts.forEach((n) => (n.inert = true));
		return () => parts.forEach((n) => (n.inert = false));
	});

	function onKey(e: KeyboardEvent) {
		if (e.key !== 'Escape' || !ev || e.defaultPrevented) return;
		if (document.querySelector('dialog[open]')) return; // la finestra di segnalazione si chiude da sola
		closeEvent();
	}
</script>

<svelte:window onkeydown={onKey} />

{#if ev}
	<div class="host" class:modal={!wide}>
		{#if !wide}<button type="button" class="scrim" tabindex="-1" aria-hidden="true" onclick={closeEvent}></button>{/if}
		<div
			class="panel"
			bind:this={root}
			role="dialog"
			aria-modal={wide ? 'false' : 'true'}
			aria-labelledby="detail-title"
			data-testid="event-panel"
			in:sheet|local={{ token: '--dur-view' }}
			out:sheet|local={{ token: '--dur' }}
			onoutrostart={(e) => ((e.currentTarget as HTMLElement).inert = true)}
		>
			<div class="bar">
				<a class="full" href={eventPath(ev)} data-sveltekit-preload-data="off">Apri pagina completa</a>
				<button type="button" class="close" aria-label="Chiudi scheda" onclick={closeEvent}><X size={20} aria-hidden="true" /></button>
			</div>
			<div class="body"><EventDetail event={ev} {contact} variant="panel" /></div>
		</div>
	</div>
{/if}

<style>
	.host {
		position: fixed;
		inset: var(--header-offset) 0 0 0;
		z-index: var(--z-panel);
		pointer-events: none;
	}
	.host.modal {
		inset: 0;
	}
	.scrim {
		position: absolute;
		inset: 0;
		border: 0;
		padding: 0;
		background: var(--overlay);
		pointer-events: auto;
	}
	.panel {
		position: absolute;
		display: flex;
		flex-direction: column;
		min-height: 0;
		/* Un gradino sopra card, MapSheet e mappa: tinta propria, bordo marcato e ombra da livello sovrapposto */
		background: var(--surface-raised);
		color: var(--text);
		pointer-events: auto;
		/* Da 960 px: pannello a destra, sotto l'header */
		top: var(--space-3);
		/* Oltre --w-wide il pannello segue il bordo destro del contenuto (stesso margine della mappa) */
		right: max(var(--space-3), env(safe-area-inset-right), calc((100% - var(--w-wide)) / 2 + var(--space-3)));
		bottom: var(--space-3);
		width: min(var(--w-dialog), 40vw);
		border: 1px solid var(--border-strong);
		border-radius: var(--radius);
		box-shadow: var(--shadow-overlay);
	}
	.modal .panel {
		inset: auto 0 0 0;
		width: auto;
		max-height: 92dvh;
		height: 92dvh;
		padding-inline: env(safe-area-inset-left) env(safe-area-inset-right);
		border-width: 1px 0 0;
		border-radius: var(--radius) var(--radius) 0 0;
		box-shadow: var(--shadow-overlay);
	}
	.bar {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
		padding: var(--space-1) var(--space-1) var(--space-1) var(--space-4);
		border-bottom: 1px solid var(--border);
	}
	.full {
		display: inline-flex;
		align-items: center;
		min-height: var(--control);
		color: var(--accent-hover);
		font-size: var(--text-sm);
	}
	.close {
		display: grid;
		place-items: center;
		width: var(--control);
		height: var(--control);
		border: 0;
		border-radius: var(--radius-full);
		background: none;
		color: var(--muted);
		cursor: pointer;
	}
	.close:hover {
		color: var(--text);
	}
	.close:focus-visible,
	.full:focus-visible {
		outline: 2px solid var(--focus);
		outline-offset: 2px;
	}
	.body {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		overscroll-behavior: contain;
		/* Niente padding in basso: la barra azioni di EventDetail (sticky) arriva al bordo e gestisce da sé la safe area. Il padding laterale è ripreso dai suoi margini negativi. */
		padding: var(--space-3) var(--space-4) 0;
	}
</style>
