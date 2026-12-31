<script lang="ts">
	import ArrowLeft from '@lucide/svelte/icons/arrow-left';
	import Ban from '@lucide/svelte/icons/ban';
	import Clock from '@lucide/svelte/icons/clock';
	import ListIcon from '@lucide/svelte/icons/list';
	import MapPin from '@lucide/svelte/icons/map-pin';
	import Ticket from '@lucide/svelte/icons/ticket';
	import X from '@lucide/svelte/icons/x';
	import ZoomIn from '@lucide/svelte/icons/zoom-in';
	import { CATEGORY_ICONS } from '$lib/categoryIcons';
	import { formatWhen } from '$lib/dates';
	import { CATEGORIES, eventPath, isCancelled, PRICE_TYPES, type Event } from '$lib/event';
	import { fmtNum } from '$lib/format';
	import { imageFallback } from '$lib/imageFallback';
	import { imageSources } from '$lib/images';
	import { isPlainClick } from '$lib/eventPanel';
	import type { Placement } from '$lib/mapPopover';
	import { sheet, WIDE } from '$lib/motion';
	import CategoryArt from './CategoryArt.svelte';

	// Anteprima di un pin o di un gruppo di eventi nello stesso luogo. Sta fuori da Leaflet (non è un popup):
	// ridisegnare i marker non la tocca. Con `active` mostra un evento, senza elenca il gruppo.
	// Da 960 px è un popover ancorato al marker (`placement`), sotto è un pannello dal basso (`placement` null).
	let {
		group,
		active = null,
		placement = null,
		root = $bindable(),
		onpick,
		onclose,
		onzoom,
		onlist,
		onopen,
		instant
	}: {
		group: Event[];
		active?: Event | null;
		/** Posizione nel contenitore della mappa (px), lato della freccia e larghezza massima; `hidden` mentre la mappa cambia zoom. null: pannello dal basso. */
		placement?: (Placement & { maxWidth?: number; hidden?: boolean }) | null;
		/** L'elemento della scheda, per misurarla. */
		root?: HTMLElement;
		onpick: (id: string | null) => void;
		onclose: () => void;
		onzoom: (e: Event) => void;
		onlist: (e: Event) => void;
		/** «Apri scheda» nella scheda sovrapposta della pagina; senza, il collegamento naviga. */
		onopen?: (e: Event) => void;
		/** true mentre la mappa si muove: la scheda entra e esce senza animazione. */
		instant?: () => boolean;
	} = $props();

	const MAX_LIST = 20;
	let heading = $state<HTMLElement>();
	let broken = $state(false);
	let loaded = $state(false);
	const img = $derived(active?.imageUrl ? imageSources(active.imageUrl, 'thumb', { mini: active.imageMiniUrl, preview: active.imagePreviewUrl }) : null);
	const Icon = $derived(active ? CATEGORY_ICONS[active.category] : null);

	// Il focus passa al titolo a ogni cambio di contenuto: chi usa la tastiera o lo screen reader sente cosa si è aperto.
	$effect(() => {
		void active?.id;
		void group.length;
		broken = false;
		loaded = false;
		heading?.focus({ preventScroll: true });
		// Sotto 960 px la mappa può uscire dallo schermo: il pannello si porta in vista. Da 960 px il popover sta già dentro la mappa.
		if (!matchMedia(WIDE).matches) root?.scrollIntoView({ block: 'nearest' });
	});

	const imgLoaded = (node: HTMLImageElement) => {
		if (node.complete && node.naturalWidth > 0) loaded = true;
	};
</script>

<!-- |local: si anima solo quando la scheda compare o sparisce da sola, non quando la mappa se ne va con la pagina. In uscita è inert: niente clic su un pannello che sta sparendo. -->
<div
	class="sheet"
	bind:this={root}
	role="dialog"
	aria-modal="false"
	aria-labelledby="sheet-title"
	data-testid="map-sheet"
	data-cat={active?.category}
	data-side={placement?.side}
	style:transform={placement ? `translate(${placement.left}px, ${placement.top}px)` : undefined}
	style:--safe-w={placement?.maxWidth ? `${placement.maxWidth}px` : undefined}
	style:visibility={placement?.hidden ? 'hidden' : undefined}
	in:sheet|local={{ token: '--dur-view', instant }}
	out:sheet|local={{ token: '--dur', instant }}
	onoutrostart={(e) => ((e.currentTarget as HTMLElement).inert = true)}
