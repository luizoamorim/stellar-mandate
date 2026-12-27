// TASK-010 R1: regressions for the independent review of the offline adapter:
//   HIGH   a complete public projection with a pre-signed order threw TypeError
//   MEDIUM key order inside objects changed the verdict (JSON.stringify)
//   MEDIUM an `observed` reference to a missing entry threw TypeError
// Fixture feeds are accepted ONLY here, in isolated tests, with allowFixtures.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { validateFeedV1, feedView, jsonEqual } from '../js/adapters/feed-v1.js';
import { evaluateExternal, STATUS, PUBLIC_DISPLAY } from '../js/adapters/external.js';
import { externalEvidence } from '../js/evidence.js';

const bytes = p => readFileSync(new URL(p, import.meta.url));
const json = p => JSON.parse(bytes(p).toString('utf8'));
const sha = b => createHash('sha256').update(b).digest('hex');
const schema = json('../data/contracts/mandate.testnet.feed.v1.schema.json');
const F = './fixtures/task-007/';
const DOCS = {
  empty: F + 'feed.empty.json',
  publicFile: F + 'public.feed.v1.json',
  technical: F + 'feed.fixture.json',
  public: F + 'feed.public.fixture.json',
  complete: F + 'feed.complete.fixture.json',
  publicComplete: F + 'feed.public.complete.fixture.json',
};
const load = k => json(DOCS[k]);
const T = { schema, allowFixtures: true };
const isolated = doc => validateFeedV1(doc, { ...T, requirePublic: doc.projection === 'public_confirmed' });
const scen = (feed, id) => feed.scenarios.find(s => s.id === id);
const step = (feed, id, n) => scen(feed, id).steps.find(st => st.n === n);

// The shared fixtures produced by TASK-007 for this case (re-synchronised in R2.1
// from the Phase 2 R2 output, 26/12 17:47 -03; the public file is unchanged).
const SHARED = {
  [DOCS.complete]: '490d185301798566976573bf7475f1aebf3c8112a0d062e678f5ca350e006916',
  [DOCS.publicComplete]: 'a7a7b5d9cff7695e14c9946c89d2f220a20a3745da4e602af5da819491e858c1',
  [DOCS.publicFile]: 'dcd23a42e4258392c465416b84516bc8f3e5956578a28c3c2771ac1ff7a8444e',
};

test('shared TASK-007 fixtures are the recorded snapshot; the public file matches its .sha256', () => {
  for (const [p, h] of Object.entries(SHARED)) assert.equal(sha(bytes(p)), h, p);
  const side = bytes(F + 'public.feed.v1.json.sha256').toString('utf8').trim().split(/\s+/);
  assert.equal(side[0], sha(bytes(DOCS.publicFile)));
  assert.equal(side[1], 'feed.v1.json');
  // The example empty feed and the real public empty file are different documents.
  assert.notEqual(sha(bytes(DOCS.empty)), sha(bytes(DOCS.publicFile)));
  assert.equal(load('empty').projection, undefined);
  assert.equal(load('publicFile').projection, 'public_confirmed');
});

test('HIGH: the complete public projection with a pre-signed order validates instead of throwing', () => {
  const doc = load('publicComplete');
  assert.doesNotThrow(() => validateFeedV1(doc, T));
  assert.deepEqual(isolated(doc), []);
  for (const id of ['C', 'D']) {
    const s = scen(doc, id);
    assert.equal(s.status, 'on_chain', id);
    assert.deepEqual(s.coverage, { executable_steps: 5, executable_with_evidence: 5, offchain_steps: 1, offchain_with_evidence: 0, onchain_steps: 5 }, id);
    assert.deepEqual(s.expectation, { matched: 5, mismatched: 0, unevaluated: 1 }, id);
  }
});

test('HIGH: the production entry point returns a structured refusal for that fixture, never an exception', () => {
  for (const k of Object.keys(DOCS)) {
    const doc = load(k);
    let r;
    assert.doesNotThrow(() => { r = evaluateExternal(doc, { schema }); }, k);
    assert.deepEqual(r.displayable, [], k);
    assert.equal(r.publicDisplay, false, k);
    if (doc.feed_kind === 'fixture') {
      assert.equal(r.status, STATUS.rejected, k);
      assert.deepEqual(r.problems, ['feed contains fixture evidence (refused unless explicitly allowed)'], k);
    } else assert.equal(r.status, STATUS.empty, k);
    // The facade the page uses never exports the view, whatever the input.
    assert.equal('view' in externalEvidence(doc, { schema, allowFixtures: true }), false, k);
  }
  assert.equal(PUBLIC_DISPLAY, false);
});

