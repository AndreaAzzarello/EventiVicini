// Testi dei tagli che servono solo al server (#21): fuori da lib/tagli.ts per non finire nel JS del browser.
import { shortDate, windowRange } from '$lib/dates';
import type { Taglio } from '$lib/tagli';
/** "26–27 dic", "31 ott–1 nov": sabato e domenica del weekend di riferimento (lo stesso del chip «Weekend»). */
export function weekendLabel(now: number): string {
	const [start, end] = windowRange('weekend', now)!;
	const sat = shortDate(start);
	const sun = shortDate(end - 1);
	const [satDay, month] = sat.split(' ');
	return sun.endsWith(` ${month}`) ? `${satDay}–${sun}` : `${sat}–${sun}`;
}

const H1: Record<Taglio, (name: string, now: number) => string> = {
	bambini: (name) => `Eventi per bambini a ${name}`,
	gratis: (name) => `Eventi gratis a ${name}`,
	weekend: (name, now) => `Eventi a ${name} nel weekend (${weekendLabel(now)})`
};

export const taglioH1 = (taglio: Taglio, name: string, now: number) => H1[taglio](name, now);
