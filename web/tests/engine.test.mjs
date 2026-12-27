import { test } from 'node:test';
import assert from 'node:assert/strict';
import { apply, initialState, runScript, stateVector, SCRIPTS, snapshot, SOURCE } from '../js/engine.js';
import { LOCAL_TEST_RUN } from '../data/local-tests.js';

const step = (s, action) => {
  const r = apply(s, action);
  assert.equal(r.error, null, `unexpected error ${r.error} for ${JSON.stringify(action)}`);
  return r;
};

test('initial state matches the brief', () => {
  const s = initialState();
  assert.equal(s.holder, 1000);
  assert.equal(s.allowance, 400);
  assert.equal(s.mandates.nova.cap, 200);
  assert.equal(s.mandates.ember.cap, 200);
  assert.equal(s.mandates.nova.payee, 'atlas');
  assert.equal(s.mandates.ember.payee, 'atlas');
});

test('guided revocation journey ends at 850 / 250, Nova 100, Ember 50', () => {
  const s = runScript('revocation');
  assert.equal(s.holder, 850);
  assert.equal(s.allowance, 250);
  assert.equal(s.mandates.nova.spent, 100);
  assert.equal(s.mandates.ember.spent, 50);
  assert.equal(s.log.length, 7);
});

test('control journey without revocation ends at 800 / 200', () => {
  const s = runScript('control');
  assert.equal(s.holder, 800);
  assert.equal(s.allowance, 200);
  assert.equal(s.mandates.ember.spent, 100);
});

test('both branches match the full 7-value state asserted by the Rust test', () => {
  assert.deepEqual(stateVector(runScript('revocation')), LOCAL_TEST_RUN.journey.revocation);
  assert.deepEqual(stateVector(runScript('control')), LOCAL_TEST_RUN.journey.control);
});

test('prepared order exists before revocation and is rejected by compliance afterwards', () => {
  let s = initialState();
  const steps = SCRIPTS.revocation;
  for (const st of steps.slice(0, 3)) s = step(s, st.action).state;
  const order = s.orders.find(o => o.kind === 'prepared');
  assert.ok(order, 'prepared order must exist after step 3');
  assert.equal(order.status, 'prepared');
  assert.equal(order.seq, 1);
  assert.equal(order.amount, 50);

  s = step(s, steps[3].action).state; // revoke
  assert.equal(s.mandates.ember.revoked, true);
  assert.equal(s.orders.find(o => o.id === order.id).status, 'prepared', 'order still exists after revocation');

  s = step(s, steps[4].action).state; // presented
  assert.equal(s.inflight, order.id);
  const before = snapshot(s);
  const r = step(s, steps[5].action); // decide
  assert.equal(r.entry.decision, 'rejected');
  assert.equal(r.entry.reason, 'revoked');
  assert.equal(r.entry.node, 'compliance');
  // Token-level checks passed; compliance stopped it.
  assert.ok(r.entry.checks.find(c => c.node === 'token' && c.key === 'funds').ok);
  assert.equal(r.entry.checks.at(-1).key, 'active');
  // Failed operation leaves state unchanged.
  assert.deepEqual(snapshot(r.state), before);
  assert.equal(r.state.inflight, null);
});

