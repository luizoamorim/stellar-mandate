// TASK-010 offline: adapter for mandate.testnet.feed/v1 (TASK-007).
// Fixture feeds are accepted ONLY here, in isolated tests, with allowFixtures.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { validateFeedV1, feedView, stageOf, STAGES, CLASSES, categoryForSimulatorReason, findSensitive } from '../js/adapters/feed-v1.js';
import { evaluateExternal, STATUS } from '../js/adapters/external.js';
import { externalEvidence } from '../js/evidence.js';
import { STRINGS } from '../js/i18n.js';

const bytes = p => readFileSync(new URL(p, import.meta.url));
const json = p => JSON.parse(bytes(p).toString('utf8'));
const schema = json('../data/contracts/mandate.testnet.feed.v1.schema.json');
const empty = () => json('./fixtures/task-007/feed.empty.json');
const fixture = () => json('./fixtures/task-007/feed.fixture.json');
const publicFixture = () => json('./fixtures/task-007/feed.public.fixture.json');
const T = { schema, allowFixtures: true };
const step = (feed, sid, n) => feed.scenarios.find(s => s.id === sid).steps.find(st => st.n === n);

// Snapshot of the TASK-007 contract this adapter follows (read-only copies; see
// docs/TASK-010-evidence-adapter.md). Schema unchanged since R3. The fixtures were
// re-synchronised in TASK-010 R2.1 from the producer's Phase 2 R2 output
// (26/12 17:47 -03): only the fixture deployment namespace changed (v1-fixture ->
// v2-fixture) and the values derived from it (contract ids, explorer URLs,
// manifest_sha256). feed.empty.json is unchanged.
const SNAPSHOT = {
  '../data/contracts/mandate.testnet.feed.v1.schema.json': '87d547a0789a16599cabf34f6f94c5179fe62b5c95dfdff0a825656cf0ed2900',
  './fixtures/task-007/feed.empty.json': '231115c044e3e8dd3d8d0253f02ba7cd78084bbb1d0f28f37a8cebf693bc2cc9',
  './fixtures/task-007/feed.fixture.json': '5946c3bbf87387ccdaaae8681a4ce0d00e6d2fde1d5d32ac31163d7d3c3e823c',
  './fixtures/task-007/feed.public.fixture.json': '09e42c458368a9b6e6f2e7b55c82b0921789a7165565da582c23e90ae1733378',
};

test('vendored contract files are the recorded byte-identical snapshot', () => {
  for (const [p, h] of Object.entries(SNAPSHOT)) assert.equal(createHash('sha256').update(bytes(p)).digest('hex'), h, p);
});

test('the empty feed (the real current state) is valid and changes nothing', () => {
  assert.deepEqual(validateFeedV1(empty(), { schema }), []);
  const r = evaluateExternal(empty(), { schema });
  assert.equal(r.status, STATUS.empty);
  assert.equal(r.view.empty, true);
  assert.ok(r.view.scenarios.every(s => s.steps.every(st => st.observed === null && st.attempts.length === 0)), 'no step shows a fact');
  assert.deepEqual(Object.values(r.stages), [0, 0, 0, 0, 0]);
  assert.deepEqual(r.displayable, []);
});

test('fixture feeds are refused outside isolated tests, including by the production entry points', () => {
  assert.deepEqual(validateFeedV1(fixture(), { schema }), ['feed contains fixture evidence (refused unless explicitly allowed)']);
  assert.equal(evaluateExternal(fixture(), { schema, allowFixtures: true }).status, STATUS.rejected, 'the boundary ignores allowFixtures');
  assert.equal(externalEvidence(fixture(), { schema, allowFixtures: true }).status, STATUS.rejected);
  assert.equal(externalEvidence(publicFixture(), { schema }).status, STATUS.rejected);
});

test('the technical fixture and the public projection fixture validate in an isolated test', () => {
  assert.deepEqual(validateFeedV1(fixture(), T), []);
  assert.deepEqual(validateFeedV1(publicFixture(), { ...T, requirePublic: true }), []);
  assert.ok(validateFeedV1(fixture(), { ...T, requirePublic: true }).some(p => /not a public projection/.test(p)));
});

test('five stages are kept apart: simulation, prior authorization, submission, uncertain, terminal', () => {
  const v = feedView(fixture());
  const C = id => v.scenarios.find(s => s.id === 'C').steps.find(st => st.n === id).observed;
  assert.equal(v.scenarios.find(s => s.id === 'B').steps[0].observed.stage, 'simulation');
  assert.equal(C(1).stage, 'terminal');
  assert.equal(C(2).stage, 'submission'); // acknowledged by RPC, unconfirmed
  assert.equal(C(3).stage, 'prior_authorization');
  assert.equal(C(5).stage, 'terminal');
  assert.equal(C(6).stage, 'simulation');
  assert.deepEqual(v.scenarios.find(s => s.id === 'C').steps[5].attempts.map(a => a.stage), ['simulation', 'submission'], 'history keeps the refused submission');
  // An uncertain submission (no answer from the network) is its own stage.
  const f = fixture();
  step(f, 'C', 2).evidence[0].submission_status = 'submission_uncertain';
  assert.deepEqual(validateFeedV1(f, T), []);
  assert.equal(feedView(f).scenarios.find(s => s.id === 'C').steps[1].observed.stage, 'uncertain');
  assert.deepEqual(STAGES, ['simulation', 'prior_authorization', 'submission', 'uncertain', 'terminal']);
  for (const cls of CLASSES) assert.ok(STAGES.includes(stageOf({ evidence_class: cls, submission_status: cls === 'pending_or_unknown' ? 'submitted_unconfirmed' : null })), cls);
});

