<script lang="ts">
	import { onMount } from 'svelte';
	import CategoryArt from '$lib/components/CategoryArt.svelte';
	import FavoriteButton from '$lib/components/FavoriteButton.svelte';
	import PinMap from '$lib/components/PinMap.svelte';
	import ReportDialog from '$lib/components/ReportDialog.svelte';
	import { siteUrl } from '$lib/config';
	import { formatWhen, sentence, updatedOn } from '$lib/dates';
	import { CATEGORY_ICONS } from '$lib/categoryIcons';
	import Baby from '@lucide/svelte/icons/baby';
	import Calendar from '@lucide/svelte/icons/calendar';
	import Globe from '@lucide/svelte/icons/globe';
	import Link2 from '@lucide/svelte/icons/link-2';
	import MapPin from '@lucide/svelte/icons/map-pin';
	import Navigation from '@lucide/svelte/icons/navigation';
	import Plus from '@lucide/svelte/icons/plus';
	import Share2 from '@lucide/svelte/icons/share-2';
	import Ticket from '@lucide/svelte/icons/ticket';
	import { CATEGORIES, PRICE_TYPES, cityPath, eventPath, eventSource, hostLabel, type Event, isCancelled, isForKids, runningLabel, ticketLabel, ticketsOffSale, ticketVendor } from '$lib/event';
	import { fmtNum } from '$lib/format';
	import { distanceKm, hasCoords, type ChosenPlace } from '$lib/geo';
	import { imageFallback } from '$lib/imageFallback';
	import { imageSources } from '$lib/images';
	import { buildIcs } from '$lib/ics';
	import { shareLink } from '$lib/share';
	import { KEYS, readJson } from '$lib/storage';

	let { event: e, contact, variant = 'page' }: { event: Event; contact: string; variant?: 'page' | 'panel' } = $props();
	const panel = $derived(variant === 'panel');
	const url = $derived(siteUrl() + eventPath(e));
	let now = $state(Date.now());
	// Il luogo scelto sta solo nel browser: la distanza si calcola qui, non sul server.
	let origin = $state<ChosenPlace | null>(null);
	onMount(() => {
		now = Date.now();
		const saved = readJson<ChosenPlace | null>(KEYS.place, null);
		if (saved && Number.isFinite(saved.lat) && Number.isFinite(saved.lng)) origin = saved;
	});
	const running = $derived(runningLabel(e));
	const ended = $derived(e.endTime < now);
	const mapsUrl = $derived(`https://www.google.com/maps/search/?api=1&query=${e.lat},${e.lng}`);

	const Cat = $derived(CATEGORY_ICONS[e.category]);
	const source = $derived(eventSource(e));
	// Link scritto da un utente (proposta approvata): rel ugc + nofollow; gli altri restano come prima.
	const sourceRel = $derived(source.ugc ? 'noopener noreferrer nofollow ugc' : 'noopener noreferrer');
	// Open Data Hub non dà una pagina leggibile dell'evento (la fonte rimanda al portale): niente «sito ufficiale» che non c'è
	const fromOpenData = $derived(source.href === 'https://opendatahub.com/');
	// Sito dell'organizzatore (Open Data Hub, #74): link di terzi in uscita, come i biglietti rel nofollow; il testo è l'host
	const infoHost = $derived(e.infoUrl ? hostLabel(e.infoUrl) : '');
	const vendor = $derived(e.ticketUrl ? ticketVendor(e.ticketUrl) : null);
	const cancelled = $derived(isCancelled(e));
	const offSale = $derived(cancelled || ticketsOffSale(e));
	// Biglietti acquistabili: nella scheda sovrapposta sono l'azione principale; senza, lo è «Aggiungi al calendario».
	const hasTicket = $derived(!!e.ticketUrl && !offSale);
	const img = $derived(e.imageUrl ? imageSources(e.imageUrl, 'hero') : null);
	let heroBroken = $state(false);
	// Nella scheda sovrapposta l'evento cambia senza smontare il componente.
	$effect(() => {
		void e.id;
		heroBroken = false;
	});
	const updated = $derived(updatedOn(e.updatedAt));
	const km = $derived(origin && hasCoords(e) ? distanceKm(origin, e) : null);
	const away = $derived(
		km == null || !origin
			? ''
			: `${km < 1 ? 'a meno di 1 km' : `a ${fmtNum(Math.round(km))} km`} ${origin.exact ? 'da te' : `da ${origin.label}`}`
	);
	function downloadIcs() {
		const blob = new Blob([buildIcs(e, url)], { type: 'text/calendar;charset=utf-8' });
		const a = document.createElement('a');
		a.href = URL.createObjectURL(blob);
		a.download = `${eventPath(e).split('/').pop()}.ics`;
		a.click();
		setTimeout(() => URL.revokeObjectURL(a.href), 1000);
	}

	const share = () => shareLink({ title: e.title, text: formatWhen(e.startTime, e.endTime), url });