>
	{#if placement}<span class="arrow" data-side={placement.side} style:left="calc({placement.arrowX}px - var(--space-2))" aria-hidden="true"></span>{/if}
	<button type="button" class="close" aria-label="Chiudi anteprima" onclick={onclose}><X size={20} aria-hidden="true" /></button>
	<div class="body">
		{#if active && Icon}
			{#if group.length > 1}
				<button type="button" class="back" onclick={() => onpick(null)}>
					<ArrowLeft size={16} aria-hidden="true" />Tutti gli eventi qui ({fmtNum(group.length)})
				</button>
			{/if}
			<div class="head">
				<div class="text">
					<p class="kicker"><Icon size={16} aria-hidden="true" />{CATEGORIES[active.category]}{#if isCancelled(active)}<span class="tag-cancelled"><Ban size={16} aria-hidden="true" />Annullato</span>{/if}</p>
					<h2 id="sheet-title" class="title" bind:this={heading} tabindex="-1">{active.title}</h2>
				</div>
				<div class="media" aria-hidden="true">
					<CategoryArt category={active.category} />
					{#if img && !broken}
						<img
							class:loaded
							src={img.src}
							srcset={img.srcset}
							sizes={img.sizes}
							alt=""
							width="64"
							height="64"
							loading="eager"
							fetchpriority="low"
							decoding="async"
							referrerpolicy="no-referrer"
							onload={() => (loaded = true)}
							{@attach imgLoaded}
							{@attach imageFallback(img.original, () => (broken = true))}
						/>
					{/if}
				</div>
			</div>
			<ul class="facts">
				<li><Clock size={16} aria-hidden="true" /><span>{formatWhen(active.startTime, active.endTime)}</span></li>
				<li><MapPin size={16} aria-hidden="true" /><span>{active.approxLocation ? 'Luogo da confermare' : active.venueName || active.city}</span></li>
				<li class:muted={active.priceType === 'unknown'}><Ticket size={16} aria-hidden="true" /><span>{PRICE_TYPES[active.priceType]}</span></li>
			</ul>
			<div class="actions">
				<a
					class="btn btn-primary btn-sm"
					href={eventPath(active)}
					data-sveltekit-preload-data={onopen ? 'off' : undefined}
					onclick={(ev) => {
						if (!onopen || !isPlainClick(ev)) return;
						ev.preventDefault();
						onopen(active);
					}}>Apri scheda</a
				>
				<button type="button" class="btn btn-sm" onclick={() => active && onzoom(active)}><ZoomIn size={16} aria-hidden="true" />Zoom qui</button>
				<button type="button" class="btn btn-sm" onclick={() => active && onlist(active)}><ListIcon size={16} aria-hidden="true" />Vedi nella lista</button>
			</div>
		{:else}
			<h2 id="sheet-title" class="list-title" bind:this={heading} tabindex="-1">{fmtNum(group.length)} eventi in questo luogo</h2>
			<ul class="pick">
				{#each group.slice(0, MAX_LIST) as e (e.id)}
					<li>
						<button type="button" onclick={() => onpick(e.id)}>
							{#if isCancelled(e)}<span class="tag-cancelled"><Ban size={16} aria-hidden="true" />Annullato</span>{/if}
							<span class="t">{e.title}</span>
							<span class="w">{formatWhen(e.startTime, e.endTime)}</span>
						</button>
					</li>
				{/each}
			</ul>
			{#if group.length > MAX_LIST}<p class="more">E altri {fmtNum(group.length - MAX_LIST)} eventi: avvicina la mappa o usa la lista.</p>{/if}
		{/if}
	</div>
</div>

<style>
	.sheet {
		position: absolute;
		z-index: var(--z-sheet);
		left: 0;
		right: 0;
		bottom: 0;
		display: flex;
		flex-direction: column;
		max-height: 55%;
		background: var(--surface);
		color: var(--text);
		border-top: 1px solid var(--border);
		border-radius: var(--radius) var(--radius) 0 0;
		box-shadow: var(--shadow-overlay);
	}
	/* Il contenuto scorre qui dentro: la freccia del popover sta fuori e non viene ritagliata. */
	.body {
		display: grid;
		align-content: start;
		gap: var(--space-2);
		min-height: 0;
		overflow-y: auto;
		padding: var(--space-3) var(--space-4) max(var(--space-4), env(safe-area-inset-bottom));
	}
	@media (max-width: 959px) and (max-height: 499px) {
		.sheet {
			max-height: 85%;
		}
	}
	@media (min-width: 960px), (min-width: 940px) and (min-height: 500px) {
		/* Popover ancorato: EventsMap lo posiziona con translate dall'angolo in alto a sinistra della mappa. */
		.sheet {
			left: 0;
			top: 0;
			right: auto;
			bottom: auto;
			width: min(calc(var(--space-7) * 6), var(--safe-w, 100%));
			max-height: 60%;
			border: 1px solid var(--border-strong);
			border-radius: var(--radius);
			box-shadow: var(--shadow-lift);
		}
		.body {
			padding-bottom: var(--space-4);
		}
	}
	/* Freccia da --space-2: un triangolo in --border-strong con sopra uno in --surface, 1 px più piccolo, che copre il filetto della scheda. */
	.arrow {
		position: absolute;
		width: var(--space-3);
		height: var(--space-2);
		background: var(--border-strong);
		pointer-events: none;
	}
	.arrow::after {
		content: '';
		position: absolute;
		background: var(--surface);
	}
	.arrow[data-side='top'] {
		top: 100%;
		clip-path: polygon(0 0, 100% 0, 50% 100%);
	}
	.arrow[data-side='top']::after {
		inset: 0 1px 1px;
		clip-path: polygon(0 0, 100% 0, 50% 100%);
	}
	.arrow[data-side='bottom'] {
		bottom: 100%;
		clip-path: polygon(50% 0, 0 100%, 100% 100%);
	}
	.arrow[data-side='bottom']::after {
		inset: 1px 1px 0;
		clip-path: polygon(50% 0, 0 100%, 100% 100%);
	}
	.close {
		position: absolute;
		top: var(--space-1);
		right: var(--space-1);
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
	.back:focus-visible,
	h2:focus-visible {
		outline: 2px solid var(--focus);
		outline-offset: 2px;
	}
	.head {
		display: flex;
		gap: var(--space-3);
		align-items: flex-start;
		padding-right: var(--control);
	}
	.text {
		flex: 1;
		min-width: 0;
	}
	/* Testo in --text, solo l'icona nel colore della categoria */
	.kicker {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-1);
		margin: 0 0 var(--space-1);
		font-size: var(--text-sm);
		font-weight: var(--fw-strong);
		color: var(--text);
	}
	.kicker :global(svg) {
		flex: none;
		color: var(--ink);
	}
	h2 {
		margin: 0;
		font: var(--fw-strong) var(--text-md) / var(--lh-tight) var(--font-display);
		overflow-wrap: anywhere;
	}
	.title {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		overflow: hidden;
	}
	.list-title {
		padding-right: var(--control);
	}
	/* Il motivo di categoria è sempre sotto; la foto compare sopra quando è caricata. */
	.media {
		position: relative;
		flex: none;
		width: var(--space-7);
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--surface-2);
	}
	.media img {
		position: absolute;
		inset: 0;
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
		opacity: 0;
		transition: opacity var(--dur);
	}
	.media img.loaded {
		opacity: 1;
	}
	.facts {
		display: grid;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
		font-size: var(--text-md);
		color: var(--text);
	}
	.facts li {
		display: flex;
		align-items: flex-start;
		gap: var(--space-1);
	}
	.facts li.muted {
		color: var(--muted);
	}
	.facts :global(svg) {
		flex: none;
		margin-top: 2px;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin-top: var(--space-1);
	}
	.back {
		justify-self: start;
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		min-height: var(--control-sm);
		padding: 0;
		border: 0;
		background: none;
		color: var(--accent-hover);
		font: inherit;
		font-size: var(--text-sm);
		cursor: pointer;
	}
	.back:hover {
		text-decoration: underline;
	}
	.pick {
		display: grid;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.pick li + li {
		border-top: 1px solid var(--border);
	}
	.pick button {
		display: grid;
		gap: 2px;
		width: 100%;
		min-height: var(--control);
		padding: var(--space-2) var(--space-1);
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		text-align: left;
		cursor: pointer;
	}
	.pick button:hover,
	.pick button:focus-visible {
		background: var(--surface-2);
	}
	/* Focus dentro la riga: la lista scorre e un contorno esterno verrebbe ritagliato. */
	.pick button:focus-visible {
		outline: 2px solid var(--focus);
		outline-offset: calc(var(--space-1) * -1);
	}
	.t {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		overflow: hidden;
		font-size: var(--text-md);
		font-weight: var(--fw-strong);
		overflow-wrap: anywhere;
	}
	.w,
	.more {
		font-size: var(--text-sm);
		color: var(--muted);
	}
	.more {
		margin: 0;
	}
</style>
