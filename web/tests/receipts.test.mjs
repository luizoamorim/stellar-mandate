// Static Testnet receipts index. Every value below is SYNTHETIC and lives only
// in tests; it identifies nothing on any network.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { TESTNET_RECEIPTS } from '../data/testnet-receipts.js';
import { receiptProblems, confirmedReceipts, receiptsMarkup } from '../js/receipts.js';
import { makeT, STRINGS } from '../js/i18n.js';
import { moduleFrom, markdownFrom } from '../tools/make-receipts.mjs';
import { syntheticReceipts as sample } from './fixtures/receipts.synthetic.mjs';

const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

test('the shipped index is empty or fully valid', () => {
  if (TESTNET_RECEIPTS !== null) assert.deepEqual(receiptProblems(TESTNET_RECEIPTS), []);
});

test('a complete synthetic index validates and every label exists in EN and PT', () => {
  const x = sample();
  assert.deepEqual(receiptProblems(x), []);
  for (const lang of ['en', 'pt']) {
    const used = new Set();
    const t = makeT(lang);
    const html = receiptsMarkup(x, (k, p) => (used.add(k), t(k, p)), esc);
    for (const k of used) assert.ok(k in STRINGS[lang], `${lang} ${k}`);
    for (const c of x.contracts) assert.ok(html.includes(`https://stellar.expert/explorer/testnet/contract/${c.contractId}`));
  }
});

test('anything off the reviewed shape is refused whole', () => {
  const cases = {
    'mainnet': x => { x.network = 'public'; },
    'passphrase': x => { x.passphrase = 'Public Global Stellar Network ; September 2015'; },
    'unknown reviewer': x => { x.confirmedBy = 'me'; },
    'extra key': x => { x.note = 'private'; },
    'extra row key': x => { x.operations[0].xdr = 'AAAA'; },
    'other wasm': x => { x.contracts[0].wasmSha256 = 'a'.repeat(64); },
    'bad contract checksum': x => { x.contracts[0].contractId = 'C' + 'A'.repeat(55); },
    'reused hash': x => { x.operations[0].txHash = x.contracts[0].txHash; },
    'refusal with a hash': x => { x.operations.find(o => o.step === 'C5').txHash = 'e'.repeat(64); },
    'step in wrong scenario': x => { x.operations[0].step = 'C1'; },
    'script in event': x => { x.operations[0].events = ['<img>']; },
    'foreign reproduction link': x => { x.reproductionUrl = 'https://example.org/x'; },
    'number instead of string': x => { x.states[0].holder = 800; },
    'nothing confirmed': x => { x.contracts = []; x.operations = []; x.uploads = []; },
  };
  for (const [label, mutate] of Object.entries(cases)) {
    const x = sample();
    mutate(x);
    assert.equal(confirmedReceipts(x), null, label);
  }
});

test('the generator requires the published digest and refuses private markers', () => {
  const bytes = Buffer.from(JSON.stringify(sample()));
  const digest = b => createHash('sha256').update(b).digest('hex');
  assert.match(moduleFrom(bytes, digest(bytes)), /export const TESTNET_RECEIPTS = \{/);
  assert.throws(() => moduleFrom(bytes, '0'.repeat(64)), /digest mismatch/);
  const x = sample();
  x.operations[0].events = ['S' + 'A'.repeat(55)];
  const b = Buffer.from(JSON.stringify(x));
  assert.throws(() => moduleFrom(b, digest(b)), /refused/);
});

test('the Markdown register lists every hash and contract ID', () => {
  const x = sample();
  const md = markdownFrom(x);
  for (const r of [...x.contracts, ...x.uploads, ...x.operations]) if (r.txHash) assert.ok(md.includes(r.txHash));
  for (const c of x.contracts) assert.ok(md.includes(c.contractId));
});
