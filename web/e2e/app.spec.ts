import { expect, test } from '@playwright/test';
import { accountExists, getDocument, mockGeocode, patchDocument, signInByEmail, uidOf } from './helpers';

test.describe.configure({ mode: 'serial' });

test('ricerca e filtri in home', async ({ page }) => {
	await page.goto('/');
	await expect(page.getByRole('heading', { level: 1 })).toContainText('vicino a te');
	await expect(page.getByRole('link', { name: 'Jazz in Piazza Grande' })).toBeVisible();
	// Lontani ed eventi finiti non compaiono.
	await expect(page.getByText('Festa del barocco leccese')).toHaveCount(0);
	await expect(page.getByText('Evento già concluso')).toHaveCount(0);

	await page.getByLabel('Cerca eventi').fill('gnocco');
	await expect(page.getByRole('link', { name: 'Sagra del gnocco fritto' })).toBeVisible();
	await expect(page.getByRole('link', { name: 'Jazz in Piazza Grande' })).toHaveCount(0);
	await expect(page).toHaveURL(/q=gnocco/);

	await page.getByLabel('Cerca eventi').fill('');
	await page.getByRole('group', { name: 'Filtri' }).getByRole('button', { name: 'Bambini' }).click();
	await expect(page.getByRole('link', { name: /Letture animate/ })).toBeVisible();
	await expect(page.getByRole('link', { name: 'Jazz in Piazza Grande' })).toHaveCount(0);

	await page.getByRole('tab', { name: 'Mappa' }).click();
	await expect(page.getByRole('region', { name: 'Mappa degli eventi' })).toBeVisible();
});

test('dettaglio: SEO, calendario e condivisione', async ({ page, context }) => {
	await page.goto('/');
	// il clic su una card apre la scheda sovrapposta (event-panel.spec.ts): la pagina intera è quella del link diretto
	await page.goto((await page.getByRole('link', { name: 'Jazz in Piazza Grande' }).getAttribute('href'))!);
	await expect(page).toHaveURL(/\/eventi\/jazz-in-piazza-grande-seedJazz$/);
	await expect(page.getByRole('heading', { level: 1, name: 'Jazz in Piazza Grande' })).toBeVisible();
	await expect(page.locator('link[rel=canonical]')).toHaveAttribute('href', /jazz-in-piazza-grande-seedJazz$/);
	const ld = JSON.parse((await page.locator('script[type="application/ld+json"]').textContent())!);
	expect(ld).toMatchObject({ '@type': 'Event', name: 'Jazz in Piazza Grande' });
	expect(JSON.stringify(ld)).not.toContain('submittedBy');
	await expect(page.getByRole('link', { name: 'Biglietti' })).toHaveAttribute('href', 'https://example.org/biglietti');
	await expect(page.getByRole('link', { name: 'Comune di Modena' })).toBeVisible();

	const download = page.waitForEvent('download');
	await page.getByRole('button', { name: 'Aggiungi al calendario' }).click();
	const file = await download;
	expect(file.suggestedFilename()).toMatch(/\.ics$/);

	// Senza Web Share API: copia il link.
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	await page.evaluate(() => Object.defineProperty(navigator, 'share', { value: undefined }));
	await page.getByRole('button', { name: 'Condividi' }).click();
	await expect(page.getByText('Link copiato negli appunti.')).toBeVisible();
});

test('slug sbagliato reindirizza al canonico, id inesistente dà 404', async ({ page }) => {
	await page.goto('/eventi/titolo-vecchio-seedJazz');
	await expect(page).toHaveURL(/jazz-in-piazza-grande-seedJazz$/);
	const res = await page.goto('/eventi/niente-zzzz');
	expect(res?.status()).toBe(404);
});

