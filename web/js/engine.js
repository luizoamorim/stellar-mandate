// Mandate browser model.
//
// A pure, deterministic model of the decision flow studied in the local Rust
// experiment (src/lib.rs). It has no DOM access, no network access and no
// cryptography. Every result it produces is a SIMULATION and is tagged as such.
//
// The check order below is didactic. In the Rust fixture, any failure aborts
// and rolls back the whole invocation, and the tests assert rejection and
// state, not a specific error code.

export const SOURCE = 'browser-simulation';
export const AGENTS = ['nova', 'ember'];
export const RECIPIENTS = ['atlas', 'vega'];
export const MAX_AMOUNT = 1000;

// Ordered list of every check the model can evaluate. Used to show which
// checks were not evaluated after an early rejection.
export const CHECKS = [
  ['agent', 'authorization'],
  ['gateway', 'forward'],
  ['token', 'eligibility'],
  ['token', 'funds'],
  ['compliance', 'active'],
  ['compliance', 'recipient'],
  ['compliance', 'cap'],
  ['compliance', 'sequence'],
  ['compliance', 'agentAuth'],
  ['recipient', 'settle'],
];

export function initialState() {
  return {
    holder: 1000,
    received: { atlas: 0, vega: 0 },
    allowance: 400,
    eligible: { atlas: true, vega: true },
    mandates: {
      nova: mandate('M-01', 'nova'),
      ember: mandate('M-02', 'ember'),
    },
    orders: [],
    inflight: null,
    nextOrder: 1,
    step: 0,
    log: [],
  };
}

function mandate(id, agent) {
  return {
    id,
    agent,
    principal: 'holder',
    payee: 'atlas',
    cap: 200,
    spent: 0,
    seq: 0,
    revoked: false,
    revokedAt: null,
  };
}

export function snapshot(s) {
  const m = a => ({
    spent: s.mandates[a].spent,
    seq: s.mandates[a].seq,
    status: s.mandates[a].revoked ? 'revoked' : 'active',
  });
  return {
    holder: s.holder,
    received: { ...s.received },
    allowance: s.allowance,
    eligible: { ...s.eligible },
    mandates: { nova: m('nova'), ember: m('ember') },
  };
}

export function validAmount(n) {
  return Number.isInteger(n) && n >= 1 && n <= MAX_AMOUNT;
}

export function openOrder(s, agent) {
  return s.orders.find(o => o.agent === agent && (o.status === 'prepared' || o.status === 'submitted')) || null;
}

// Evaluate an order against the current state without mutating it.
export function evaluate(s, order) {
  const m = s.mandates[order.agent];
  const amount = order.amount;
  const checks = [];
  const push = (node, key, ok, data = {}) => {
    checks.push({ node, key, ok, data });
    return ok;
  };
  const fail = (node, reason) => ({ ok: false, node, reason, checks });

  push('agent', 'authorization', true, { agent: order.agent, mandate: m.id, seq: order.seq, amount, to: order.to });
  push('gateway', 'forward', true, { mandate: m.id });
  if (!push('token', 'eligibility', s.eligible[order.to], { to: order.to })) return fail('token', 'ineligible');
  if (!push('token', 'funds', s.holder >= amount && s.allowance >= amount, { holder: s.holder, allowance: s.allowance, amount }))
    return fail('token', 'allowance');
  if (!push('compliance', 'active', !m.revoked, { mandate: m.id, revokedAt: m.revokedAt })) return fail('compliance', 'revoked');
  if (!push('compliance', 'recipient', order.to === m.payee, { mandate: m.id, to: order.to, payee: m.payee }))
    return fail('compliance', 'scope');
  if (!push('compliance', 'cap', m.spent + amount <= m.cap, { spent: m.spent, amount, cap: m.cap, after: m.spent + amount }))
    return fail('compliance', 'cap');
  if (!push('compliance', 'sequence', order.seq === m.seq, { expected: m.seq, got: order.seq, seq: order.seq }))
    return fail('compliance', 'stale');
  push('compliance', 'agentAuth', true, { agent: order.agent, mandate: m.id });
  push('recipient', 'settle', true, { amount, to: order.to });
  return { ok: true, node: 'recipient', reason: 'ok', checks };
}

// Log entries never change once written, so they are frozen and shared
// between states instead of being copied on every action.
function freeze(o) {
  if (o && typeof o === 'object' && !Object.isFrozen(o)) {
    Object.freeze(o);
    Object.values(o).forEach(freeze);
  }
  return o;
}