test('complete technical feed: C and D on chain, the pre-signature is kept as prior authorization and binds the order', () => {
  const doc = load('complete');
  assert.deepEqual(isolated(doc), []);
  for (const [id, pre, subs] of [['C', 3, [5]], ['D', 2, [4, 5]]]) {
    const s = scen(doc, id);
    assert.equal(s.status, 'on_chain', id);
    assert.equal(s.coverage.offchain_with_evidence, 1, id);
    assert.equal(s.coverage.onchain_steps, 5, id);
    assert.equal(step(doc, id, pre).observed.evidence_class, 'offchain_authorization', id);
    for (const n of subs) assert.equal(step(doc, id, n).order_binding_verified, true, `${id}.${n}`);
  }
  const v = feedView(doc);
  const C3 = v.scenarios.find(s => s.id === 'C').steps.find(st => st.n === 3).observed;
  assert.equal(C3.stage, 'prior_authorization');
  assert.equal(C3.proof, null, 'a pre-signature is never a ledger proof');
  assert.equal(evaluateExternal(doc, { schema }).status, STATUS.rejected, 'fixture refused in production');
});

test('complete public projection: no proof is attributed to the removed pre-signature', () => {
  const doc = load('publicComplete');
  const v = feedView(doc);
  for (const [id, pre, subs] of [['C', 3, [5]], ['D', 2, [4, 5]]]) {
    const sv = v.scenarios.find(s => s.id === id);
    const p = sv.steps.find(st => st.n === pre);
    assert.equal(p.observed, null, `${id}.${pre} observes nothing publicly`);
    assert.deepEqual(p.attempts, []);
    assert.deepEqual(p.expectation, { result: 'signed_offchain', reason: null }, 'the expectation stays an expectation');
    for (const n of subs) {
      const st = sv.steps.find(x => x.n === n);
      assert.equal(st.orderBindingVerified, null, `${id}.${n}: binding not demonstrated publicly`);
      assert.equal(st.observed.stage, 'terminal');
      assert.ok(st.observed.proof.txHash && st.observed.proof.ledger);
    }
    // Every observed fact in the public view is a terminal confirmation.
    for (const st of sv.steps) if (st.observed) assert.equal(st.observed.stage, 'terminal', `${id}.${st.n}`);
  }
  // Stage counts, isolated: the technical feed has two prior authorizations, the public one none.
  const stages = d => { const c = {}; for (const s of d.scenarios) for (const st of s.steps) for (const e of st.evidence) c[e.evidence_class] = (c[e.evidence_class] || 0) + 1; return c; };
  assert.equal(stages(load('complete')).offchain_authorization, 2);
  assert.equal(stages(doc).offchain_authorization, undefined);
});

test('the technical view still requires every off-chain step to be covered', () => {
  // The public projection relabelled as technical: C and D lack the pre-signature, so they are incomplete, not on chain.
  const doc = load('publicComplete');
  delete doc.projection;
  const p = validateFeedV1(doc, T);
  assert.ok(p.includes('scenario C: status is not derived from its steps'), p.join('\n'));
  assert.ok(p.includes('scenario D: status is not derived from its steps'), p.join('\n'));
  scen(doc, 'C').status = scen(doc, 'D').status = 'incomplete';
  assert.deepEqual(validateFeedV1(doc, T), []);
});

test('partial projections keep their status: the public partial fixture is incomplete where steps lack confirmation', () => {
  const doc = load('public');
  assert.deepEqual(isolated(doc), []);
  const s = scen(doc, 'C');
  assert.equal(s.status, 'incomplete');
  assert.ok(s.coverage.executable_with_evidence < s.coverage.executable_steps);
  // An incomplete public scenario cannot claim on_chain.
  s.status = 'on_chain';
  assert.ok(validateFeedV1(doc, T).includes('scenario C: status is not derived from its steps'));
});

// Reverse the key order of every object below `node` (lists keep their order).
const reverseKeys = node => (Array.isArray(node) ? node.map(reverseKeys) : node && typeof node === 'object' ? Object.fromEntries(Object.entries(node).reverse().map(([k, v]) => [k, reverseKeys(v)])) : node);