test('preferito senza account propone il login, che unisce i preferiti', async ({ page }) => {
	await page.goto('/');
	await page.getByRole('button', { name: /Aggiungi “Jazz in Piazza Grande” ai preferiti/ }).click();
	await expect(page.getByRole('link', { name: 'Accedi per non perderli' })).toBeVisible();
	await signInByEmail(page, 'mario@example.org', '/preferiti');
	await expect(page.getByRole('link', { name: 'Jazz in Piazza Grande' })).toBeVisible();
	const uid = await uidOf(page);
	await expect.poll(() => getDocument(`users/${uid}/favorites/seedJazz`)).not.toBeNull();
	// La copia locale viene svuotata dopo l'unione, e limits/{uid} conta la modifica (le regole lo pretendono).
	await expect.poll(() => page.evaluate(() => localStorage.getItem('ev:favorites'))).toBeNull();
	const limits = await getDocument(`limits/${uid}`);
	expect(limits!.fields.favCount).toEqual({ integerValue: '1' });
	expect(limits!.fields.favChanges).toEqual({ integerValue: '1' });
});

test('preferiti: oltre le 100 modifiche del giorno il preferito resta sul dispositivo, con un avviso', async ({ page }) => {
	await signInByEmail(page, 'limite@example.org', '/');
	const uid = await uidOf(page);
	await patchDocument(`limits/${uid}`, { favCount: { integerValue: '5' }, favChanges: { integerValue: '100' }, favAt: { timestampValue: new Date().toISOString() }, lastFavId: { stringValue: 'x' } });
	await page.reload();
	await page.goto('/eventi/mercato-dellantiquariato-seedMercato');
	await expect(page.getByRole('link', { name: 'Account' })).toBeVisible();
	await page.waitForLoadState('networkidle'); // "Account" compare prima che i preferiti siano caricati: senza, il click va solo in locale
	await page.getByRole('button', { name: 'Salva', exact: true }).click();
	await expect(page.getByRole('status').filter({ hasText: 'limite di 100 modifiche' })).toBeVisible();
	await expect(page.getByRole('button', { name: 'Nei preferiti' })).toBeVisible();
	expect(await getDocument(`users/${uid}/favorites/seedMercato`)).toBeNull();
	expect(await page.evaluate(() => localStorage.getItem('ev:favorites'))).toContain('seedMercato');
});

test('un clic su "Salva" mentre i preferiti si stanno caricando non va perso', async ({ page }, testInfo) => {
	await signInByEmail(page, `presto-${testInfo.repeatEachIndex}@example.org`, '/');
	const uid = await uidOf(page);
	await page.waitForLoadState('networkidle');
	// La lettura dei contatori (limits/{uid}) resta in sospeso: il clic cade a metà di favorites.attach().
	let release = () => {};
	const gate = new Promise<void>((ok) => (release = ok));
	let held = false;
	await page.route('**/documents:batchGet**', async (route) => {
		if (route.request().postData()?.includes('/limits/')) {
			held = true;
			await gate;
		}
		await route.continue();
	});
	await page.goto('/eventi/mercato-dellantiquariato-seedMercato');
	await expect.poll(() => held).toBe(true);
	await page.getByRole('button', { name: 'Salva', exact: true }).click();
	release();
	await expect.poll(() => getDocument(`users/${uid}/favorites/seedMercato`)).not.toBeNull();
	await expect(page.getByRole('button', { name: 'Nei preferiti' })).toBeVisible();
});

test('senza preferiti si vede lo stato vuoto, non lo scheletro di caricamento', async ({ page }) => {
	await page.goto('/preferiti');
	await expect(page.getByRole('heading', { name: 'Ancora nessun preferito' })).toBeVisible();
});

