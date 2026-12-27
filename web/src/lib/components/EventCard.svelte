<script lang="ts">
	import Baby from '@lucide/svelte/icons/baby';
	import Ban from '@lucide/svelte/icons/ban';
	import ChevronDown from '@lucide/svelte/icons/chevron-down';
	import Clock from '@lucide/svelte/icons/clock';
	import MapPin from '@lucide/svelte/icons/map-pin';
	import Ticket from '@lucide/svelte/icons/ticket';
	import { getContext } from 'svelte';
	import { CATEGORY_ICONS } from '$lib/categoryIcons';
	import { allDay, formatTime, romeParts, sentence, shortDate, shortDay } from '$lib/dates';
	import { CATEGORIES, eventPath, isForKids, isCancelled, isFree, PRICE_TYPES, runningLabel, type Event } from '$lib/event';
	import { isPlainClick, openEvent, PANEL_CONTEXT } from '$lib/eventPanel';
	import { fmtNum } from '$lib/format';
	import { distanceKm, hasCoords, type LatLng } from '$lib/geo';
	import { imageFallback } from '$lib/imageFallback';
	import { imageSources } from '$lib/images';
	import CategoryArt from './CategoryArt.svelte';
	import FavoriteButton from './FavoriteButton.svelte';

	let {
		event,
		dates,
		origin = null,
		now,
		highlighted = false,
		compact = false,
		from = 0,
		eager = false,
		high = false,
		onhover
	}: {
		event: Event;
		/** Serie di date (lib/series.ts): tutte, `event` compreso. Le altre stanno in un elenco che si apre. */
		dates?: Event[];
		origin?: LatLng | null;
		now: number;
		highlighted?: boolean;
		/** Mostre e rassegne lunghe: una riga più bassa, senza data grande né immagine. */
		compact?: boolean;
		/** Inizio dell'intervallo scelto con un filtro di date: un evento già iniziato mostra quel giorno nel riquadro data, non oggi. */
		from?: number;
		/** Card sopra la piega: l'immagine si scarica subito invece di aspettare il lazy-loading. Tutte le altre restano lazy. */
		eager?: boolean;
		/** Solo la prima immagine sopra la piega: priorità alta di rete (`fetchpriority`). */
		high?: boolean;
		onhover?: (id: string | null) => void;
	} = $props();

	// Dove c'è la scheda sovrapposta (home, città, regione) il clic la apre sul posto; altrove il collegamento naviga.
	const overlay = getContext<boolean | undefined>(PANEL_CONTEXT);
	function open(e: MouseEvent, target: Event = event) {
		if (!overlay || !isPlainClick(e)) return;
		e.preventDefault();
		openEvent(target);
	}

	const MONTHS = ['gen', 'feb', 'mar', 'apr', 'mag', 'giu', 'lug', 'ago', 'set', 'ott', 'nov', 'dic'];
	const WEEKDAYS = ['dom', 'lun', 'mar', 'mer', 'gio', 'ven', 'sab'];
	// La data del riquadro è quella di oggi per gli eventi già iniziati (o l'inizio dell'intervallo scelto, se è dopo oggi).
	const start = $derived(romeParts(Math.max(event.startTime, Math.min(Math.max(now, from), event.endTime))));
	const running = $derived(runningLabel(event));
	const km = $derived(origin && hasCoords(event) ? distanceKm(origin, event) : null);
	const CategoryIcon = $derived(CATEGORY_ICONS[event.category]);
	function when(e: Event) {
		const ongoing = e.startTime < now && e.endTime > now;
		if (runningLabel(e) || (ongoing && shortDate(e.startTime) !== shortDate(now))) return `Fino al ${shortDate(e.endTime)}`;
		const time = allDay(e.startTime, e.endTime) ? 'Tutto il giorno' : `${ongoing ? 'dalle ' : ''}${formatTime(e.startTime)}`;
		return `${ongoing ? 'Oggi' : sentence(shortDay(e.startTime, now))} · ${time}`;
	}
	// Senza nome del luogo l'indirizzo grezzo («Via …, CAP città») è lungo e poco utile in una card: meglio la località.
	const place = $derived(event.venueName || event.locality || event.address);
	const img = $derived(event.imageUrl ? imageSources(event.imageUrl, 'thumb', { mini: event.imageMiniUrl, preview: event.imagePreviewUrl }) : null);
	let broken = $state(false);
</script>

