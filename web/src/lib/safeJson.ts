/** JSON sicuro dentro <script>: niente chiusura del tag né caratteri che rompono l'HTML. */
export const safeJson = (v: unknown) =>
	JSON.stringify(v).replace(/</g, '\\u003c').replace(/>/g, '\\u003e').replace(/&/g, '\\u0026');
