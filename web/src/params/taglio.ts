// Elenco a parte: il matcher finisce nel JS di ogni pagina e non deve portarsi dietro lib/tagli.ts (lo tiene allineato tagli.test.ts).
const SLUGS = ['bambini', 'gratis', 'weekend'];

export const match = (p: string) => SLUGS.includes(p);