test('proposta di un evento', async ({ page }) => {
	await mockGeocode(page);
	await signInByEmail(page, 'mario@example.org', '/proponi');
	await page.getByLabel('Titolo *').fill('Concerto di prova E2E');
	await page.getByLabel('Inizio *').fill('2030-05-10T21:00');
	await page.getByLabel('Fine').fill('2030-05-10T23:00');
	await page.getByLabel('Indirizzo *').fill('Via Emilia Centro 100, Modena');
	// Invio senza posizione: errore chiaro.
	await page.getByRole('button', { name: 'Invia la proposta' }).click();
	await expect(page.getByText('Controlla questi campi:')).toBeVisible();
	await page.getByRole('button', { name: 'Trova' }).click();
	await expect(page.getByText(/Trovato/)).toBeVisible();
	await page.getByLabel('Link biglietti o informazioni').fill('https://example.org/e2e');
	await page.getByRole('button', { name: 'Invia la proposta' }).click();
	await expect(page).toHaveURL(/\/account#proposte$/);
	await expect(page.getByText('Concerto di prova E2E')).toBeVisible();
	await expect(page.getByText('In revisione', { exact: true })).toBeVisible();
});

test('approvazione da parte dell’admin', async ({ page }) => {
	await signInByEmail(page, 'eventivicini.info@gmail.com', '/admin/proposte');
	await expect(page.getByRole('heading', { name: 'Proposte in attesa' })).toBeVisible();
	await expect(page.getByRole('heading', { name: 'Concerto di prova E2E' })).toBeVisible();
	await page.getByRole('button', { name: 'Approva' }).click();
	await expect(page.getByText('Pubblicato “Concerto di prova E2E”.')).toBeVisible();
	await page.getByRole('link', { name: 'Vedi' }).click();
	await expect(page.getByRole('heading', { level: 1, name: 'Concerto di prova E2E' })).toBeVisible();
	await expect(page.getByText('Segnalato da un utente')).toBeVisible();
	await expect(page.locator('body')).not.toContainText('mario@example.org');
});

test('admin: statistiche mensili e pagina di stile', async ({ page }) => {
	await signInByEmail(page, 'eventivicini.info@gmail.com', '/admin/statistiche');
	await expect(page.getByRole('heading', { name: 'Statistiche' })).toBeVisible();
	const row = page.getByRole('row', { name: /Emilia-Romagna/ });
	await expect(row).toContainText('412');
	await expect(row).toContainText('455');
	await expect(page.getByRole('columnheader', { name: 'Variazione' })).toHaveCount(0);
	await expect(page.getByText(/Dati aggiornati al più tardi il/)).toBeVisible();
	await page.getByRole('link', { name: 'Stile' }).click();
	await expect(page.getByRole('heading', { name: 'Stile' })).toBeVisible();
	await expect(page.getByText(/su sfondo/).first()).toBeVisible();
});

test('un utente normale non entra in admin', async ({ page }) => {
	await signInByEmail(page, 'mario@example.org', '/admin');
	await expect(page.getByText('Questo account non ha i permessi di amministrazione.')).toBeVisible();
});

test('elimina account e dati', async ({ page }) => {
	await signInByEmail(page, 'mario@example.org', '/account');
	await expect(page.getByText('Pubblicata', { exact: true })).toBeVisible();
	const uid = await uidOf(page);
	await page.getByRole('button', { name: 'Elimina account e dati' }).click();
	await page.getByRole('button', { name: 'Sì, elimina tutto' }).click();
	await expect(page.getByText('Account e dati eliminati.')).toBeVisible();
	await expect(page).toHaveURL(/localhost:4300\/(\?.*)?$/); // la home, con il luogo salvato nell'indirizzo
	expect(await getDocument(`users/${uid}`)).toBeNull();
	expect(await getDocument(`users/${uid}/favorites/seedJazz`)).toBeNull();
	expect(await accountExists('mario@example.org')).toBe(false);
});

test('pagina città: abbonamento webcal, download e feed iCal', async ({ page, request }) => {
	await page.setViewportSize({ width: 360, height: 740 });
	await page.goto('/citta/modena');
	await expect(page.getByRole('link', { name: 'Aggiungi al tuo calendario' })).toHaveAttribute('href', /^webcal:\/\/.+\/citta\/modena\/calendario\.ics$/);
	await expect(page.getByRole('link', { name: 'Scarica il file .ics' })).toBeVisible();
	const res = await request.get('/citta/modena/calendario.ics');
	expect(res.status()).toBe(200);
	expect(res.headers()['content-type']).toContain('text/calendar');
	expect(await res.text()).toContain('BEGIN:VEVENT');
});
