<script lang="ts">
	import Calendar from '@lucide/svelte/icons/calendar';
	import Map from '@lucide/svelte/icons/map';
	import { onMount, setContext, untrack } from 'svelte';
	import { replaceState } from '$app/navigation';
	import { page } from '$app/state';
	import EventList from '$lib/components/EventList.svelte';
	import EventsMap from '$lib/components/EventsMap.svelte';
	import SocialReportRow from '$lib/components/SocialReportRow.svelte';
	import FilterBar from '$lib/components/FilterBar.svelte';
	import Seo from '$lib/components/Seo.svelte';
	import { siteUrl } from '$lib/config';
	import type { Event } from '$lib/event';
	import type { ChosenPlace } from '$lib/geo';
	import { KEYS, readJson } from '$lib/storage';
	import { EMPTY_FILTER, applyFilter, filterFromParams, filterToParams, groupingFor, type Filter } from '$lib/filters';
	import { openEvent, PANEL_CONTEXT } from '$lib/eventPanel';
	import { fmtNum } from '$lib/format';
	import { sections } from '$lib/sections';

	/** Card per pagina: lo stesso numero del server (routes/citta/[slug]/+page.server.ts). */
	const PAGE_SIZE = 24;

	let { data } = $props();
	setContext(PANEL_CONTEXT, true); // le card aprono la scheda sovrapposta
	let now = $state(Date.now());
	let mounted = $state(false);
	/** Da 1024 px la mappa sta accanto alla lista (Leaflet si carica solo da qui in su). */
	let wide = $state(false);
	// Il luogo scelto sta solo nel browser: la distanza si calcola qui, non sul server (stessa lettura della scheda evento).
	let origin = $state<ChosenPlace | null>(null);
	onMount(() => {
		now = Date.now();
		mounted = true;
		const mq = matchMedia('(min-width: 1024px)');
		wide = mq.matches;
		mq.onchange = (e) => (wide = e.matches);
		const saved = readJson<ChosenPlace | null>(KEYS.place, null);
		if (saved && Number.isFinite(saved.lat) && Number.isFinite(saved.lng)) origin = saved;
	});
	const name = $derived(data.cityAlt ? `${data.city} / ${data.cityAlt}` : data.city);
	const where = $derived(data.province ? `${name} (${data.province})` : name);
	// Stessi filtri della home (data, gratis, bambini, categoria) nell'URL; il raggio qui non c'è: il luogo è la città.
	let filter = $state<Filter>(filterFromParams(page.url.searchParams));
	const query = $derived(filterToParams(filter).toString());
	// Feed iCal della città: webcal:// apre l'abbonamento nell'app calendario, https scarica il file.
	const feedPath = $derived(`/citta/${data.slug}/calendario.ics`);
	const feedSubscribe = $derived(siteUrl().replace(/^https?:/, 'webcal:') + feedPath);

	// Città grande: l'HTML ha una pagina di card (?pagina=N, già filtrata dal server). La lista completa si scarica da
	// /api/citta/<slug> solo se serve (Mostra altri, cambio di filtro): finché non c'è si mostra la pagina del server.
	let full = $state<Event[] | null>(null);
	let loadingAll = $state(false);
	let loadError = $state('');
	let touched = $state(false); // filtri cambiati nel browser: si riparte dall'inizio della lista filtrata
	let extra = $state(0); // card aggiunte con «Mostra altri»
	$effect(() => {
		void data.slug;
		untrack(() => (full = null)); // un'altra città: la lista scaricata non vale più
	});
	$effect(() => {
		void data;
		untrack(() => {
			extra = 0;
			touched = false;
		});
	});
	const source = $derived<Event[] | null>(data.all ? data.events : full);
	const partial = $derived(!data.all && !touched && full === null);
	const grouping = $derived(groupingFor(filter, now));
	const flat = $derived(source ? sections(applyFilter(source, filter, now, null), now, grouping) : []);
	const flatEvents = $derived(flat.flatMap((g) => g.events));
	const base = $derived(touched ? 0 : (data.pagina - 1) * PAGE_SIZE);
	const end = $derived(base + PAGE_SIZE + extra);
	const visible = $derived<Event[]>(data.all ? flat.flatMap((g) => g.events) : partial ? data.events : flatEvents.slice(base, end));
	const totalFiltered = $derived(data.all ? visible.length : partial ? data.total : flatEvents.length);
	const counts = $derived(data.all ? null : partial ? data.sectionCounts : Object.fromEntries(flat.map((g) => [g.key, g.events.length])));
	const remaining = $derived(data.all ? 0 : totalFiltered - (partial ? data.pagina * PAGE_SIZE : end));
	const waiting = $derived(!data.all && !source && touched); // filtro cambiato, lista completa in arrivo
	const total = $derived(data.all ? data.events.filter((e) => e.endTime >= now).length : data.liveCount);

	// Mappa della città: i pin degli eventi mostrati; senza cerchio, la vista si adatta ai pin.
	const mapCenter = $derived(
		visible.length
			? { lat: visible.reduce((n, e) => n + e.lat, 0) / visible.length, lng: visible.reduce((n, e) => n + e.lng, 0) / visible.length }
			: { lat: 42.5, lng: 12.5 }
	);
	let hovered = $state<string | null>(null);
	const highlighted = $derived(hovered ?? page.state.event?.id ?? null);

	async function ensureAll() {
		if (full || loadingAll) return;
		loadingAll = true;
		loadError = '';
		try {
			// `v`: la versione dei dati con cui il server ha disegnato la pagina. Stesso URL → stessa lista nella cache del bordo e del browser.
			const v = data.version ? `?v=${encodeURIComponent(data.version)}` : '';
			const res = await fetch(`/api/citta/${data.slug}${v}`);
			if (!res.ok) throw new Error(String(res.status));
			full = await res.json();
		} catch {
			loadError = 'Non riesco a caricare gli altri eventi. Riprova.';
		} finally {
			loadingAll = false;
		}
	}
	async function more() {
		await ensureAll();
		if (full) extra += PAGE_SIZE;
	}
	function setFilter(f: Filter) {
		filter = f;
		touched = true;
		extra = 0;
		const q = filterToParams(f).toString();
		replaceState(q ? `?${q}` : page.url.pathname, page.state);
		if (!data.all) ensureAll();
	}
	const pageHref = (n: number) => {
		const q = [query, n > 1 ? `pagina=${n}` : ''].filter(Boolean).join('&');
		return `${page.url.pathname}${q ? `?${q}` : ''}`;
	};