test('Nova is unaffected by Ember revocation', () => {
  let s = step(initialState(), { type: 'revoke', agent: 'ember' }).state;
  const r = step(s, { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' });
  assert.equal(r.entry.decision, 'approved');
});

test('cumulative cap is enforced per mandate', () => {
  let s = step(initialState(), { type: 'transfer', agent: 'ember', amount: 150, to: 'atlas' }).state;
  const r = step(s, { type: 'transfer', agent: 'ember', amount: 51, to: 'atlas' });
  assert.equal(r.entry.reason, 'cap');
  assert.equal(step(r.state, { type: 'transfer', agent: 'ember', amount: 50, to: 'atlas' }).entry.decision, 'approved');
});

test('verified recipient outside the mandate is rejected', () => {
  const r = step(initialState(), { type: 'transfer', agent: 'nova', amount: 50, to: 'vega' });
  assert.equal(r.entry.reason, 'scope');
});

test('issuer suspension blocks even a valid mandate, at the token', () => {
  const s = step(initialState(), { type: 'eligibility', to: 'atlas', eligible: false }).state;
  const r = step(s, { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' });
  assert.equal(r.entry.reason, 'ineligible');
  assert.equal(r.entry.node, 'token');
});

test('stale sequence: an order prepared before a direct transfer is rejected', () => {
  let s = step(initialState(), { type: 'prepare', agent: 'nova', amount: 50, to: 'atlas' }).state;
  s = step(s, { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' }).state;
  const r = step(s, { type: 'present', agent: 'nova' });
  assert.equal(r.entry.reason, 'stale');
});

test('settled orders cannot be presented again (replay)', () => {
  let s = step(initialState(), { type: 'prepare', agent: 'nova', amount: 50, to: 'atlas' }).state;
  const id = s.orders[0].id;
  s = step(s, { type: 'present', orderId: id }).state;
  assert.equal(apply(s, { type: 'present', orderId: id }).error, 'notPresentable');
});

test('invalid amounts are rejected without logging', () => {
  for (const amount of [0, -5, 1.5, 1001, NaN]) {
    const r = apply(initialState(), { type: 'transfer', agent: 'nova', amount, to: 'atlas' });
    assert.equal(r.error, 'amount');
    assert.equal(r.state.log.length, 0);
  }
});

test('one open prepared order per agent; revocation is permanent', () => {
  let s = step(initialState(), { type: 'prepare', agent: 'ember', amount: 10, to: 'atlas' }).state;
  assert.equal(apply(s, { type: 'prepare', agent: 'ember', amount: 10, to: 'atlas' }).error, 'openOrder');
  s = step(s, { type: 'revoke', agent: 'ember' }).state;
  assert.equal(apply(s, { type: 'revoke', agent: 'ember' }).error, 'alreadyRevoked');
});

test('apply never mutates its input and every entry is tagged as simulation', () => {
  const s0 = initialState();
  const frozen = JSON.stringify(s0);
  const r = step(s0, { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' });
  assert.equal(JSON.stringify(s0), frozen);
  assert.equal(r.entry.source, SOURCE);
  assert.equal(SOURCE, 'browser-simulation');
  assert.ok(r.entry.before && r.entry.after);
  assert.equal(r.entry.before.holder, 1000);
  assert.equal(r.entry.after.holder, 950);
});

test('an in-flight order is decided exactly once (H1)', () => {
  for (const [name, decision, holder] of [['revocation', 'rejected', 900], ['control', 'approved', 850]]) {
    let s = initialState();
    for (const step of SCRIPTS[name].slice(0, 5)) s = apply(s, step.action).state;
    assert.equal(s.inflight, 'O-3');
    assert.equal(apply(s, { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' }).error, 'inflight');
    const d = apply(s, { type: 'decide' });
    assert.equal(d.entry.decision, decision, name);
    assert.equal(d.state.holder, holder);
    assert.equal(d.state.inflight, null);
    const again = apply(d.state, { type: 'decide' });
    assert.equal(again.error, 'nothingInflight');
    assert.equal(again.state, d.state, 'second decision changes nothing');
    assert.equal(apply(d.state, { type: 'present', orderId: 'O-3' }).error, 'notPresentable');
    assert.equal(apply(d.state, { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' }).entry.decision, 'approved');
  }
});

test('log entries are frozen and shared between states, not copied (L3)', () => {
  const a = apply(initialState(), { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' }).state;
  const b = apply(a, { type: 'transfer', agent: 'ember', amount: 50, to: 'atlas' }).state;
  assert.equal(b.log[0], a.log[0], 'same entry object');
  assert.notEqual(b.log, a.log, 'new array');
  assert.equal(a.log.length, 1);
  assert.ok(Object.isFrozen(b.log[0]) && Object.isFrozen(b.log[0].before) && Object.isFrozen(b.log[0].checks[0].data));
});

test('revoke only accepts the known agents (L3)', () => {
  for (const agent of ['constructor', '__proto__', 'toString', undefined, 'atlas'])
    assert.equal(apply(initialState(), { type: 'revoke', agent }).error, 'input', String(agent));
});
