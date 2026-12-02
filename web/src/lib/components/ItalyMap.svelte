<script lang="ts">
	import ArrowLeft from '@lucide/svelte/icons/arrow-left';
	import { onMount, untrack } from 'svelte';
	import { BUBBLE_CLUSTER, BUBBLE_COMUNE, BUBBLE_RING_ABOVE, bubbleSize, bubbleZ } from '$lib/bubbleSize';
	import { clusterPoints } from '$lib/cluster';
	import { fmtNum } from '$lib/format';
	import type { ChosenPlace } from '$lib/geo';
	import { baseMap, loadLeaflet, type Leaflet } from '$lib/leaflet';
	import { motionMs } from '$lib/motion';
	import { comunePlace, REGION_RADIUS_KM, regionPlace, type CoverageRegion } from '$lib/places';

	// Mappa per scegliere il luogo (da 1024 px): bolle per regione col numero di eventi, poi le bolle dei suoi comuni.
	// Usa solo i dati di copertura già in cache (/api/places): nessuna lettura in più. Non chiede la posizione.
	let {
		regions,
		region = null,
		onpick
	}: {
		regions: CoverageRegion[];
		/** Pagina di una regione: la mappa parte e resta sui suoi comuni. */
		region?: CoverageRegion | null;
		onpick: (place: ChosenPlace, opts?: { radiusKm?: number }) => void;
	} = $props();

	const CELL = 48;
	const ITALY: [[number, number], [number, number]] = [
		[36.4, 6.6],
		[47.2, 18.7]
	];
	const eventsOf = (r: CoverageRegion) => r.comuni.reduce((n, c) => n + c.events, 0);
	const count = (n: number) => (n === 1 ? '1 evento' : `${fmtNum(n)} eventi`);

	let el: HTMLDivElement;
	let L: Leaflet | null = $state.raw(null);
	let map: import('leaflet').Map | null = null;
	let layer: import('leaflet').LayerGroup | null = null;
	let failed = $state(false);
	let current = $state.raw<CoverageRegion | null>(untrack(() => region));
	const pinned = $derived(!!region);

	onMount(() => {
		let cancelled = false;
		loadLeaflet()
			.then((lib) => {
				if (cancelled) return;
				map = baseMap(lib, el);
				map.attributionControl.setPosition('topright');
				map.fitBounds(ITALY, { animate: false });
				map.on('zoomend', () => map && current && draw());
				layer = lib.layerGroup().addTo(map);
				L = lib;
			})
			.catch(() => (failed = true));
		return () => {
			cancelled = true;
			const m = map;
			map = null;
			layer = null;
			if (!m) return;
			m.stop();
			m.off();
			// shortcut: come in EventsMap, Leaflet 1.9 chiude lo zoom animato con un timeout che remove() non annulla.
			setTimeout(() => m.remove(), 300);
		};
	});

	/** Una bolla con il numero di eventi; il marker di Leaflet è già un pulsante con tabindex (l'etichetta si imposta dopo l'aggiunta). */
	function addBubble(lib: Leaflet, at: [number, number], n: number, size: number, label: string, onclick: () => void) {
		if (!layer) return;
		const b = document.createElement('span');
		b.className = 'it-bubble';
		b.textContent = fmtNum(n);
		if (size > BUBBLE_RING_ABOVE) b.classList.add('big');
		const marker = lib
			.marker(at, {
				icon: lib.divIcon({ className: 'ev-marker-wrap', html: b, iconSize: [size, size], iconAnchor: [size / 2, size / 2] }),
				title: label,
				// le piccole sopra le grandi: il numero di una bolla non viene mai coperto da una vicina più grande
				zIndexOffset: bubbleZ(size)
			})
			.on('click', onclick)
			.addTo(layer);
		const node = marker.getElement();
		node?.setAttribute('aria-label', label);
		// Leaflet dà ai marker tabindex e role=button ma non l'attivazione da tastiera: Invio e Spazio fanno ciò che fa il clic.
		node?.addEventListener('keydown', (e) => {
			if (e.key !== 'Enter' && e.key !== ' ') return;
			e.preventDefault();
			onclick();
		});
	}

	function draw() {
		if (!L || !map || !layer) return;
		const lib = L;
		const m = map;
		layer.clearLayers();
		if (!current) {
			for (const r of regions) {
				const n = eventsOf(r);
				if (!n || !r.comuni.length) continue;
				const lat = r.comuni.reduce((s, c) => s + c.lat, 0) / r.comuni.length;
				const lng = r.comuni.reduce((s, c) => s + c.lng, 0) / r.comuni.length;
				addBubble(lib, [lat, lng], n, bubbleSize(n), `${r.name}, ${count(n)}: mostra i comuni`, () => go(r));
			}
			return;
		}
		const reg = current;
		const zoom = m.getZoom();
		const withEvents = reg.comuni.filter((c) => c.events > 0);
		for (const c of clusterPoints(withEvents, (p) => m.project([p.lat, p.lng], zoom), CELL)) {
			if (c.items.length === 1) {
				const co = c.items[0];
				addBubble(lib, [co.lat, co.lng], co.events, BUBBLE_COMUNE, `${co.name}, ${count(co.events)}: vedi gli eventi`, () => onpick(comunePlace(co, reg)));
				continue;
			}
			const total = c.items.reduce((s, i) => s + i.events, 0);
			const bounds = lib.latLngBounds(c.items.map((i): [number, number] => [i.lat, i.lng]));
			addBubble(lib, [c.lat, c.lng], total, BUBBLE_CLUSTER, `${c.items.length} comuni, ${count(total)}: avvicina la mappa`, () =>
				m.fitBounds(bounds, { padding: [48, 48], maxZoom: 14 })
			);
		}
	}

	/** Si va su una regione (o si torna all'Italia): con movimento ridotto senza animazione, altrimenti volo di durata --dur-view. */
	function go(target: CoverageRegion | null) {
		current = target;
		if (!map || !L) return;
		const pts = target ? target.comuni.filter((c) => c.events > 0) : [];
		const bounds = pts.length ? L.latLngBounds(pts.map((c): [number, number] => [c.lat, c.lng])) : null;
		const ms = motionMs('--dur-view');
		if (bounds) {
			if (ms) map.flyToBounds(bounds, { padding: [48, 48], maxZoom: 11, duration: ms / 1000 });
			else map.fitBounds(bounds, { padding: [48, 48], maxZoom: 11, animate: false });
		} else if (ms) map.flyToBounds(ITALY, { duration: ms / 1000 });
		else map.fitBounds(ITALY, { animate: false });
		draw();
	}

	// Disegna al primo caricamento e quando arrivano i dati; con una regione fissata parte già su di lei.
	$effect(() => {
		void regions;
		void region;
		if (!L || !map) return;
		untrack(() => (region ? go(region) : draw()));
	});
