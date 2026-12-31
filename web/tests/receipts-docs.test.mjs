// Repository statements rewritten from a receipts index. Every index below is
// SYNTHETIC and lives only in this test.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { summary, docEdits, planDocs, writeDocs } from '../tools/receipts-docs.mjs';
import { receiptProblems } from '../js/receipts.js';
import { TESTNET_RECEIPTS } from '../data/testnet-receipts.js';
import { syntheticReceipts as sample } from './fixtures/receipts.synthetic.mjs';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const DOCS = ['README.md', 'SECURITY.md', 'docs/README.md', 'docs/TESTNET-EVIDENCE.md'];
const current = f => readFileSync(join(ROOT, f), 'utf8');
// The documentation as published before any receipt: once the generator ran,
// undo its own edits, so these tests hold in both states of the repository.
const read = f => {
  let text = current(f);
  if (TESTNET_RECEIPTS) for (const e of docEdits(TESTNET_RECEIPTS).filter(e => e.file === f)) text = text.replace(e.to, () => e.from);
  return text;
};
// A scratch copy of the pre-receipt documentation.
function pristine() {
  const dir = mkdtempSync(join(tmpdir(), 'mandate-docs-'));
  for (const f of DOCS) {
    mkdirSync(join(dir, f, '..'), { recursive: true });
    writeFileSync(join(dir, f), read(f));
  }
  return dir;
}
const uploadOnly = () => {
  const x = sample();
  return { ...x, uploads: x.uploads.filter(u => u.name === 'demo_identity'), contracts: [], operations: [], states: [] };
};

test('the repository statements match the receipts index', () => {
  if (TESTNET_RECEIPTS === null) {
    assert.match(current('README.md'), /No verified deployment IDs or on-chain transaction receipts are available\./);
    assert.match(current('README.md'), /- \*\*Not deployed\.\*\*/);
    assert.match(current('docs/TESTNET-EVIDENCE.md'), /\*\*No deployment has been made/);
    assert.doesNotMatch(current('README.md'), /TESTNET-RECEIPTS\.md/);
  } else {
    for (const e of docEdits(TESTNET_RECEIPTS)) {
      assert.ok(current(e.file).includes(e.to), `${e.file} was generated from this index`);
      assert.ok(!current(e.file).includes(e.from), `${e.file} still says: ${e.from.slice(0, 40)}`);
    }
    assert.match(current('docs/TESTNET-RECEIPTS.md'), /^# Stellar Testnet receipts/);
  }
});

test('a single upload is described as exactly that', () => {
  const x = uploadOnly();
  assert.deepEqual(receiptProblems(x), []);
  assert.equal(summary(x), 'On Stellar Testnet: 1 confirmed transaction: 1 of 4 contract Wasm modules uploaded (Demo Identity). No contract instance has been created and no scenario has run on Testnet yet.');
  const edits = docEdits(x);
  assert.ok(!edits.some(e => e.from.includes('planned, not executed')), 'deployment order stays planned without instances');
  assert.ok(!edits.some(e => e.from.includes('planned Testnet demonstration')), 'no scenario claim without operations');
  const dir = pristine();
  try {
    for (const [, text] of planDocs(dir, x)) assert.doesNotMatch(text, /instances? created|contract invocation/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('full receipts replace every "not deployed" statement and nothing else', () => {
  const x = sample();
  assert.deepEqual(receiptProblems(x), []);
  const s = summary(x);
  assert.match(s, /4 of 4 contract Wasm modules uploaded/);
  assert.match(s, /\d+ contract invocations? in the control scenario/);
  assert.match(s, /\d+ contract invocations? in the selective revocation scenario/);
  assert.doesNotMatch(s, /yet\./);
  const dir = pristine();
  let files;
  try { files = planDocs(dir, x); } finally { rmSync(dir, { recursive: true, force: true }); }
  assert.deepEqual([...files.keys()].sort(), ['README.md', 'SECURITY.md', 'docs/README.md', 'docs/TESTNET-EVIDENCE.md']);
  const readme = files.get('README.md');
  for (const stale of ['No verified deployment IDs', '**Not deployed.**', 'planned, not executed', 'planned Testnet demonstration']) assert.ok(!readme.includes(stale), stale);
  assert.equal(readme.split('docs/TESTNET-RECEIPTS.md').length - 1, 6);
  // Only the anchored statements change: the rest of the file is byte-identical.
  const before = read('README.md');
  let rebuilt = readme;
  for (const e of docEdits(x).filter(e => e.file === 'README.md')) rebuilt = rebuilt.replace(e.to, () => e.from);
  assert.equal(rebuilt, before);
});

test('a missing anchor writes nothing', () => {
  const dir = pristine();
  try {
    writeFileSync(join(dir, 'SECURITY.md'), 'edited by hand\n');
    assert.throws(() => planDocs(dir, sample()), /SECURITY\.md: anchor found 0 times/);
    assert.equal(readFileSync(join(dir, 'README.md'), 'utf8'), read('README.md'));
    writeFileSync(join(dir, 'SECURITY.md'), read('SECURITY.md'));
    assert.deepEqual(writeDocs(dir, planDocs(dir, uploadOnly())).sort(), ['README.md', 'SECURITY.md', 'docs/README.md', 'docs/TESTNET-EVIDENCE.md']);
    assert.throws(() => planDocs(dir, uploadOnly()), /anchor found 0 times/, 'a second run finds nothing to replace');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('a revocation-only run names the control scenario as local simulation', async () => {
  const { receiptsMarkup, localOnly } = await import('../js/receipts.js');
  const { markdownFrom } = await import('../tools/make-receipts.mjs');
  const x = sample();
  const r = { ...x, contracts: x.contracts.filter(c => c.scenario !== 'control'), operations: x.operations.filter(o => o.scenario === 'revocation'), states: x.states.filter(s => s.scenario === 'revocation') };
  assert.deepEqual(receiptProblems(r), []);
  assert.deepEqual(localOnly(r), ['control']);
  assert.deepEqual(localOnly(x), []);
  assert.match(summary(r), /The control scenario was not run on Testnet; it is a local simulation only\./);
  if (r.operations.some(o => o.step === 'C5' && o.result === 'simulation_refused')) assert.match(summary(r), /refused in a simulation against the live Testnet state; it was never submitted and is not a transaction/);
  const keys = [];
  receiptsMarkup(r, k => (keys.push(k), k), s => String(s));
  assert.ok(keys.includes('rc.local.control') && !keys.includes('rc.local.revocation'));
  assert.match(markdownFrom(r), /The control scenario was not run on Testnet\. It exists only as the local browser simulation/);
  assert.doesNotMatch(summary(x), /local simulation only/);
});