test('MEDIUM: key order inside objects never changes the verdict', () => {
  for (const k of Object.keys(DOCS)) {
    const doc = load(k);
    const want = isolated(doc);
    // The review's case: only scenarios[0].coverage reordered.
    const one = load(k);
    one.scenarios[0].coverage = reverseKeys(one.scenarios[0].coverage);
    assert.deepEqual(isolated(one), want, `${k}: coverage reordered`);
    // Every object in the document reordered.
    assert.deepEqual(isolated(reverseKeys(load(k))), want, `${k}: all keys reordered`);
    if (k === 'empty' || k === 'publicFile') assert.equal(evaluateExternal(reverseKeys(load(k)), { schema }).status, STATUS.empty, k);
  }
});

test('MEDIUM: structural comparison is not weaker: values, list order and types still count', () => {
  assert.equal(jsonEqual({ a: 1, b: [1, 2] }, { b: [1, 2], a: 1 }), true);
  assert.equal(jsonEqual([1, 2], [2, 1]), false);
  assert.equal(jsonEqual({ a: 1 }, { a: 1, b: null }), false);
  assert.equal(jsonEqual({ a: null }, {}), false);
  assert.equal(jsonEqual(1, true), false);
  assert.equal(jsonEqual('1', 1), false);
  assert.equal(jsonEqual([], {}), false);
  const cases = [
    ['coverage value', d => { scen(d, 'C').coverage.onchain_steps++; }, 'scenario C: coverage is not derived from its steps'],
    ['coverage extra key', d => { scen(d, 'C').coverage.extra = 0; }, null],
    ['expectation value', d => { scen(d, 'C').expectation.matched--; }, 'scenario C: expectation is not derived from its steps'],
    ['classes_present order', d => { d.provenance_summary.classes_present.reverse(); }, 'provenance_summary is not derived from the evidence entries'],
    ['observed field', d => { step(d, 'C', 1).observed.result = 'rejected'; }, 'scenario C step 1: observed is not the strongest latest evidence'],
  ];
  for (const [name, mutate, rule] of cases) {
    const d = load('complete');
    mutate(d);
    const p = validateFeedV1(d, T);
    assert.ok(p.length > 0, name);
    if (rule) assert.ok(p.includes(rule), `${name}: ${p.join(' | ')}`);
  }
});

test('MEDIUM: an observed reference to a missing entry is refused, without an exception', () => {
  for (const k of ['technical', 'complete', 'publicComplete']) {
    const d = load(k);
    const st = step(d, 'C', 5);
    st.observed.evidence_id = 'fixture-c5-does-not-exist';
    let p;
    assert.doesNotThrow(() => { p = validateFeedV1(d, T); }, k);
    assert.ok(p.includes('scenario C step 5: observed references an evidence entry that does not exist'), `${k}: ${p.join(' | ')}`);
    assert.ok(p.includes('scenario C step 5: observed is not the strongest latest evidence'), k);
    let r;
    assert.doesNotThrow(() => { r = evaluateExternal(d, { schema }); }, k);
    assert.equal(r.status, STATUS.rejected, k);
    assert.deepEqual(r.displayable, [], k);
    assert.equal(r.view, undefined, `${k}: no view of a rejected feed`);
  }
  // The pre-signature side of a binding: a dangling reference there is refused too.
  const d = load('complete');
  step(d, 'D', 2).observed.evidence_id = 'fixture-d2-does-not-exist';
  const p = validateFeedV1(d, T);
  assert.ok(p.includes('scenario D step 2: observed references an evidence entry that does not exist'), p.join(' | '));
});

test('any internal failure is a refusal: the boundary never throws', () => {
  const hostile = new Proxy({}, { get(_, k) { if (k === 'schema_version') return 'mandate.testnet.feed/v1'; throw new TypeError('hostile ' + String(k)); }, has: () => true, ownKeys: () => { throw new TypeError('hostile'); } });
  let r;
  assert.doesNotThrow(() => { r = evaluateExternal(hostile, { schema }); });
  assert.equal(r.status, STATUS.rejected);
  assert.deepEqual(r.displayable, []);
  assert.match(r.problems[0], /refused|unsupported|must|type/i);
});
