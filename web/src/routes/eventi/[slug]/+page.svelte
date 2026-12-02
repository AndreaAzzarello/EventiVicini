<script lang="ts">
	import ArrowLeft from '@lucide/svelte/icons/arrow-left';
	import EventDetail from '$lib/components/EventDetail.svelte';
	import Seo from '$lib/components/Seo.svelte';
	import { siteUrl } from '$lib/config';
	import { formatWhen } from '$lib/dates';
	import { CATEGORIES, cityPath, eventPath } from '$lib/event';
	import { eventJsonLd, safeJson } from '$lib/jsonld';

	let { data } = $props();
	const e = $derived(data.event);
	const url = $derived(siteUrl() + eventPath(e));
	const description = $derived(
		e.shortDescription ||
			`${CATEGORIES[e.category]} a ${e.city || e.address}: ${formatWhen(e.startTime, e.endTime, Date.now())}${e.venueName ? `, ${e.venueName}` : ''}.`
	);
	const jsonLdTag = $derived('<script type="application/ld+json">' + safeJson(eventJsonLd(e, url)) + '</' + 'script>');
</script>

<Seo title={e.title} {description} image={e.imageUrl} type="article" path={eventPath(e)} />
<svelte:head>
	<!-- eslint-disable-next-line svelte/no-at-html-tags -- JSON-LD con < > & già codificati da safeJson -->
	{@html jsonLdTag}
</svelte:head>

<article class="container narrow page" data-cat={e.category}>
	<a class="back" href={e.citySlug ? cityPath(e.citySlug) : '/'}><ArrowLeft size={20} aria-hidden="true" /> {e.citySlug && e.city ? `Eventi a ${e.city}` : 'Tutti gli eventi'}</a>
	<EventDetail event={e} contact={data.contact} />
</article>

<style>
	.page {
		padding-top: var(--space-3);
	}
	.back {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		min-height: var(--control);
		color: var(--muted);
		font-weight: var(--fw-strong);
		text-decoration: none;
	}
	.back:hover {
		color: var(--accent);
	}
</style>
