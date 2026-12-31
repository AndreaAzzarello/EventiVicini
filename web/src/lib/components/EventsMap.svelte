<script lang="ts">
	import Ban from '@lucide/svelte/icons/ban';
	import { mount, onMount, tick, unmount, untrack } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import { CATEGORY_ICONS } from '$lib/categoryIcons';
	import { clusterPoints } from '$lib/cluster';
	import { isCancelled, type Event } from '$lib/event';
	import { formatWhen } from '$lib/dates';
	import { fmtNum } from '$lib/format';
	import { hasCoords, type LatLng } from '$lib/geo';
	import { baseMap, cssVar, loadLeaflet, type Leaflet } from '$lib/leaflet';
	import { panNeeded, placePopover, zoomArea, zoomTarget, type Placement, type Reach, type Rect, type Size } from '$lib/mapPopover';
	import { motionMs, WIDE } from '$lib/motion';
	import { expandSeries, groupSeries } from '$lib/series';
	import MapSheet from './MapSheet.svelte';

	let {
		events,
		center,
		radiusKm,
		highlighted = null,
		onhover,
		onselect,
		onlist,
		onopen,
		showRadius = true
	}: {
		events: Event[];
		center: LatLng;
		radiusKm: number;
		highlighted?: string | null;
		onhover?: (id: string | null) => void;
		/** Evento aperto nell'anteprima (null: nessuno, o l'elenco di un gruppo). */
		onselect?: (id: string | null) => void;
		/** «Vedi nella lista»: il genitore porta alla card dell'evento. */
		onlist?: (id: string) => void;
		/** Apre l'evento nella scheda sovrapposta (genitore con shallow routing). Da 960 px un pin singolo la apre subito; sotto resta l'anteprima. */
		onopen?: (id: string) => void;
		/** false (pagina di una città): niente cerchio né punto di partenza, la vista si adatta ai pin; senza pin, `radiusKm` attorno a `center`. */
		showRadius?: boolean;
	} = $props();

	/** Lato della cella di raggruppamento, in pixel: poco più di un pin. */
	const CELL = 44;
	/** Da questo zoom i cluster non si aprono più zoomando: restano punti con lo stesso indirizzo, si elencano. */
	const STACK_ZOOM = 17;

	let el: HTMLDivElement;
	let L: Leaflet | null = $state.raw(null);
	let map: import('leaflet').Map | null = null;
	let layer: import('leaflet').LayerGroup | null = null;
	let markers: Record<string, import('leaflet').Marker> = {};
	let mounted: ReturnType<typeof mount>[] = [];
	let fitting = false;
	/** Mappa in trascinamento o zoom: la scheda non si anima. */
	let moving = false;
	let wrap: HTMLDivElement;
	let failed = $state(false);
	/** Vista corrente, esposta come data-* per i test E2E. */
	let view = $state<{ lat: number; lng: number; zoom: number } | null>(null);
	/** Punto geografico a cui è ancorata l'anteprima (pin o centro del cluster) con l'ingombro del suo marker. */
	type Anchor = { lat: number; lng: number } & Reach;
	/** Ingombro dei marker attorno all'ancora, in pixel: gli stessi valori di iconSize e iconAnchor sotto. */
	const PIN: Reach = { up: 39, down: 0, half: 16 };
	const CLUSTER: Reach = { up: 24, down: 24, half: 24 };
	/** Anteprima aperta: gli id del gruppo (un pin o più eventi nello stesso luogo), l'evento mostrato (se uno) e l'ancora. */
	let sel = $state<{ group: string[]; id: string | null; anchor: Anchor } | null>(null);
	/** L'elemento dell'anteprima (da MapSheet), per misurarlo. */
	let sheetEl = $state<HTMLElement>();
	/** Da 960 px l'anteprima è un popover ancorato; sotto, un pannello dal basso. */
	let wide = $state(false);
	/** Posizione del popover nel contenitore della mappa. */
	let pos = $state<(Placement & { maxWidth: number }) | null>(null);
	/** Zoom in corso: il popover si nasconde finché i marker non sono al loro posto. */
	let zooming = $state(false);
	/** Area sicura, dimensioni del popover e misure dai token: si rileggono quando serve, non a ogni frame di pan. */
	let safe: Rect = { left: 0, top: 0, right: 0, bottom: 0 };
	let size: Size = { w: 0, h: 0 };
	let gap = 0;
	let arrowInset = 0;
	/** Pan fatto da noi per portare dentro il popover: non deve chiuderlo. */
	let selfPan = false;
	const PENDING = { left: 0, top: 0, side: 'top' as const, arrowX: 0 };
	/** Evento da cui è partita l'apertura: a lui torna il focus alla chiusura. */
	let origin: string | null = null;
	const byId = $derived(new Map(events.map((e) => [e.id, e])));
	const groupEvents = $derived(sel ? sel.group.flatMap((id) => byId.get(id) ?? []) : []);
	const activeEvent = $derived(sel?.id ? (byId.get(sel.id) ?? null) : null);

	// Il contenitore della mappa è overflow:hidden ma resta scorrevole da codice (focus o scrollIntoView di qualcosa fuori area): la mappa si sposterebbe, tagliata a sinistra. Si rimette a zero.
	// Non verificato a runtime che sia questa la causa del taglio a sinistra: la scheda ora sta sempre dentro la mappa, questa è la rete di sicurezza.
	function resetScroll(e: { currentTarget: EventTarget | null }) {
		const node = e.currentTarget as HTMLElement;
		if (node.scrollLeft || node.scrollTop) {
			node.scrollLeft = 0;
			node.scrollTop = 0;
		}
	}

	onMount(() => {
		let cancelled = false;
		const mq = matchMedia(WIDE);
		wide = mq.matches;
		const onMq = () => {
			wide = mq.matches;
			// Scheda evento già aperta: nel layout largo il popover non ci sta accanto (come fa openFromSheet)
			if (wide && document.querySelector('[data-testid="event-panel"]')) close(false);
		};
		mq.addEventListener('change', onMq);
		wrap.addEventListener('scroll', resetScroll);
		el.addEventListener('scroll', resetScroll);
		loadLeaflet()
			.then((lib) => {
				if (cancelled) return;
				map = baseMap(lib, el);
				// In basso c'è l'anteprima: l'attribuzione OSM (obbligatoria) sale in alto a destra.
				map.attributionControl.setPosition('topright');
				map.on('click', () => close());
				map.on('movestart zoomstart', () => (moving = true));
				map.on('moveend zoomend', () => (moving = false));
				map.on('zoomstart', () => (zooming = true));
				// Guardie su `map`: un evento in coda dopo lo smontaggio non deve toccare una mappa già rimossa.
				map.on('moveend', () => {
					if (!map) return;
					const c = map.getCenter();
					view = { lat: c.lat, lng: c.lng, zoom: map.getZoom() };
				});
				// Cambiando zoom i pin vicini si fondono o si separano.
				map.on('zoomend', () => {
					if (map && !fitting) draw();
				});
				// Dopo draw (registrato prima): il popover segue l'ancora e riappare a zoom finito.
				map.on('zoomend', () => {
					zooming = false;
					place();
				});
				map.on('move', place);
				map.on('resize', () => {
					measure();
					place();
				});
				map.on('moveend', () => {
					if (selfPan) {
						selfPan = false;
						return;
					}
					// Dopo un pan dell'utente l'ancora può essere uscita dall'area sicura: la scheda non avrebbe più un marker a cui riferirsi.
					if (sel && wide && map && anchorOut()) close(false);
				});
				layer = lib.layerGroup().addTo(map);
				L = lib;
			})
			.catch(() => (failed = true));
		return () => {
			cancelled = true;
			mq.removeEventListener('change', onMq);
			wrap.removeEventListener('scroll', resetScroll);
			el.removeEventListener('scroll', resetScroll);
			mounted.forEach((m) => unmount(m));
			mounted = [];
			const m = map;
			map = null;
			layer = null;
			markers = {};
			if (!m) return;
			m.stop();
			m.off();
			// shortcut: Leaflet 1.9 chiude lo zoom animato con un setTimeout di 250 ms che remove() non annulla e che rompe su una mappa già rimossa (_leaflet_pos); si rimuove dopo. Da rivedere se Leaflet lo corregge.
			setTimeout(() => m.remove(), 300);
		};
	});

	function open(group: string[], id: string | null, anchor: Anchor | undefined = sel?.anchor) {
		if (!anchor) return;
		if (!sel) origin = group[0];
		selfPan = false;
		sel = { group, id, anchor };
		onselect?.(id);
		applyHighlight();
	}

	/** Da 960 px la scheda sta a fianco della mappa: un pin singolo la apre senza passare dall'anteprima. */
	function pin(e: Event) {
		if (onopen && wide) {
			if (sel) close();
			onopen(e.id);
		} else open([e.id], e.id, { lat: e.lat, lng: e.lng, ...PIN });
	}

	function pick(id: string | null) {
		if (sel) open(sel.group, id);
	}

	/** Chiude l'anteprima. Il focus torna al marker solo se era nella scheda (tasto, Esc, Chiudi); dopo un tocco sulla mappa o un pan resta dov'è (`refocus` false). */
	function close(refocus = true) {
		if (!sel) return;
		const back = origin;
		const active = document.activeElement;
		const inSheet = !!active && !!wrap.querySelector('[data-testid="map-sheet"]')?.contains(active);
		sel = null;
		selfPan = false;
		onselect?.(null);
		applyHighlight();
		if (refocus && inSheet && back) markers[back]?.getElement()?.focus({ preventScroll: true });
	}

	const tokenPx = (name: string) => parseFloat(cssVar(name)) || 0;

	/** Rilegge area sicura, misure dai token e dimensioni del popover. Vero se le dimensioni sono cambiate. */
	function measure() {
		if (!el) return false;
		const m = tokenPx('--space-3');
		gap = tokenPx('--space-2') + tokenPx('--space-1');
		arrowInset = tokenPx('--space-4');
		const base = el.getBoundingClientRect();
		const r: Rect = { left: m, top: m, right: el.clientWidth - m, bottom: el.clientHeight - m };
		// Controllo zoom (in alto a sinistra) e attribuzione (in alto a destra): la scheda sta sotto.
		for (const c of el.querySelectorAll('.leaflet-control-zoom, .leaflet-control-attribution')) {
			const b = c.getBoundingClientRect();
			if (b.width) r.top = Math.max(r.top, b.bottom - base.top + tokenPx('--space-2'));
		}
		// Scheda evento a destra (da 960 px): la scheda non va sotto il pannello.
		const panel = wide ? document.querySelector('[data-testid="event-panel"]') : null;
		if (panel) {
			const b = panel.getBoundingClientRect();
			const left = b.left - base.left - m;
			if (b.width && b.left < base.right && left > r.left) r.right = Math.min(r.right, left);
		}
		safe = r;
		const next = sheetEl ? { w: sheetEl.offsetWidth, h: sheetEl.offsetHeight } : size;
		const changed = next.w !== size.w || next.h !== size.h;
		size = next;
		return changed;
	}

	function anchorPoint() {
		const a = sel!.anchor;
		const p = map!.latLngToContainerPoint([a.lat, a.lng]);
		return { x: p.x, y: p.y };
	}

	/** Ancora fuori dall'area sicura (la stessa del popover). */
	function anchorOut() {
		const p = anchorPoint();
		return p.x < safe.left || p.x > safe.right || p.y < safe.top || p.y > safe.bottom;
	}

	/** Posiziona il popover sull'ancora corrente. */
	function place() {
		if (!map || !sel || !wide || !size.w) return;
		const p = placePopover({ point: anchorPoint(), size, safe, gap, reach: sel.anchor, arrowInset });
		const next = { left: Math.round(p.left), top: Math.round(p.top), side: p.side, arrowX: Math.round(p.arrowX), maxWidth: Math.round(safe.right - safe.left) };
		if (!pos || (Object.keys(next) as (keyof typeof next)[]).some((k) => pos![k] !== next[k])) pos = next;
	}

	/** Se marker e popover non entrano nell'area sicura, sposta la mappa del minimo (senza animazione con movimento ridotto). */
	function fit() {
		if (!map || !sel || !wide || !size.w) return;
		const d = panNeeded({ point: anchorPoint(), size, safe, gap, reach: sel.anchor, arrowInset });
		if (Math.abs(d.x) < 1 && Math.abs(d.y) < 1) return;
		const ms = motionMs('--dur-view');
		selfPan = true;
		map.panBy([-d.x, -d.y], { animate: ms > 0, duration: ms / 1000 });
	}

	// Il popover si misura, si posiziona e, se serve, porta il marker in vista: a ogni apertura, cambio di ancora o di dimensioni.
	$effect(() => {
		const s = sheetEl;
		void sel?.anchor;
		if (!s || !wide || !map) return;
		untrack(() => {
			measure();
			place();
			fit();
		});
		const ro = new ResizeObserver(() =>
			untrack(() => {
				if (!measure()) return;
				place();
				fit();
			})
		);
		ro.observe(s);
		return () => ro.disconnect();
	});

	/** «Apri scheda»: da 960 px chiude il popover (l'anello resta sul marker finché la scheda è aperta, via `highlighted`) e, se il pin finisce sotto il pannello, sposta la mappa. */
	async function openFromSheet(id: string) {
		const a = sel?.anchor;
		if (!wide || !a || !map) {
			onopen?.(id);
			return;
		}
		close(false);
		onopen?.(id);
		// Il pannello compare dopo l'aggiornamento della pagina: si aspetta che ci sia per misurarlo.
		for (let i = 0; i < 3 && !document.querySelector('[data-testid="event-panel"]'); i++) {
			await tick();
			if (!document.querySelector('[data-testid="event-panel"]')) await new Promise((r) => requestAnimationFrame(r));
		}
		if (!map) return;
		measure();
		const x = map.latLngToContainerPoint([a.lat, a.lng]).x;
		const limit = Math.max(safe.right - a.half, safe.left + a.half);
		if (x <= limit) return;
		const ms = motionMs('--dur-view');
		map.panBy([x - limit, 0], { animate: ms > 0, duration: ms / 1000 });
	}

	function zoomTo(e: Event) {
		if (!map) return;
		const m = map;
		const zoom = Math.min(19, Math.max(m.getZoom() + 2, 16));
		measure();
		const a: Anchor = sel?.anchor ?? { lat: e.lat, lng: e.lng, ...PIN };
		const { x: w, y: h } = m.getSize();
		// Il pin cade al centro di ciò che resta libero: sopra la scheda (popover sopra il marker) o sopra il pannello dal basso.
		const free = zoomArea({ safe, reach: a, size, mapH: h, gap, wide });
		// L'ancora segue l'evento a cui si avvicina la mappa (in un gruppo può non essere il centro del cluster).
		if (sel) sel = { ...sel, anchor: { ...sel.anchor, lat: e.lat, lng: e.lng } };
		const center = zoomTarget({
			latlng: [e.lat, e.lng],
			zoom,
			size: { w, h },
			safe: free,
			project: (ll, z) => {
				const p = m.project(ll, z);
				return { x: p.x, y: p.y };
			},
			unproject: (p, z) => {
				const ll = m.unproject([p.x, p.y], z);
				return [ll.lat, ll.lng];
			}
		});
		m.setView(center, zoom, { animate: false });
	}

	/** Leaflet dà ai marker tabindex e role=button ma non l'attivazione da tastiera: Invio e Spazio fanno ciò che fa il clic. */
	function activate(m: import('leaflet').Marker, fn: () => void) {
		m.getElement()?.addEventListener('keydown', (e) => {
			if (e.key !== 'Enter' && e.key !== ' ') return;
			e.preventDefault();
			fn();
		});
	}

	/** Etichetta accessibile del marker (Leaflet gli dà già tabindex e role=button). */
	function label(m: import('leaflet').Marker, text: string) {
		m.getElement()?.setAttribute('aria-label', text);
	}

	// Pin a goccia nel colore della categoria, con la sua icona: anche chi non distingue i colori la legge dall'icona.
	function pinIcon(lib: Leaflet, e: Event) {
		const pin = document.createElement('span');
		pin.className = 'ev-pin';
		pin.dataset.cat = e.category;
		const icon = document.createElement('span');
		icon.className = 'ev-pin-icon';
		pin.append(icon);
		// annullato: cambia la forma, non solo il colore (il titolo, in title e aria-label, lo dice già)
		mounted.push(mount(isCancelled(e) ? Ban : CATEGORY_ICONS[e.category], { target: icon, props: { size: 16, 'aria-hidden': 'true' } }));
		// la punta della goccia (angolo ruotato di 45°) sta a ~23 px sotto il centro del riquadro da 32
		return lib.divIcon({ className: 'ev-marker-wrap', html: pin, iconSize: [32, 32], iconAnchor: [PIN.half, PIN.up] });
	}

	function clusterIcon(lib: Leaflet, n: number) {
		const el = document.createElement('span');
		el.className = 'ev-cluster';
		el.textContent = fmtNum(n);
		return lib.divIcon({ className: 'ev-marker-wrap', html: el, iconSize: [48, 48], iconAnchor: [CLUSTER.half, CLUSTER.up] });
	}

	function applyHighlight() {
		// Un cluster è un solo marker per più eventi: le classi si decidono per marker, non per evento.
		const state = new SvelteMap<import('leaflet').Marker, { active: boolean; selected: boolean }>();
		for (const [id, m] of Object.entries(markers)) {
			const s = state.get(m) ?? { active: false, selected: false };
			s.active ||= id === highlighted;
			s.selected ||= !!sel && (sel.id ? id === sel.id : sel.group.includes(id));
			state.set(m, s);
		}
		for (const [m, s] of state) {
			m.getElement()?.classList.toggle('active', s.active);
			m.getElement()?.classList.toggle('selected', s.selected);
			m.setZIndexOffset(s.active ? 1000 : 0);
		}
	}

	/** Ridisegna cerchio, centro e marker (raggruppati allo zoom corrente). */
	function draw() {
		if (!L || !map || !layer) return;
		const lib = L;
		const m = map;
		layer.clearLayers();
		mounted.forEach((x) => unmount(x));
		mounted = [];
		markers = {};
		if (showRadius) lib.circle([center.lat, center.lng], {
			radius: radiusKm * 1000,
			color: cssVar('--accent'),
			weight: 2,
			opacity: 0.6,
			fill: false,
			interactive: false
		}).addTo(layer);
		if (showRadius) lib.circleMarker([center.lat, center.lng], {
			radius: 6,
			color: cssVar('--surface'),
			weight: 2,
			fillColor: cssVar('--text'),
			fillOpacity: 1,
			interactive: false
		}).addTo(layer);
		const zoom = m.getZoom();
		// Una serie di date è un punto solo (la sua prima data); i numeri contano sempre gli eventi.
		const { heads, dates } = groupSeries(events.filter(hasCoords));
		for (const c of clusterPoints(heads, (p) => m.project([p.lat, p.lng], zoom), CELL)) {
			const items = expandSeries(c.items, dates).sort((a, b) => a.startTime - b.startTime);
			const ids = items.map((i) => i.id);
			if (c.items.length === 1) {
				const e = c.items[0];
				const series = items.length > 1;
				// Il pin di una serie apre l'elenco delle date, anche da 960 px.
				const click = () => (series ? open(ids, null, { lat: e.lat, lng: e.lng, ...PIN }) : pin(e));
				const marker = lib
					.marker([e.lat, e.lng], { icon: pinIcon(lib, e), title: e.title })
					.on('click', click)
					.on('mouseover', () => onhover?.(e.id))
					.on('mouseout', () => onhover?.(null))
					.addTo(layer);
				label(marker, series ? `${e.title}, ${items.length} date: mostra elenco` : `${e.title}, ${formatWhen(e.startTime, e.endTime)}`);
				activate(marker, click);
				for (const id of ids) markers[id] = marker;
				continue;
			}
			const bounds = lib.latLngBounds(c.items.map((i): [number, number] => [i.lat, i.lng]));
			const samePlace = bounds.getNorthEast().equals(bounds.getSouthWest()) || zoom >= STACK_ZOOM;
			const openCluster = () => {
				if (samePlace) open(ids, null, { lat: c.lat, lng: c.lng, ...CLUSTER });
				else m.fitBounds(bounds, { padding: [48, 48], maxZoom: STACK_ZOOM });
			};
			const marker = lib
				.marker([c.lat, c.lng], { icon: clusterIcon(lib, items.length), title: `${items.length} eventi in quest'area` })
				.on('click', openCluster)
				.addTo(layer);
			activate(marker, openCluster);
			label(marker, `${items.length} eventi in quest'area: ${samePlace ? 'mostra elenco' : 'avvicina la mappa'}`);
			for (const id of ids) markers[id] = marker;
		}
		applyHighlight();
	}

	// Ridisegna quando cambiano eventi, centro o raggio.
	$effect(() => {
		if (!L || !map || !layer) return;
		const lib = L;
		const m = map;
		void [events, center, radiusKm, showRadius];
		// Tutto il resto è untracked: gli eventi di Leaflet (move, zoomend) scattano in modo sincrono e i loro handler leggono `sel`, `wide`, `pos`.
		// Se diventassero dipendenze, ogni apertura, zoom o chiusura dell'anteprima rifarebbe fitBounds (zoom perso) e draw (marker ricreati, focus perso).
		untrack(() => {
			// Senza animazione: Leaflet scarta un nuovo fitBounds mentre uno zoom è ancora in corso, e la mappa restava sulla vista vecchia.
			fitting = true;
			const points = showRadius ? [] : events.filter(hasCoords).map((e): [number, number] => [e.lat, e.lng]);
			// 15: un solo punto (o tutti nello stesso) si vede a livello di quartiere, non di edificio.
			if (points.length) m.fitBounds(lib.latLngBounds(points), { padding: [48, 48], maxZoom: 15, animate: false });
			else m.fitBounds(lib.latLng(center.lat, center.lng).toBounds(radiusKm * 2000), { padding: [16, 16], animate: false });
			fitting = false;
			draw();
		});
	});

	$effect(() => {
		void highlighted;
		applyHighlight();
	});

	// Un filtro che toglie gli eventi aperti chiude l'anteprima.
	$effect(() => {
		if (sel && !groupEvents.length) close();
	});
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && sel && close()} />