</script>

<div class="wrap">
	<div bind:this={el} class="map" role="region" aria-label={current ? `Mappa dei comuni: ${current.name}` : 'Mappa dell’Italia: eventi per regione'}></div>
	{#if current}
		<div class="info" data-testid="italy-info">
			{#if !pinned}
				<button type="button" class="btn btn-sm" onclick={() => go(null)}><ArrowLeft size={16} aria-hidden="true" /> Tutta l’Italia</button>
			{/if}
			<p class="name"><strong>{current.name}</strong> · {count(eventsOf(current))}</p>
			<button type="button" class="btn btn-sm btn-primary" onclick={() => onpick(regionPlace(current!), { radiusKm: REGION_RADIUS_KM })}>Cerca in tutta la regione</button>
		</div>
	{/if}
	{#if !L && !failed}<div class="skeleton cover" aria-hidden="true"></div>{/if}
	{#if failed}<p class="cover fail">La mappa non si carica adesso. Scegli il luogo dal campo di ricerca.</p>{/if}
</div>

<style>
	.wrap {
		position: relative;
		height: 100%;
		min-height: calc(var(--space-7) * 5);
		border-radius: var(--radius);
		overflow: hidden;
		isolation: isolate;
		border: 1px solid var(--border);
		background: var(--surface-2);
	}
	.map {
		position: absolute;
		inset: 0;
	}
	.cover {
		position: absolute;
		inset: 0;
		margin: 0;
		border-radius: 0;
	}
	.fail {
		display: grid;
		place-items: center;
		padding: var(--space-4);
		text-align: center;
		color: var(--muted);
	}
	.info {
		position: absolute;
		z-index: var(--z-sheet);
		left: var(--space-3);
		bottom: var(--space-3);
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		max-width: calc(100% - var(--space-3) * 2);
		padding: var(--space-2) var(--space-3);
		border: 1px solid var(--border);
		border-radius: var(--radius);
		background: var(--surface);
		box-shadow: var(--shadow-lift);
	}
	.name {
		margin: 0;
	}
	.wrap :global(.ev-marker-wrap) {
		background: none;
		border: none;
	}
	.wrap :global(.it-bubble) {
		display: grid;
		place-items: center;
		width: 100%;
		height: 100%;
		box-sizing: border-box;
		/* Stessa grammatica dei cluster di EventsMap: disco neutro con anello d'accento (≥ 3:1 sulla mappa) */
		border: 2px solid var(--accent);
		border-radius: var(--radius-full);
		background: var(--surface);
		color: var(--text);
		font: var(--fw-strong) var(--text-md) var(--font-body);
		font-variant-numeric: tabular-nums;
		box-shadow: var(--shadow-card);
	}
	/* Bolle grandi (regioni con molti eventi): anello più spesso, per restare leggibile sul disco ampio */
	.wrap :global(.it-bubble.big) {
		border-width: calc(var(--space-1) * 0.75);	}
	.wrap :global(.ev-marker-wrap:hover .it-bubble) {
		box-shadow: var(--shadow-lift);
	}
	.wrap :global(.ev-marker-wrap:focus-visible) {
		outline: none;
	}
	.wrap :global(.ev-marker-wrap:focus-visible .it-bubble) {
		outline: 2px solid var(--focus);
		outline-offset: 2px;
	}
</style>