<article
	class="ev card"
	class:highlighted
	class:compact
	class:series={!!dates}
	data-cat={event.category}
	data-ev-id={event.id}
	onmouseenter={() => onhover?.(event.id)}
	onmouseleave={() => onhover?.(null)}
	onfocusin={() => onhover?.(event.id)}
	onfocusout={() => onhover?.(null)}
>
	<div class="stub" aria-hidden="true">
		{#if compact}
			<CategoryIcon size={20} />
		{:else}
			<span class="wd">{WEEKDAYS[start.weekday]}</span>
			<span class="d">{start.day}</span>
			<span class="m">{MONTHS[start.month - 1]}</span>
		{/if}
	</div>
	<div class="body">
		<p class="kicker"><CategoryIcon size={16} aria-hidden="true" />{CATEGORIES[event.category]}{#if running === 'Mostra'}<span> · Mostra</span>{/if}{#if isCancelled(event)}<span class="tag-cancelled"><Ban size={16} aria-hidden="true" />Annullato</span>{/if}</p>
		<h3><a href={eventPath(event)} class="stretched" data-sveltekit-preload-data={overlay ? 'off' : undefined} onclick={open}>{event.title}</a></h3>
		<ul class="facts">
			<li><Clock size={16} aria-hidden="true" /><span>{when(event)}</span></li>
			<li>
				<MapPin size={16} aria-hidden="true" />
				<span>
					{#if event.approxLocation}
						{event.venueName ? `${event.venueName} · ` : ''}<span class="approx">Luogo da confermare</span>{#if event.city}, {event.city}{/if}
					{:else}
						{place}{#if event.city && !place.includes(event.city)}, {event.city}{/if}
					{/if}
					{#if km != null}<span class="km"> · {km < 1 ? '< 1' : fmtNum(Math.round(km))} km</span>{/if}
				</span>
			</li>
			<li class:free={isFree(event)} class:muted={event.priceType === 'unknown'}><Ticket size={16} aria-hidden="true" /><span>{PRICE_TYPES[event.priceType]}</span></li>
			{#if isForKids(event) && event.category !== 'kids'}
				<li><Baby size={16} aria-hidden="true" /><span>Per bambini</span></li>
			{/if}
		</ul>
	</div>
	<div class="side">
		{#if !compact}
			<div class="media">
				{#if img && !broken}
					<img
						src={img.src}
						srcset={img.srcset}
						sizes={img.sizes}
						alt=""
						loading={eager ? 'eager' : 'lazy'}
						fetchpriority={high ? 'high' : undefined}
						decoding="async"
						width="96"
						height="96"
						referrerpolicy="no-referrer"
						{@attach imageFallback(img.original, () => (broken = true))}
					/>
				{:else}
					<CategoryArt category={event.category} />
				{/if}
			</div>
		{/if}
		<div class="fav"><FavoriteButton id={event.id} title={event.title} /></div>
	</div>
	{#if dates}
		<details class="dates">
			<!-- Il nome dice di quale spettacolo (e dove) e vale sia a elenco chiuso sia aperto. -->
			<summary>
				{dates.length} date · le altre {dates.length - 1} <span class="visually-hidden">di {event.title}, {event.venueName}, {event.city}</span>
				<ChevronDown size={16} aria-hidden="true" />
			</summary>
			<ul>
				{#each dates.slice(1) as d (d.id)}
					<li data-ev-id={d.id}>
						<a href={eventPath(d)} data-sveltekit-preload-data={overlay ? 'off' : undefined} onclick={(e) => open(e, d)}>{when(d)}<span class="visually-hidden">, {d.title}</span></a>
						{#if d.priceType !== event.priceType}<span class="price" class:free={isFree(d)}>{PRICE_TYPES[d.priceType]}</span>{/if}
						<FavoriteButton id={d.id} title={`${d.title}, ${when(d)}`} />
					</li>
				{/each}
			</ul>
		</details>
	{/if}
</article>

<style>
	.ev {
		position: relative;
		display: grid;
		grid-template-columns: auto 1fr auto;
		column-gap: var(--space-3);
		transition:
			border-color var(--dur),
			box-shadow var(--dur) var(--ease),
			transform var(--dur) var(--ease);
	}
	.ev:hover {
		border-color: var(--accent-border);
		box-shadow: var(--shadow-lift);
		transform: translateY(var(--lift));
	}
	.ev:active {
		box-shadow: var(--shadow-card);
		transform: none;
	}
	.highlighted {
		border-color: var(--accent);
		box-shadow: var(--shadow-lift);
	}
	.ev:focus-within {
		border-color: var(--accent);
	}
	/* Il tagliando: la data sta a sinistra su fondo di categoria, separata da uno strappo tratteggiato. */
	.stub {
		display: grid;
		align-content: center;
		justify-items: center;
		gap: var(--space-1);
		width: var(--space-7);
		padding: var(--space-3) var(--space-2);
		border-radius: var(--radius) 0 0 var(--radius);
		border-right: 1px dashed var(--ink);
		background: var(--tint);
		color: var(--ink);
		text-align: center;
		line-height: 1;
	}
	.wd,
	.m {
		font-size: var(--text-xs);
		color: var(--muted);
	}
	.d {
		font: var(--fw-strong) var(--text-2xl) / 1 var(--font-display);
		color: var(--text);
	}
	.compact .stub {
		width: var(--space-6);
	}
	.body {
		min-width: 0;
		padding: var(--space-3) 0;
	}
	.kicker {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-1);
		margin: 0 0 var(--space-1);
		font-size: var(--text-sm);
		font-weight: var(--fw-strong);
		color: var(--ink);
	}
	h3 {
		margin: 0 0 var(--space-2);
		font-size: var(--text-md);
		overflow-wrap: anywhere;
		/* titoli lunghi: al massimo 3 righe, il titolo intero resta nel dettaglio */
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		overflow: hidden;
	}
	@media (min-width: 520px) {
		h3 {
			font-size: var(--text-lg);
		}
		.compact h3 {
			font-size: var(--text-md);
		}
	}
	h3 a {
		color: var(--text);
		text-decoration: none;
	}
	/* Tutta la card è cliccabile, ma resta un solo link per lo screen reader. */
	.stretched::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: var(--radius);
	}
	.stretched:focus-visible {
		outline: none;
	}
	.stretched:focus-visible::after {
		outline: 2px solid var(--focus);
		outline-offset: 2px;
	}
	.facts {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1) var(--space-3);
		margin: 0;
		padding: 0;
		list-style: none;
		font-size: var(--text-sm);
		color: var(--muted);
	}
	.facts li {
		display: flex;
		align-items: flex-start;
		gap: var(--space-1);
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.facts :global(svg) {
		flex: none;
		margin-top: 2px;
	}
	.free {
		color: var(--accent-hover);
		font-weight: var(--fw-strong);
	}
	.km {
		white-space: nowrap;
		font-variant-numeric: tabular-nums;
	}
	.side {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--space-1);
		padding: var(--space-3) var(--space-3) var(--space-1) 0;
	}
	.media {
		width: var(--space-7);
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background: var(--surface-2);
	}
	.media img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.fav {
		position: relative;
		z-index: 1;
	}
	@media (min-width: 520px) {
		.media {
			width: calc(var(--space-7) * 1.5);
		}
	}
	/* Serie di date: una riga a tutta larghezza sotto la card, sopra il collegamento esteso */
	.series .stub {
		border-bottom-left-radius: 0;
	}
	.dates {
		grid-column: 1 / -1;
		position: relative;
		z-index: 1;
		border-top: 1px solid var(--border);
		font-size: var(--text-sm);
	}
	summary {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-1);
		min-height: var(--control);
		padding: 0 var(--space-3);
		color: var(--accent-hover);
		font-weight: var(--fw-strong);
		list-style: none;
		cursor: pointer;
	}
	summary::-webkit-details-marker {
		display: none;
	}
	summary:focus-visible,
	.dates a:focus-visible {
		outline: 2px solid var(--focus);
		outline-offset: calc(var(--space-1) * -1);
	}
	.dates[open] summary :global(svg) {
		transform: rotate(180deg);
	}
	.dates ul {
		margin: 0;
		padding: 0 var(--space-3) var(--space-2);
		list-style: none;
	}
	.dates li {
		display: grid;
		/* il prezzo c'è solo se diverso da quello della card: il preferito resta comunque in fondo */
		grid-template-columns: 1fr;
		grid-auto-flow: column;
		align-items: center;
		gap: var(--space-2);
		border-top: 1px dashed var(--border);
	}
	.dates a {
		display: flex;
		align-items: center;
		min-height: var(--control);
		color: var(--text);
		font-variant-numeric: tabular-nums;
	}
	.price {
		color: var(--muted);
	}
	.price.free {
		color: var(--accent-hover);
	}
	@media (prefers-reduced-motion: reduce) {
		.ev:hover {
			transform: none;
		}
	}
</style>
