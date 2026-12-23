<script lang="ts">
	import City from '../+page.svelte';

	let { data } = $props();
</script>

<City {data} />
