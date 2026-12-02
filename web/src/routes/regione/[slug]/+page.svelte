<script lang="ts">
	import Map from '@lucide/svelte/icons/map';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import ItalyMap from '$lib/components/ItalyMap.svelte';
	import Seo from '$lib/components/Seo.svelte';
	import { cityPath } from '$lib/event';
	import { fmtNum } from '$lib/format';

	let { data } = $props();
	/** Da 1024 px i comuni della regione stanno anche su una mappa accanto all'elenco (Leaflet si carica solo da qui in su). */
	let wide = $state(false);
	onMount(() => {
		const mq = matchMedia('(min-width: 1024px)');
		wide = mq.matches;
		mq.onchange = (e) => (wide = e.matches);
	});
	const region = $derived({ slug: data.slug, name: data.name, comuni: data.comuni });
	function pick(p: { slug?: string }, opts?: { radiusKm?: number }) {
		if (!p.slug) return;
		void goto(opts?.radiusKm ? `/?luogo=${p.slug}&vista=mappa&r=${opts.radiusKm}` : cityPath(p.slug));
	}
	const withEvents = $derived(data.comuni.filter((c) => c.events > 0));
	const without = $derived(data.comuni.filter((c) => !c.events));
	const count = (n: number) => (n === 1 ? '1 evento' : `${fmtNum(n)} eventi`);
</script>

<Seo
	title={`Eventi in ${data.name}`}
	description={`${count(data.total)} in programma in ${data.comuni.length} comuni di ${data.name}: concerti, sagre, mostre, mercatini e attività per bambini.`}
	path={page.url.pathname}
/>

<div class="container narrow region">
	<nav class="crumbs" aria-label="Percorso">
		<a href="/">Eventi Vicini</a> <span aria-hidden="true">›</span>
		<span aria-current="page">{data.name}</span>
	</nav>
	<h1>Eventi in {data.name}</h1>
	<p class="muted lead">{count(data.total)} in programma in {data.comuni.length} comuni coperti.</p>
	{#if data.month}<p class="month">{data.month}</p>{/if}
	<p class="map-link"><a class="btn btn-sm" href={`/?luogo=${data.slug}&vista=mappa&r=100`}><Map size={16} aria-hidden="true" /> Vedi sulla mappa</a></p>

	<div class="cols">
	<div class="col-list">
	<ul class="comuni">
		{#each withEvents as c (c.slug)}
			<li>
				<a class="comune" href={cityPath(c.slug)}>
					<span class="name">{c.name}{c.alt ? ` / ${c.alt}` : ''}{c.province ? ` (${c.province})` : ''}</span>
					<span class="n">{count(c.events)}</span>
				</a>
			</li>
		{/each}
	</ul>
	{#if without.length}
		<h2>Per ora senza eventi</h2>
		<p class="muted">{without.map((c) => (c.alt ? `${c.name} / ${c.alt}` : c.name)).join(', ')}.</p>
	{/if}
	</div>
	{#if wide}
		<div class="col-map"><ItalyMap regions={[region]} {region} onpick={pick} /></div>
	{/if}
	</div>
</div>

<style>
	@media (min-width: 1024px) {
		.region.narrow {
			max-width: var(--w-page);
		}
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
	.map-link {
		margin: 0 0 var(--space-4);
	}
	.month {
		margin: 0 0 var(--space-4);
		font-variant-numeric: tabular-nums;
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
		margin-bottom: var(--space-4);
	}
	.comuni {
		list-style: none;
		margin: 0 0 var(--space-4);
		padding: 0;
		display: grid;
		gap: var(--space-2);
	}
	.comune {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: var(--space-3);
		min-height: var(--control);
		padding: var(--space-2) var(--space-3);
		border: 1px solid var(--border);
		border-radius: var(--radius-sm);
		background: var(--surface);
		box-shadow: var(--shadow-card);
		color: var(--text);
		text-decoration: none;
	}
	.comune:hover {
		border-color: var(--accent-border);
		background: var(--accent-soft);
	}
	.name {
		font-weight: var(--fw-strong);
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.n {
		color: var(--muted);
		font-size: var(--text-sm);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
</style>