<div class="wrap" bind:this={wrap}>
	<div
		bind:this={el}
		class="map"
		role="region"
		aria-label="Mappa degli eventi"
		data-lat={view?.lat.toFixed(4)}
		data-lng={view?.lng.toFixed(4)}
		data-zoom={view?.zoom}
		data-selected={sel?.id ?? (sel ? 'gruppo' : undefined)}
	></div>
	{#if sel && groupEvents.length}
		<MapSheet
			bind:root={sheetEl}
			group={groupEvents}
			active={activeEvent}
			placement={wide ? { ...(pos ?? PENDING), maxWidth: pos?.maxWidth, hidden: zooming } : null}
			onpick={pick}
			onclose={() => close()}
			onzoom={zoomTo}
			onlist={(e) => onlist?.(e.id)}
			onopen={onopen ? (e) => openFromSheet(e.id) : undefined}
			instant={() => moving}
		/>
	{/if}
	{#if !L && !failed}<div class="skeleton cover" aria-hidden="true"></div>{/if}
	{#if failed}<p class="cover fail">La mappa non si carica adesso. La lista funziona lo stesso.</p>{/if}
</div>

<style>
	.wrap {
		position: relative;
		height: 100%;
		min-height: calc(var(--space-7) * 5);
		border-radius: var(--radius);
		overflow: hidden;
		/* I z-index di Leaflet (fino a 1000) restano dentro la mappa: non passano sopra l'header sticky */
		isolation: isolate;
		border: 1px solid var(--border);
		background: var(--surface-2);
	}
	@media (max-width: 959px) and (max-height: 499px) {
		.wrap {
			min-height: 0;
		}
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
		color: var(--muted);
	}
	.wrap :global(.ev-marker-wrap) {
		background: none;
		border: none;
	}
	/* Pin a goccia: un quadrato con tre angoli tondi ruotato di -45°, l'icona controruotata */
	.wrap :global(.ev-pin) {
		display: grid;
		place-items: center;
		width: var(--control-sm);
		height: var(--control-sm);
		box-sizing: border-box;
		border: 2px solid var(--surface);
		border-radius: 50% 50% 50% 0;
		/* Pieno nel colore della categoria: ≥ 4,5:1 sulla mappa chiara, icona a contrasto (--ink-on-pin) */
		background: var(--ink);
		box-shadow: var(--shadow-card);
		transform: rotate(-45deg);
	}
	.wrap :global(.ev-pin-icon) {
		display: grid;
		color: var(--ink-on-pin);
		transform: rotate(45deg);
	}
	.wrap :global(.ev-marker-wrap.active .ev-pin) {
		border-color: var(--accent);
		box-shadow: var(--shadow-lift);
	}
	/* Cluster neutro: il numero conta, il colore resta ai pin. Disco da 40 px al centro del riquadro da 48 (il bersaglio è il marker di Leaflet) */
	.wrap :global(.ev-cluster) {
		display: grid;
		place-items: center;
		width: var(--control-cluster);
		height: var(--control-cluster);
		margin: var(--space-1);
		box-sizing: border-box;
		border: 2px solid var(--accent);
		border-radius: var(--radius-full);
		background: var(--surface);
		color: var(--text);
		font: var(--fw-strong) var(--text-md) var(--font-body);
		font-variant-numeric: tabular-nums;
		box-shadow: var(--shadow-card);
	}
	.wrap :global(.ev-marker-wrap.selected .ev-pin),
	.wrap :global(.ev-marker-wrap.selected .ev-cluster) {
		border-color: var(--accent);
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	.wrap :global(.ev-marker-wrap:focus-visible) {
		outline: none;
	}
	.wrap :global(.ev-marker-wrap:focus-visible .ev-pin),
	.wrap :global(.ev-marker-wrap:focus-visible .ev-cluster) {
		outline: 2px solid var(--focus);
		outline-offset: 2px;
	}
	.wrap :global(.ev-marker-wrap.active .ev-cluster) {
		border-color: var(--text);
		box-shadow: var(--shadow-lift);
	}
</style>