</script>

<Seo
	title={data.pagina > 1 ? `Eventi a ${name} · pagina ${data.pagina}` : `Eventi a ${name}`}
	description={`${fmtNum(data.liveCount)} eventi in programma a ${where}${data.region ? `, ${data.region}` : ''}: concerti, sagre, mostre, mercatini e attività per bambini.`}
	path={data.pagina > 1 ? `${page.url.pathname}?pagina=${data.pagina}` : page.url.pathname}
/>

<div class="container narrow wide city">
	<nav class="crumbs" aria-label="Percorso">
		<a href="/">Eventi Vicini</a> <span aria-hidden="true">›</span>
		{#if data.regionSlug}<a href={`/regione/${data.regionSlug}`}>{data.region}</a> <span aria-hidden="true">›</span>
		{:else if data.region}<span>{data.region}</span> <span aria-hidden="true">›</span>{/if}
		<span aria-current="page">{name}</span>
	</nav>
	<h1>Eventi a {name}</h1>
	<p class="muted lead">
		{totalFiltered === 1 ? 'Un evento in programma' : `${fmtNum(totalFiltered)} eventi in programma`}{total !== totalFiltered ? ` (di ${fmtNum(total)})` : ''} a {where}.{#if data.capped}
		Qui mostriamo i primi {fmtNum(total)}: <a href={`/?luogo=${data.slug}`}>vedili tutti nella ricerca</a>.{/if}
	</p>
	<p class="map-link"><a class="btn btn-sm" href={`/?luogo=${data.slug}&vista=mappa${query ? `&${query}` : ''}`}><Map size={16} aria-hidden="true" /> Vedi sulla mappa</a></p>
	{#if data.feed}
		<div class="feed">
			<p class="feed-links">
				<a class="btn btn-sm" href={feedSubscribe}><Calendar size={16} aria-hidden="true" /> Aggiungi al tuo calendario</a>
				<a class="feed-file" href={feedPath} download>Scarica il file .ics</a>
			</p>
			<p class="muted feed-note">Fino a 60 giorni, solo eventi che possiamo ridistribuire. I filtri non si applicano.</p>
		</div>
	{/if}
	<FilterBar {filter} onchange={setFilter} showRadius={false} />
	<div class="cols">
	<div class="col-list">
	<EventList events={visible} {now} {counts} {origin} {grouping} loading={waiting} {highlighted} onhover={(id) => (hovered = id)}>
		{#snippet inline()}<SocialReportRow />{/snippet}
		{#snippet empty()}
			{#if total > 0}
				<h2>Niente con questi filtri</h2>
				<p class="muted">A {data.city} ci sono {fmtNum(total)} eventi: prova a togliere qualche filtro.</p>
				<button class="btn" onclick={() => setFilter(EMPTY_FILTER)}>Azzera i filtri</button>
			{:else}
				<h2>Per ora niente in programma</h2>
				<p class="muted">Conosci un evento a {data.city}? <a href="/proponi?da=social">Segnalalo</a>.</p>
			{/if}
		{/snippet}
	</EventList>
	{#if data.pages > 1 && !data.all}
		{#if mounted}
			{#if remaining > 0}
				<p class="more">
					<button type="button" class="btn" onclick={more} disabled={loadingAll}>{loadingAll ? 'Carico…' : `Mostra altri (${fmtNum(Math.min(PAGE_SIZE, remaining))} di ${fmtNum(remaining)})`}</button>
				</p>
			{/if}
			{#if loadError}<p class="more" role="status">{loadError}</p>{/if}
		{:else}
			<nav class="pager" aria-label="Pagine degli eventi">
				{#if data.pagina > 1}<a href={pageHref(data.pagina - 1)} rel="prev">Pagina precedente</a>{/if}
				<span aria-current="page">Pagina {data.pagina} di {data.pages}</span>
				{#if data.pagina < data.pages}<a href={pageHref(data.pagina + 1)} rel="next">Pagina successiva</a>{/if}
			</nav>
		{/if}
	{/if}
	</div>
	{#if wide}
		<div class="col-map">
			<EventsMap
				events={visible}
				center={mapCenter}
				radiusKm={0}
				showRadius={false}
				{highlighted}
				onhover={(id) => (hovered = id)}
				onopen={(id) => {
					const ev = visible.find((x) => x.id === id);
					if (ev) openEvent(ev, id);
				}}
			/>
		</div>
	{/if}
	</div>
</div>

<style>
	/* Da 1024 px: lista in colonna stretta e mappa fissa accanto, come nella home */
	@media (min-width: 1024px) {
		.cols {
			display: grid;
			grid-template-columns: var(--w-list) minmax(0, 1fr);
			gap: var(--space-4);
			align-items: start;
		}
		.col-map {
			position: sticky;
			top: calc(var(--header-h) + var(--space-3));
			height: calc(100dvh - var(--header-h) - var(--space-5));
		}
	}
	.crumbs {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		padding: var(--space-4) 0 var(--space-2);
		font-size: var(--text-sm);
		color: var(--muted);
	}
	.lead {
		font-size: var(--text-md);
		margin-bottom: var(--space-3);
	}
	.map-link {
		margin: 0 0 var(--space-3);
	}
	.feed {
		margin: 0 0 var(--space-3);
	}
	.feed-links {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-3);
		margin: 0;
	}
	.feed-file {
		display: inline-flex;
		align-items: center;
		min-height: var(--control-sm);
		font-size: var(--text-sm);
	}
	.feed-note {
		margin: var(--space-1) 0 0;
		font-size: var(--text-sm);
	}
	.more {
		margin: var(--space-4) 0 0;
		text-align: center;
		color: var(--muted);
	}
	.pager {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: var(--space-4);
		margin: var(--space-5) 0 0;
	}
</style>
