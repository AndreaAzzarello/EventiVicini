<script lang="ts">
	import { safeJson } from '$lib/safeJson';

	/** Briciole visibili della pagina, [nome, URL assoluto], anche come dati strutturati. */
	let { crumbs }: { crumbs: [string, string][] } = $props();

	const list = $derived({
		'@context': 'https://schema.org',
		'@type': 'BreadcrumbList',
		itemListElement: crumbs.map(([name, item], i) => ({ '@type': 'ListItem', position: i + 1, name, item }))
	});
	const tag = $derived('<script type="application/ld+json">' + safeJson(list) + '</' + 'script>');
</script>

<svelte:head>
	<!-- eslint-disable-next-line svelte/no-at-html-tags -- JSON-LD con < > & già codificati da safeJson -->
	{@html tag}
</svelte:head>