// apply(state, action) -> { state, entry, error }
// Never mutates the input state. Validation errors return the same state.
export function apply(prev, action) {
  const { log, ...rest } = prev;
  const s = structuredClone(rest);
  s.log = log.slice();
  const err = code => ({ state: prev, entry: null, error: code });
  const before = snapshot(prev);
  const commit = fields => {
    s.step += 1;
    const entry = freeze({ step: s.step, source: SOURCE, ...fields, before, after: snapshot(s) });
    s.log.push(entry);
    return { state: s, entry, error: null };
  };
  const newOrder = (agent, amount, to, kind, status) => {
    const m = s.mandates[agent];
    const o = { id: 'O-' + s.nextOrder++, agent, mandate: m.id, seq: m.seq, amount, to, kind, status, preparedAt: s.step + 1, decidedAt: null, reason: null };
    s.orders.push(o);
    return o;
  };
  const settle = o => {
    const result = evaluate(s, o);
    o.status = result.ok ? 'settled' : 'rejected';
    o.reason = result.reason;
    o.decidedAt = s.step + 1;
    if (result.ok) {
      const m = s.mandates[o.agent];
      s.holder -= o.amount;
      s.allowance -= o.amount;
      s.received[o.to] += o.amount;
      m.spent += o.amount;
      m.seq += 1;
    }
    return result;
  };
  const decision = (o, result, act) =>
    commit({
      action: act,
      actor: o.agent,
      agent: o.agent,
      mandate: o.mandate,
      orderId: o.id,
      amount: o.amount,
      to: o.to,
      seq: o.seq,
      decision: result.ok ? 'approved' : 'rejected',
      reason: result.reason,
      node: result.node,
      checks: result.checks,
    });

  switch (action.type) {
    case 'transfer': {
      const { agent, amount, to } = action;
      if (!AGENTS.includes(agent) || !RECIPIENTS.includes(to)) return err('input');
      if (!validAmount(amount)) return err('amount');
      if (s.inflight) return err('inflight');
      const o = newOrder(agent, amount, to, 'direct', 'submitted');
      return decision(o, settle(o), 'transfer');
    }
    case 'prepare': {
      const { agent, amount, to } = action;
      if (!AGENTS.includes(agent) || !RECIPIENTS.includes(to)) return err('input');
      if (!validAmount(amount)) return err('amount');
      if (openOrder(s, agent)) return err('openOrder');
      const o = newOrder(agent, amount, to, 'prepared', 'prepared');
      return commit({ action: 'prepare', actor: agent, agent, mandate: o.mandate, orderId: o.id, amount, to, seq: o.seq, decision: 'recorded', reason: 'prepare' });
    }
    case 'submit':
    case 'present': {
      const o = findOrder(s, action);
      if (!o || o.status !== 'prepared') return err('notPresentable');
      if (s.inflight) return err('inflight');
      if (action.type === 'present') return decision(o, settle(o), 'present');
      o.status = 'submitted';
      s.inflight = o.id;
      return commit({ action: 'submit', actor: o.agent, agent: o.agent, mandate: o.mandate, orderId: o.id, amount: o.amount, to: o.to, seq: o.seq, decision: 'pending', reason: 'submit' });
    }
    case 'decide': {
      const o = s.orders.find(x => x.id === s.inflight);
      if (!o) return err('nothingInflight');
      s.inflight = null;
      return decision(o, settle(o), 'decide');
    }
    case 'revoke': {
      if (!AGENTS.includes(action.agent)) return err('input');
      const m = s.mandates[action.agent];
      if (m.revoked) return err('alreadyRevoked');
      m.revoked = true;
      m.revokedAt = s.step + 1;
      return commit({ action: 'revoke', actor: 'holder', agent: action.agent, mandate: m.id, decision: 'recorded', reason: 'revoke' });
    }
    case 'hold':
      return commit({ action: 'hold', actor: 'holder', decision: 'recorded', reason: 'hold' });
    case 'eligibility': {
      const { to, eligible } = action;
      if (!RECIPIENTS.includes(to) || typeof eligible !== 'boolean') return err('input');
      if (s.eligible[to] === eligible) return err('unchanged');
      s.eligible[to] = eligible;
      return commit({ action: 'eligibility', actor: 'issuer', to, eligible, decision: 'recorded', reason: eligible ? 'reinstate' : 'suspend' });
    }
    default:
      return err('unknown');
  }
}

function findOrder(s, action) {
  if (action.orderId) return s.orders.find(o => o.id === action.orderId);
  if (action.agent) return s.orders.find(o => o.agent === action.agent && o.status === 'prepared');
  return null;
}

// The guided journey. Steps 1-7 follow the brief; the control branch differs
// only at step 4, where the holder takes no action.
export const SCRIPTS = {
  revocation: [
    { key: 'g1', action: { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' } },
    { key: 'g2', action: { type: 'transfer', agent: 'ember', amount: 50, to: 'atlas' } },
    { key: 'g3', action: { type: 'prepare', agent: 'ember', amount: 50, to: 'atlas' } },
    { key: 'g4r', action: { type: 'revoke', agent: 'ember' } },
    { key: 'g5', action: { type: 'submit', agent: 'ember' } },
    { key: 'g6r', action: { type: 'decide' } },
    { key: 'g7', action: { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' } },
  ],
  control: [
    { key: 'g1', action: { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' } },
    { key: 'g2', action: { type: 'transfer', agent: 'ember', amount: 50, to: 'atlas' } },
    { key: 'g3', action: { type: 'prepare', agent: 'ember', amount: 50, to: 'atlas' } },
    { key: 'g4c', action: { type: 'hold' } },
    { key: 'g5', action: { type: 'submit', agent: 'ember' } },
    { key: 'g6c', action: { type: 'decide' } },
    { key: 'g7', action: { type: 'transfer', agent: 'nova', amount: 50, to: 'atlas' } },
  ],
};

export function runScript(name, from = initialState()) {
  let s = from;
  for (const step of SCRIPTS[name]) {
    const r = apply(s, step.action);
    if (r.error) throw new Error(`script ${name} failed at ${step.key}: ${r.error}`);
    s = r.state;
  }
  return s;
}

// Same 7-value vector the Rust fixture asserts:
// [holder, recipient, allowance, spent M-01, spent M-02, seq M-01, seq M-02]
export function stateVector(s) {
  return [s.holder, s.received.atlas, s.allowance, s.mandates.nova.spent, s.mandates.ember.spent, s.mandates.nova.seq, s.mandates.ember.seq];
}
