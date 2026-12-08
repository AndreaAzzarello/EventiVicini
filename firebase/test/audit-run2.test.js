// Audit di sicurezza run-2 (#14), solo sull'emulatore. Non cambia le regole: documenta con prove eseguibili
// - esito 2: la lettura diretta con la chiave web pubblica resta chiusa anche per elenchi e query di gruppo;
// - esito 3: che cosa le regole ammettono oggi sulle scritture abusive. I casi «residuo aperto» passano finché non si
//   aggiunge un limite; quando succederà vanno aggiornati insieme alla regola, non cancellati.
import { readFileSync } from 'node:fs';
import { afterAll, beforeAll, beforeEach, describe, it, expect } from 'vitest';
import { assertFails, assertSucceeds, initializeTestEnvironment } from '@firebase/rules-unit-testing';
import {
  collection, collectionGroup, doc, getDoc, getDocs, increment, query, serverTimestamp, setDoc, updateDoc, where, writeBatch,
} from 'firebase/firestore';

let env;

const event = (over = {}) => ({
  title: 'Concerto in piazza', shortDescription: 'Musica dal vivo', category: 'music', priceType: 'free',
  startTime: 1_800_000_000_000, endTime: 1_800_003_600_000, venueName: 'Piazza Grande',
  address: 'Piazza Grande, 41121 Modena', lat: 44.6458, lng: 10.9256, imageUrl: '',
  ticketUrl: 'https://example.org/biglietti', tags: ['live'], geohash: 'srbj4w1t0q',
  city: 'Modena', citySlug: 'modena', province: 'MO', region: 'Emilia-Romagna', ...over,
});

const db = (uid) => (uid ? env.authenticatedContext(uid) : env.unauthenticatedContext()).firestore();
const seed = (fn) => env.withSecurityRulesDisabled((ctx) => fn(ctx.firestore()));

// Come il client: proposta + contatore nello stesso batch, e il ritiro con il contatore che scende.
function submit(fs, uid, sid) {
  const b = writeBatch(fs);
  b.set(doc(fs, 'submissions', sid), { ...event(), ownerId: uid, status: 'pending', createdAt: serverTimestamp() });
  b.update(doc(fs, 'users', uid), { pendingCount: increment(1), lastSubmissionId: sid });
  return b.commit();
}
function withdraw(fs, uid, sid) {
  const b = writeBatch(fs);
  b.delete(doc(fs, 'submissions', sid));
  b.update(doc(fs, 'users', uid), { pendingCount: increment(-1), lastSubmissionId: sid });
  return b.commit();
}

beforeAll(async () => {
  env = await initializeTestEnvironment({
    projectId: 'demo-eventi',
    firestore: { rules: readFileSync(new URL('../firestore.rules', import.meta.url), 'utf8') },
  });
});
afterAll(() => env.cleanup());
beforeEach(async () => {
  await env.clearFirestore();
  await seed(async (fs) => {
    await setDoc(doc(fs, 'events', 'e1'), { ...event(), source: 'scraper' });
    for (const uid of ['alice', 'bob']) {
      await setDoc(doc(fs, 'users', uid), { name: uid, city: '', createdAt: new Date(), pendingCount: 0 });
      await setDoc(doc(fs, 'limits', uid), { favCount: 1, favChanges: 1, favAt: new Date(), lastFavId: 'e1' });
      await setDoc(doc(fs, `users/${uid}/favorites/e1`), { addedAt: 1 });
    }
    await setDoc(doc(fs, 'submissions', 's-bob'), { ...event(), ownerId: 'bob', status: 'pending', createdAt: new Date() });
    await setDoc(doc(fs, 'submissions', 's-alice'), { ...event(), ownerId: 'alice', status: 'pending', createdAt: new Date() });
    await setDoc(doc(fs, 'reports', 'r0'), {
      eventId: 'e1', reason: 'other', text: 'Segnalazione di prova per il test.', email: 'persona@example.org', status: 'open', createdAt: new Date(),
    });
  });
});

describe('esito 2: lettura diretta con la chiave web pubblica (elenchi e query)', () => {
  for (const name of ['users', 'limits', 'reports', 'submissions']) {
    it(`${name}: l'elenco intero è negato ad anonimi e utenti`, async () => {
      await assertFails(getDocs(collection(db(), name)));
      await assertFails(getDocs(collection(db('alice'), name)));
    });
  }

  it('i documenti degli altri non si leggono, nemmeno per id', async () => {
    await assertFails(getDoc(doc(db(), 'users', 'bob')));
    await assertFails(getDoc(doc(db('alice'), 'users', 'bob')));
    await assertFails(getDoc(doc(db('alice'), 'limits', 'bob')));
    await assertFails(getDoc(doc(db('alice'), 'submissions', 's-bob')));
    await assertFails(getDoc(doc(db('alice'), 'reports', 'r0')));
  });

  it('proposte: la query filtrata sull\'ownerId di un altro è negata, sulla propria passa', async () => {
    await assertFails(getDocs(query(collection(db('alice'), 'submissions'), where('ownerId', '==', 'bob'))));
    await assertSucceeds(getDocs(query(collection(db('alice'), 'submissions'), where('ownerId', '==', 'alice'))));
  });

  it('query di gruppo sui preferiti: negata ad anonimi e utenti', async () => {
    await assertFails(getDocs(collectionGroup(db(), 'favorites')));
    await assertFails(getDocs(collectionGroup(db('alice'), 'favorites')));
  });

  it('i preferiti di un altro non si leggono; i propri sì', async () => {
    await assertFails(getDocs(collection(db('alice'), 'users/bob/favorites')));
    await assertSucceeds(getDocs(collection(db('alice'), 'users/alice/favorites')));
  });
});

describe('esito 3, residuo aperto: scritture ripetibili senza un tetto complessivo', () => {
  // Sono caratterizzazioni: documentano ciò che le regole ammettono oggi, non un obiettivo. Falliranno, e andranno
  // riscritti, quando si aggiungerà un limite di frequenza (issue separata). Ogni esito è per utente o per cella di dato,
  // non complessivo: gli account con link email sono gratuiti.

  it('residuo aperto: 20 segnalazioni anonime di fila sullo stesso evento sono tutte accettate', async () => {
    for (let i = 0; i < 20; i++) {
      await assertSucceeds(setDoc(doc(db(), 'reports', `anon${i}`), {
        eventId: 'e1', reason: 'misleading', text: 'La data indicata non corrisponde a quella del Comune.',
        email: '', status: 'open', createdAt: serverTimestamp(),
      }));
    }
  });

  it('residuo aperto: 10 cicli proposta e ritiro sono accettati; il tetto di 5 pending regge, il ritmo no', async () => {
    for (let i = 0; i < 10; i++) {
      await assertSucceeds(submit(db('alice'), 'alice', `c${i}`));
      await assertSucceeds(withdraw(db('alice'), 'alice', `c${i}`));
    }
    let pending;
    await seed(async (fs) => {
      pending = (await getDoc(doc(fs, 'users', 'alice'))).data().pendingCount;
    });
    expect(pending).toBe(0);
  });

  it('il tetto di 5 proposte in attesa regge anche se le si invia di fila', async () => {
    for (let i = 0; i < 5; i++) await assertSucceeds(submit(db('alice'), 'alice', `p${i}`));
    await assertFails(submit(db('alice'), 'alice', 'p5'));
  });

  it('residuo aperto: 50 modifiche del profilo di fila sono accettate', async () => {
    for (let i = 0; i < 50; i++) await assertSucceeds(updateDoc(doc(db('alice'), 'users', 'alice'), { name: `nome${i}` }));
  });
});