test('only terminal confirmations carry a ledger proof; other stages carry none', () => {
  const v = feedView(fixture());
  for (const s of v.scenarios) for (const st of s.steps) for (const a of st.attempts) {
    if (a.stage === 'terminal') assert.match(a.proof.explorerUrl, /^https:\/\/stellar\.expert\/explorer\/testnet\/tx\/[0-9a-f]{64}$/);
    else assert.equal(a.proof, null, `${s.id}.${st.n} ${a.evidenceClass}`);
    if (a.stage !== 'prior_authorization') assert.equal(a.signatureExpirationLedger, null);
  }
});

test('facts never come from expected_result: steps without evidence observe nothing', () => {
  const v = feedView(fixture());
  const d = v.scenarios.find(s => s.id === 'D');
  assert.ok(d.steps.every(st => st.observed === null && st.expectation.result));
  assert.equal(v.scenarios.find(s => s.id === 'C').steps[1].observed.verdict, 'unevaluated', 'unknown result is not a match');
  assert.equal(typeof v.parameters.initial_holder_balance, 'string', 'amounts stay decimal strings');
});

test('semantic validation rejects inconsistent feeds (the producer rules, ported)', () => {
  const cases = [
    ['evidence of another agent on the step', f => { step(f, 'C', 1).evidence[0].actor = 'ember'; }, /evidence actor ember is not the step actor nova/],
    ['simulation with transaction fields', f => { step(f, 'C', 6).evidence[0].tx_hash = 'a'.repeat(64); }, /must not carry tx_hash/],
    ['non-canonical explorer link', f => { step(f, 'C', 1).evidence[0].explorer_url = 'https://example.invalid/tx'; }, /canonical link/],
    ['observed not derived', f => { step(f, 'C', 6).observed = { ...step(f, 'C', 6).observed, evidence_class: 'submission_rejected' }; }, /observed is not the strongest latest evidence/],
    ['matches_expectation not derived', f => { step(f, 'C', 5).evidence[0].matches_expectation = false; }, /matches_expectation is not derived/],
    ['scenario status not derived', f => { f.scenarios.find(s => s.id === 'C').status = 'on_chain'; }, /status is not derived/],
    ['provenance not derived', f => { f.provenance_summary.evidence_count = 99; }, /provenance_summary is not derived/],
    ['feed_kind lies', f => { f.feed_kind = 'real'; }, /feed_kind must be fixture/],
    ['network evidence on an unverified deployment', f => { f.deployments[0].status = 'deployed_unverified'; }, /is not verified/],
    ['rejected without category', f => { step(f, 'C', 5).evidence[0].rejection_category = null; }, /rejection_category only/],
    ['pending with a wrong submission status', f => { step(f, 'C', 2).evidence[0].submission_status = 'rejected_before_inclusion'; }, /requires a matching submission_status/],
    ['unknown field (schema)', f => { f.scenarios[0].surprise = 1; }, /unexpected field surprise/],
    ['secret seed anywhere', f => { f.scenarios[0].title = 'S' + 'A'.repeat(55); }, /sensitive data/],
    ['personal path anywhere', f => { f.producer = '/Users/someone/mt7'; }, /sensitive data/],
    ['ordering not derived', f => { step(f, 'C', 5).ordering_verified = false; }, /ordering_verified is not derived/],
  ];
  for (const [name, mutate, expect] of cases) {
    const f = fixture();
    mutate(f);
    const p = validateFeedV1(f, T);
    assert.ok(p.some(x => expect.test(x)), `${name}: ${p.join(' | ')}`);
  }
});

test('mismatches and unverified ordering become explicit alerts', () => {
  const f = fixture();
  const st = step(f, 'C', 5);
  st.evidence[0].rejection_category = 'cap_exceeded';
  st.evidence[0].matches_expectation = false;
  st.observed = { ...st.observed, rejection_category: 'cap_exceeded', matches_expectation: false };
  const sc = f.scenarios.find(s => s.id === 'C');
  sc.expectation = { matched: 4, mismatched: 1, unevaluated: 1 };
  assert.deepEqual(validateFeedV1(f, T), []);
  assert.deepEqual(feedView(f).scenarios.find(s => s.id === 'C').steps[4].alerts, ['mismatch']);
});

test('simulator reasons map to feed categories only for directly observed causes (C-05)', () => {
  assert.equal(categoryForSimulatorReason('revoked'), 'mandate_revoked');
  assert.equal(categoryForSimulatorReason('scope'), 'recipient_out_of_scope');
  assert.equal(categoryForSimulatorReason('cap'), 'cap_exceeded');
  assert.equal(categoryForSimulatorReason('ineligible'), 'recipient_ineligible');
  for (const r of ['allowance', 'stale', 'ok', undefined]) assert.equal(categoryForSimulatorReason(r), 'inconclusive');
});

test('every evidence class and stage has a badge in English and Portuguese (C-04)', () => {
  for (const lang of ['en', 'pt']) {
    for (const cls of CLASSES) assert.ok(STRINGS[lang]['feed.badge.' + cls], `${lang} feed.badge.${cls}`);
    for (const s of STAGES) assert.ok(STRINGS[lang]['feed.stage.' + s], `${lang} feed.stage.${s}`);
  }
});

test('the sensitive-data scan finds nothing in the vendored feeds', () => {
  for (const f of [empty(), fixture(), publicFixture()]) assert.deepEqual(findSensitive(f), []);
});
