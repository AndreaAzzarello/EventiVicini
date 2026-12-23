import { execFileSync } from 'node:child_process';
import { AUTH, PROJECT } from './helpers';

// Emulatori puliti e dati di prova a ogni esecuzione.
export default async function globalSetup() {
	// Il server è già avviato: se la build punta altrove (es. senza .env, i [vars] di produzione di wrangler.toml) nessun test parte.
	const env = await (await fetch('http://localhost:4300/_app/env.js')).text();
	if (!env.includes(`PUBLIC_FIREBASE_PROJECT_ID:"${PROJECT}"`) || !env.includes('PUBLIC_USE_EMULATORS:"true"'))
		throw new Error(`e2e fermati: il server non usa il progetto ${PROJECT} con gli emulatori (vedi web/.env.example).`);
	await fetch(`http://127.0.0.1:8080/emulator/v1/projects/${PROJECT}/databases/(default)/documents`, { method: 'DELETE' });
	await fetch(`${AUTH}/emulator/v1/projects/${PROJECT}/accounts`, { method: 'DELETE' });
	// SEED_BIG: 60 eventi a Torino (lontana da ogni altro luogo di prova) per le liste lunghe: SSR parziale e paginazione di /citta.
	execFileSync(process.execPath, ['scripts/seed-emulator.mjs'], { stdio: 'inherit', env: { ...process.env, SEED_BIG: '1' } });
}
