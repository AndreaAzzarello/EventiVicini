import { describe, expect, it } from 'vitest';
import { BUBBLE_MAX, BUBBLE_MIN, bubbleSize, bubbleZ } from './bubbleSize';

describe('bubbleSize', () => {
	it('valori di riferimento', () => {
		expect(bubbleSize(0)).toBe(44);
		expect(bubbleSize(2)).toBe(45);
		expect(bubbleSize(100)).toBe(54);
		expect(bubbleSize(500)).toBe(66);
		expect(bubbleSize(2000)).toBe(84);
	});
	it('mai sotto il minimo né sopra il massimo, anche con valori strani', () => {
		for (const n of [-5, NaN, Infinity, 1, 1e9]) {
			const s = bubbleSize(n);
			expect(s).toBeGreaterThanOrEqual(BUBBLE_MIN);
			expect(s).toBeLessThanOrEqual(BUBBLE_MAX);
		}
	});
	it('cresce con gli eventi fino al tetto', () => {
		expect(bubbleSize(10)).toBeLessThan(bubbleSize(100));
		expect(bubbleSize(100)).toBeLessThan(bubbleSize(500));
		expect(bubbleSize(1600)).toBe(84);
	});
});

describe('bubbleZ', () => {
	it('le bolle piccole stanno sopra le grandi, qualunque sia la posizione', () => {
		expect(bubbleZ(44)).toBeGreaterThan(bubbleZ(84));
		// differenza minima tra due misure (1 px) = 1000: più di un'altezza di mappa
		expect(bubbleZ(60) - bubbleZ(61)).toBeGreaterThanOrEqual(1000);
	});
});