</script>

{#snippet fonteBody()}
	{#if source.href}<a href={source.href} target="_blank" rel={sourceRel}>{source.text}</a>{:else}{source.text}{/if}{#if source.note}{` · ${source.note}`}{/if}{#if source.license}
		· dati <a href={source.license.href} target="_blank" rel="license noopener noreferrer">{source.license.text}</a>{/if}
{/snippet}

<!-- Azioni. Nella pagina stanno dopo «In breve»; nella scheda sovrapposta il blocco è l'ultimo del DOM e resta fisso in fondo al pannello:
     ordine di lettura e di tabulazione coincidono con quello a schermo. -->
{#snippet actions()}
	<div class="actions" class:has-ticket={hasTicket}>
		{#if e.ticketUrl && offSale}
			<p class="wide off-sale"><Ticket size={20} aria-hidden="true" /> Biglietti non in vendita</p>
		{:else if e.ticketUrl}
			<a class="btn btn-primary wide" href={e.ticketUrl} target="_blank" rel="noopener noreferrer nofollow">
				<Ticket size={20} aria-hidden="true" /> {ticketLabel(e.ticketUrl)}
			</a>
		{/if}
		{#if !cancelled}
			<button class="btn cal" class:btn-primary={panel && !hasTicket} onclick={downloadIcs}><Calendar size={20} aria-hidden="true" /> Aggiungi al calendario</button>
		{/if}
		<a class="btn" href={mapsUrl} target="_blank" rel="noopener noreferrer">
			<Navigation size={20} aria-hidden="true" /> {e.approxLocation && e.city ? `Indicazioni per ${e.city}` : 'Indicazioni'}
		</a>
		<button class="btn" onclick={share}><Share2 size={20} aria-hidden="true" /> Condividi</button>
		<FavoriteButton id={e.id} title={e.title} label />
	</div>
{/snippet}

<div class="detail" class:panel data-cat={e.category}>
	{#if cancelled}
		<p class="notice" role="note"><strong>Evento annullato.</strong> Controlla sulla fonte se ci sono novità.</p>
	{:else if ended}
		<p class="notice" role="note"><strong>Evento concluso.</strong> Lo lasciamo qui per memoria: cerca le prossime date in home.</p>
	{/if}

	{#if !panel || (img && !heroBroken)}
	<div class="hero">
		{#if img && !heroBroken}
			<img
				src={img.src}
				srcset={img.srcset}
				sizes={img.sizes}
				alt=""
				width="760"
				height="380"
				loading="eager"
				decoding="async"
				fetchpriority="high"
				referrerpolicy="no-referrer"
				{@attach imageFallback(img.original, () => (heroBroken = true))}
			/>
		{:else}
			<CategoryArt category={e.category} size="hero" />
		{/if}
	</div>
	{/if}

	<p class="kicker"><Cat size={16} aria-hidden="true" />{CATEGORIES[e.category]}{#if running}<span> · {running}</span>{/if}</p>
	<svelte:element this={panel ? 'h2' : 'h1'} class="title" id="detail-title" data-detail-title tabindex={panel ? -1 : undefined}>{e.title}</svelte:element>

	<section class="brief card" aria-labelledby="brief-h">
		<h2 id="brief-h" class="visually-hidden">In breve</h2>
		<dl>
			<div>
				<dt><Calendar size={20} aria-hidden="true" /> Quando</dt>
				<dd class="when">{sentence(formatWhen(e.startTime, e.endTime, now))}</dd>
			</div>
			<div>
				<dt><MapPin size={20} aria-hidden="true" /> Dove</dt>
				<dd>
					{#if e.venueName}<strong>{e.venueName}</strong><br />{/if}
					{#if e.approxLocation}
						<span class="approx">Luogo da confermare</span>
						<span class="note">Il Comune non ha ancora indicato l’indirizzo preciso.{#if source.href} <a href={source.href} target="_blank" rel={sourceRel}>Controlla sulla fonte</a>.{/if}</span>
					{:else}{e.address}{/if}
					{#if e.locality && e.locality !== e.city}<br />{e.locality}, {e.city}{/if}
					{#if away}<span class="away">{away}</span>{/if}
					{#if e.citySlug}{#if !panel}<br />{/if}<a class:more={panel} href={cityPath(e.citySlug)}>Altri eventi a {e.city}</a>{/if}
				</dd>
			</div>
			<div>
				<dt><Ticket size={20} aria-hidden="true" /> Prezzo</dt>
				<dd class:muted={e.priceType === 'unknown'}>{PRICE_TYPES[e.priceType]}</dd>
			</div>
			{#if isForKids(e)}
				<div>
					<dt><Baby size={20} aria-hidden="true" /> Bambini</dt>
					<dd>Adatto ai bambini</dd>
				</div>
			{/if}
			{#if !panel}
				<div>
					<dt><Link2 size={20} aria-hidden="true" /> Fonte</dt>
					<dd>{@render fonteBody()}</dd>
				</div>
				{#if e.infoUrl && infoHost}
					<div>
						<dt><Globe size={20} aria-hidden="true" /> Sito dell’organizzatore</dt>
						<dd><a href={e.infoUrl} target="_blank" rel="noopener noreferrer nofollow">{infoHost}</a></dd>
					</div>
				{/if}
			{/if}
		</dl>
	</section>

	{#if !panel}{@render actions()}{/if}

	{#if e.shortDescription}
		<p class="desc">{e.shortDescription}</p>
	{/if}

	{#if !panel}
	<section aria-labelledby="map-h" class="where">
		<h2 id="map-h">Come arrivare</h2>
		{#if e.approxLocation}
			<!-- Posizione solo al centro del comune: niente mappa, un pin preciso sarebbe falso. -->
			<p class="muted">Il luogo esatto non è ancora noto: verifica sul sito della fonte. “Indicazioni” porta al centro di {e.city || 'questo comune'}.</p>
		{:else}
			<PinMap lat={e.lat} lng={e.lng} label={`Mappa: ${e.venueName || e.address}`} />
		{/if}
	</section>
	{/if}

	<p class="source muted">
		{#if updated}{`${updated} `}{/if}Verifica sempre date e orari {fromOpenData ? 'presso l’organizzatore' : 'sul sito ufficiale'} prima di partire.
		{#if vendor && !offSale}I biglietti li vende {vendor}: il pulsante apre il suo sito, dove valgono le sue condizioni.{/if}
	</p>

	{#if panel}<p class="fonte muted">Fonte: {#if e.sourceUnknown}<a href={eventPath(e)} data-sveltekit-preload-data="off">vedi pagina completa</a>{:else}{@render fonteBody()}{/if}{#if e.infoUrl && infoHost} · <a href={e.infoUrl} target="_blank" rel="noopener noreferrer nofollow">Sito dell’organizzatore</a>{/if}</p>{/if}

	<div class="report-row">
		<ReportDialog eventId={e.id} title={e.title} {contact} />
		<!-- Il modulo per eventi trovati sui social non riguarda questo evento: resta nella pagina intera -->
		{#if !panel}<a class="btn btn-sm" href="/proponi?da=social"><Plus size={16} aria-hidden="true" /> Segnala un evento trovato sui social</a>{/if}
	</div>

	{#if panel}{@render actions()}{/if}
</div>

<style>
	.notice {
		margin: var(--space-2) 0 var(--space-3);
	}
	/* Testata: la foto, o il motivo della categoria al suo posto, sempre nella stessa proporzione */
	.hero {
		aspect-ratio: 2 / 1;
		margin: var(--space-2) 0 var(--space-3);
		border-radius: var(--radius);
		overflow: hidden;
		background: var(--surface-2);
		/* arrivo della transizione dalla card (viewTransition.ts, regole in app.css) */
		view-transition-name: ev-media;
	}
	/* Nella scheda sovrapposta il riquadro non fa da arrivo di nessuna transizione (il nome è già della card) */
	/* Foto bassa e con altezza massima in rapporto allo schermo: titolo, fatti e azioni restano in vista senza scorrere (a 800 px di altezza). */
	.panel .hero {
		view-transition-name: none;
		aspect-ratio: 7 / 2;
		max-height: 20dvh;
		margin: var(--space-1) 0 var(--space-2);
	}
	.panel .title {
		margin-top: 0;
		font-size: var(--text-xl);
	}
	.panel .when {
		font-size: var(--text-md);
	}
	/* Scheda sovrapposta (EventPanel): la larghezza utile è quella del pannello, non dello schermo, quindi si ragiona a container query. */
	.detail.panel {
		container-type: inline-size;
		display: flex;
		flex-direction: column;
		min-height: 100%;
	}
	/* In breve: niente card dentro la scheda; resta il filo di categoria. Etichetta con icona, valore allineato sotto l'etichetta. */
	.panel .brief {
		margin: var(--space-2) 0 var(--space-3);
		padding: 0 0 0 var(--space-3);
		border: 0;
		border-left: var(--space-1) solid var(--ink);
		border-radius: 0;
		background: none;
		box-shadow: none;
	}
	.panel .brief dl {
		grid-template-columns: 1fr;
		gap: var(--space-3);
	}
	.panel .brief dd {
		padding-left: var(--space-4);
	}
	.panel .more {
		display: block;
		width: fit-content;
		margin-top: var(--space-1);
	}
	.panel .desc {
		font-size: var(--text-md);
	}
	.panel .source {
		margin-top: var(--space-2);
	}
	.fonte {
		margin: var(--space-1) 0 0;
		font-size: var(--text-sm);
		overflow-wrap: anywhere;
	}
	/* «Segnala questo evento»: link discreto in fondo al contenuto, bersaglio comunque ≥ 44 px */
	.panel .report-row {
		margin: var(--space-2) 0 var(--space-3);
	}
	.panel .report-row :global(.report) {
		min-height: var(--control);
		padding-left: 0;
		border-color: transparent;
		background: none;
		color: var(--muted);
		text-decoration: underline;
	}
	.panel .report-row :global(.report:hover) {
		color: var(--text);
		background: none;
	}
	/* Barra azioni: ultima nel DOM e fissa in fondo al pannello; il contenuto scorre sopra. Margini negativi = padding di .body in EventPanel. */
	.panel .actions {
		position: sticky;
		bottom: 0;
		margin: auto calc(-1 * var(--space-4)) 0;
		padding: var(--space-3) var(--space-4) max(var(--space-3), env(safe-area-inset-bottom));
		background: var(--surface-raised);
		border-top: 1px solid var(--border);
		grid-template-columns: repeat(3, 1fr);
	}
	/* Schermo basso: la barra fissa lascerebbe poche righe di contenuto, scorre con il resto */
	@media (max-width: 959px) and (max-height: 499px) {
		.panel .actions {
			position: static;
		}
	}
	.panel .actions .cal,
	.panel .actions .wide {
		grid-column: 1 / -1;
	}
	.panel .actions .off-sale {
		min-height: auto;
		padding-bottom: var(--space-1);
	}
	/* Secondarie: icona sopra, testo sotto, mai oltre due righe */
	.panel .actions :global(.btn:not(.wide):not(.cal)),
	.panel .actions :global(.fav) {
		flex-direction: column;
		grid-auto-flow: row;
		gap: var(--space-1);
		padding: var(--space-2) var(--space-1);
		font-size: var(--text-sm);
		line-height: var(--lh-tight);
		text-align: center;
	}
	/* Con i biglietti l'azione principale è il biglietto e il calendario entra tra le secondarie: quattro in riga, o due per due se il pannello è stretto */
	.panel .actions.has-ticket {
		grid-template-columns: repeat(4, 1fr);
	}
	.panel .actions.has-ticket .cal {
		grid-column: auto;
		flex-direction: column;
		gap: var(--space-1);
		padding: var(--space-2) var(--space-1);
		font-size: var(--text-sm);
		line-height: var(--lh-tight);
		text-align: center;
	}
	@container (max-width: 25rem) {
		.panel .actions.has-ticket {
			grid-template-columns: repeat(2, 1fr);
		}
		.panel .actions.has-ticket :global(.btn:not(.wide)),
		.panel .actions.has-ticket :global(.fav) {
			flex-direction: row;
			grid-auto-flow: column;
			text-align: left;
		}
		.panel .hero {
			aspect-ratio: 2 / 1;
		}
	}
	.hero img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.kicker {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		margin: 0 0 var(--space-1);
		font-weight: var(--fw-strong);
		color: var(--ink);
	}
	.title {
		overflow-wrap: anywhere;
	}
	.title:focus-visible {
		outline: 2px solid var(--focus);
		outline-offset: 2px;
	}
	/* In breve: i quattro fatti che servono a decidere, su una scheda con il filo della categoria */
	.brief {
		margin: var(--space-3) 0;
		padding: var(--space-3);
		border-left: var(--space-1) solid var(--ink);
	}
	.brief dl {
		display: grid;
		gap: var(--space-3) var(--space-4);
		margin: 0;
	}
	.brief dt {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		margin-bottom: var(--space-1);
		font-size: var(--text-sm);
		color: var(--muted);
	}
	.brief dd {
		margin: 0;
		overflow-wrap: anywhere;
	}
	.when {
		font-weight: var(--fw-strong);
		font-size: var(--text-lg);
	}
	.approx {
		font-weight: var(--fw-strong);
	}
	.note,
	.away {
		display: block;
		color: var(--muted);
		font-size: var(--text-sm);
	}
	.actions {
		display: grid;
		/* minmax(0, …): con un font largo le etichette vanno a capo invece di allargare la pagina a 320 px */
		grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
		gap: var(--space-2);
		margin: var(--space-3) 0 var(--space-4);
	}
	.actions :global(.btn),
	.actions :global(.fav) {
		width: 100%;
		justify-content: center;
		text-align: center;
	}
	.actions :global(svg) {
		flex: none;
	}
	/* Colonne da 140 px a 320: meno aria ai lati, così icona e «Indicazioni» ci stanno anche con un font largo */
	@media (max-width: 399px) {
		.actions :global(.btn),
		.actions :global(.fav) {
			padding-inline: var(--space-2);
			gap: var(--space-1);
		}
	}
	.actions .wide {
		grid-column: 1 / -1;
	}
	.off-sale {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
		min-height: var(--control);
		margin: 0;
		color: var(--muted);
		font-weight: var(--fw-strong);
	}
	.desc {
		font-size: var(--text-lg);
		line-height: var(--lh-body);
		white-space: pre-line;
		overflow-wrap: anywhere;
	}
	.where {
		margin-top: var(--space-5);
	}
	.where h2 {
		margin: 0 0 var(--space-3);
	}
	.report-row {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin: 0 0 var(--space-3);
	}
	.source {
		margin-top: var(--space-4);
		font-size: var(--text-sm);
	}
	@media (min-width: 600px) {
		.brief dl {
			grid-template-columns: 1fr 1fr;
		}
		.actions {
			grid-template-columns: repeat(auto-fit, minmax(0, 1fr));
		}
		.actions .wide {
			grid-column: auto;
		}
	}
</style>
