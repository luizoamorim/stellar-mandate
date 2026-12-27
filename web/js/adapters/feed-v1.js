// Adapter for mandate.testnet.feed/v1, the only interface between the Testnet
// infrastructure (TASK-007) and this frontend (TASK-010).
//
// Contract source: the TASK-007 Testnet tooling,
//   infra/testnet/schema/feed.v1.schema.json  (vendored byte-identical in
//   data/contracts/mandate.testnet.feed.v1.schema.json) and
//   docs/TASK-007-FEED-INTEGRATION.md.
// Semantic rules are ported from scripts/testnet/mandate_testnet/evidence.py
// (validate_feed and helpers): every derived field is recomputed here and
// must agree with the feed, as the producer's own validator requires.
//
// This module only VALIDATES and DESCRIBES a feed. Whether anything may be
// shown to the public is decided in ./external.js (currently: nothing).
import { schemaProblems } from './schema-lite.js';
import { validContractStrKey } from './testnet-format.js';

export const FEED_SCHEMA_V1 = 'mandate.testnet.feed/v1';
export const PUBLIC_PROJECTION = 'public_confirmed';

export const CLASSES = ['local_simulation', 'network_simulation', 'offchain_authorization', 'submission_rejected', 'pending_or_unknown', 'transaction_succeeded', 'transaction_failed'];
const NETWORK_CLASSES = CLASSES.slice(1);
const TX_CLASSES = ['transaction_succeeded', 'transaction_failed'];
const RESULTS_BY_CLASS = {
  local_simulation: ['accepted', 'rejected', 'signed_offchain'],
  network_simulation: ['accepted', 'rejected'],
  offchain_authorization: ['signed_offchain'],
  submission_rejected: ['rejected'],
  pending_or_unknown: ['unknown'],
  transaction_succeeded: ['accepted'],
  transaction_failed: ['rejected'],
};
const SUBMISSION_BY_CLASS = {
  pending_or_unknown: ['submitted_unconfirmed', 'submission_uncertain'],
  submission_rejected: ['rejected_before_inclusion'],
};
const NO_AFTER_STATE = ['offchain_authorization', 'pending_or_unknown'];
const NO_INCLUSION_FIELDS = ['tx_hash', 'ledger', 'explorer_url'];
const OFFCHAIN_OPS = ['presign_order'];
const STRENGTH = { local_simulation: 1, network_simulation: 2, offchain_authorization: 3, pending_or_unknown: 4, submission_rejected: 5, transaction_succeeded: 6, transaction_failed: 6 };
const COMPLETE_ROLES = ['demo_identity', 'executor', 'mandate_gate', 'rwa_token'];
const EXPLORER = {
  tx: h => `https://stellar.expert/explorer/testnet/tx/${h}`,
  contract: id => `https://stellar.expert/explorer/testnet/contract/${id}`,
};

// ---------- what the frontend must keep apart ----------
// Five display stages. Only `terminal` is a confirmation in a ledger.
export const STAGES = ['simulation', 'prior_authorization', 'submission', 'uncertain', 'terminal'];
export function stageOf(entry) {
  switch (entry.evidence_class) {
    case 'local_simulation':
    case 'network_simulation':
      return 'simulation'; // nothing was sent (local model, or RPC simulation)
    case 'offchain_authorization':
      return 'prior_authorization'; // signed off-chain, never executed by itself
    case 'submission_rejected':
      return 'submission'; // sent, refused before inclusion
    case 'pending_or_unknown':
      return entry.submission_status === 'submission_uncertain' ? 'uncertain' : 'submission'; // uncertain: no answer; submission: acknowledged, unconfirmed
    case 'transaction_succeeded':
    case 'transaction_failed':
      return 'terminal'; // confirmed in a ledger (rpc:getTransaction)
    default:
      return null;
  }
}

// Browser simulator reasons → feed categories (TASK-007 C-05): only causes the
// simulator observes directly are mapped; anything else is inconclusive.
export const SIMULATOR_CATEGORY = { revoked: 'mandate_revoked', scope: 'recipient_out_of_scope', cap: 'cap_exceeded', ineligible: 'recipient_ineligible' };
export const categoryForSimulatorReason = r => SIMULATOR_CATEGORY[r] || 'inconclusive';

// ---------- derived fields, as the producer computes them ----------
function matches(entry, step) {
  if (entry.result === 'unknown') return null;
  if (entry.result !== step.expected_result) return false;
  if (entry.result === 'rejected') return entry.rejection_category === step.expected_reason;
  return true;
}
const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0); // code-unit order, like Python str comparison
function observed(entries) {
  if (!entries.length) return null;
  const top = entries.reduce((best, e) => {
    const k = cmp(e.attempt, best.attempt) || cmp(STRENGTH[e.evidence_class], STRENGTH[best.evidence_class]) || cmp(e.evidence_id, best.evidence_id);
    return k > 0 ? e : best;
  });
  return { evidence_id: top.evidence_id, evidence_class: top.evidence_class, result: top.result, rejection_category: top.rejection_category, matches_expectation: top.matches_expectation };
}
// null when `observed` names an entry that does not exist (refused below);
// every computation that depends on it then stays undetermined (null).
const entryById = (step, id) => step.evidence.find(e => e.evidence_id === id) || null;

// Structural equality of JSON values: object keys in any order, list order
// kept, no type coercion. Python's == on parsed JSON behaves the same way for
// the values the schema allows, so the reader agrees with the producer.
// (A digest, when the delivery provides one, is checked on the bytes.)
export function jsonEqual(a, b) {
  if (a === b) return true;
  if (typeof a !== typeof b || a === null || b === null || typeof a !== 'object') return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  if (Array.isArray(a)) return a.length === b.length && a.every((x, i) => jsonEqual(x, b[i]));
  const ka = Object.keys(a);
  return ka.length === Object.keys(b).length && ka.every(k => Object.hasOwn(b, k) && jsonEqual(a[k], b[k]));
}
function ordering(step, byN) {
  const refs = step.after || [];
  if (!refs.length || !step.observed) return null;
  const mine = entryById(step, step.observed.evidence_id);
  if (!mine || !TX_CLASSES.includes(mine.evidence_class)) return null;
  const verdicts = [];
  for (const ref of refs) {
    const other = byN.get(ref);
    if (!other || !other.observed) return null;
    const theirs = entryById(other, other.observed.evidence_id);
    if (!theirs) return null;
    if (TX_CLASSES.includes(theirs.evidence_class)) verdicts.push(theirs.ledger < mine.ledger);
    else if (theirs.evidence_class === 'offchain_authorization') verdicts.push(theirs.signature_expiration_ledger == null ? null : theirs.signature_expiration_ledger > mine.ledger);
    else return null;
  }
  if (verdicts.includes(false)) return false;
  return verdicts.includes(null) ? null : true;
}
function orderBinding(step, steps) {
  if (step.operation !== 'submit_presigned' || !step.observed) return null;
  const presign = steps.find(s => s.operation === 'presign_order' && s.order === step.order);
  if (!presign || !presign.observed) return null;
  const mine = entryById(step, step.observed.evidence_id);
  const theirs = entryById(presign, presign.observed.evidence_id);
  if (!mine || !theirs || mine.sequence == null || theirs.sequence == null) return null;
  return mine.actor === theirs.actor && mine.mandate_id === theirs.mandate_id && mine.sequence === theirs.sequence;
}
function summarise(steps, isPublic) {
  const executable = steps.filter(s => s.executable);
  const offchain = steps.filter(s => !s.executable);
  const observedExec = executable.filter(s => s.observed).map(s => s.observed);
  const coverage = {
    executable_steps: executable.length,
    executable_with_evidence: observedExec.length,
    offchain_steps: offchain.length,
    offchain_with_evidence: offchain.filter(s => s.observed).length,
    onchain_steps: observedExec.filter(o => TX_CLASSES.includes(o.evidence_class)).length,
  };
  const expectation = {
    matched: steps.filter(s => s.observed && s.observed.matches_expectation === true).length,
    mismatched: steps.filter(s => s.observed && s.observed.matches_expectation === false).length,
    unevaluated: steps.filter(s => !s.observed || s.observed.matches_expectation === null).length,
  };
  const counted = isPublic ? executable : steps;
  const subset = (set, allowed) => [...set].every(x => allowed.includes(x));
  let status;
  if (!steps.some(s => s.evidence.length)) status = 'no_evidence';
  else if (counted.some(s => !s.observed)) status = 'incomplete';
  else {
    const kinds = new Set(observedExec.map(o => o.evidence_class));
    // Only the observations that exist: the public projection removes the
    // off-chain preparation on purpose, so a fully confirmed scenario with a
    // pre-signed order has no observation there.
    // In the technical view `counted` still requires every off-chain step.
    const offKinds = new Set(offchain.filter(s => s.observed).map(s => s.observed.evidence_class));
    if (kinds.has('pending_or_unknown')) status = 'pending';
    else if (subset(kinds, ['local_simulation']) && subset(offKinds, ['local_simulation'])) status = 'local_only';
    else if (subset(kinds, ['network_simulation']) && subset(offKinds, ['offchain_authorization', 'local_simulation'])) status = 'network_simulated';
    else if (subset(kinds, TX_CLASSES) && (isPublic || subset(offKinds, ['offchain_authorization']))) status = 'on_chain';
    else status = 'mixed';
  }
  return { status, coverage, expectation };
}
function provenanceSummary(entries) {
  const classes = [...new Set(entries.map(e => e.evidence_class))].sort();
  return {
    classes_present: classes,
    evidence_count: entries.length,
    contains_network_evidence: classes.some(c => NETWORK_CLASSES.includes(c)),
    contains_onchain_transactions: classes.some(c => TX_CLASSES.includes(c)),
    contains_fixtures: entries.some(e => e.fixture),
  };
}

// ---------- sensitive data (port of sanitize.find_sensitive) ----------
const SENSITIVE_KEYS = new Set(['secret', 'secret_key', 'secretkey', 'private_key', 'privatekey', 'seed', 'seed_phrase', 'mnemonic', 'password', 'passphrase_secret', 'api_key', 'apikey', 'authorization', 'rpc_header', 'rpc_headers', 'sign_with_key']);
const SENSITIVE_TEXT = [
  /(?<![A-Z2-7])S[A-Z2-7]{55}(?![A-Z2-7])/, // Stellar secret seed
  /\bhttps?:\/\/[^/\s:@]+(?::[^/\s@]*)?@/i, // credentials in a URL
  /[?&](?:api[_-]?key|apikey|key|token|access[_-]?token|secret|auth|signature)=[^&\s#"']+/i,
  /\b(?:authorization|proxy-authorization|x-api-key|api-key|x-auth-token)\s*[:=]\s*\S+/i,
  /\b(?:secret(?:[_ -]?key)?|private[_ -]?key|password)\s*[:=]\s*\S+/i,
  /\b(?:seed(?:[_ -]?phrase)?|mnemonic|recovery[_ -]?phrase)\s*[:=]\s*\S+/i,
  /(?<![\w.])(?:\/Users|\/home)\/[^/\s"':]+/, // personal paths
];
const bareMnemonic = s => { const w = s.trim().split(/\s+/); return [12, 15, 18, 21, 24].includes(w.length) && w.every(x => /^[a-z]{3,8}$/.test(x)); };
export function findSensitive(obj, path = '$', out = []) {
  if (Array.isArray(obj)) obj.forEach((v, i) => findSensitive(v, `${path}[${i}]`, out));
  else if (obj && typeof obj === 'object') {
    for (const [k, v] of Object.entries(obj)) {
      if (SENSITIVE_KEYS.has(k.toLowerCase().replace(/-/g, '_')) && ![null, '', '[REDACTED]'].includes(v)) out.push(`${path}.${k}`);
      else findSensitive(v, `${path}.${k}`, out);
    }
  } else if (typeof obj === 'string' && (bareMnemonic(obj) || SENSITIVE_TEXT.some(re => re.test(obj)))) out.push(path);
  return out;
}

// ---------- validation ----------
export function validateFeedV1(feed, { schema, allowFixtures = false, requirePublic = false } = {}) {
  if (!schema) return ['feed schema not available'];
  const p = schemaProblems(feed, schema);
  if (p.length) return p;
  try {
    return semanticProblems(feed, { allowFixtures, requirePublic });
  } catch (e) {
    // A schema-valid document must never crash the reader: refuse it, as the
    // producer's validate_feed does. Never a reason to display anything.
    return [`feed refused: internally inconsistent (${e?.constructor?.name || 'Error'})`];
  }
}

function semanticProblems(feed, { allowFixtures, requirePublic }) {
  const p = [];
  const isPublic = feed.projection === PUBLIC_PROJECTION;
  if (requirePublic && !isPublic) p.push('not a public projection (projection must be public_confirmed)');
  const entriesAll = [];
  const deployments = new Map(feed.deployments.map(d => [d.run_id, d]));
  if (deployments.size !== feed.deployments.length) p.push('deployments: duplicate run_id');
  for (const d of feed.deployments) {
    const roles = Object.keys(d.contracts);
    if ((d.status === 'not_deployed') !== (roles.length === 0)) p.push(`deployment ${d.run_id}: status ${d.status} contradicts its contracts`);
    if (['deployed_unverified', 'verified', 'bootstrapped'].includes(d.status) && !jsonEqual(roles.slice().sort(), COMPLETE_ROLES)) p.push(`deployment ${d.run_id}: a complete deployment lists the four roles`);
    for (const [role, c] of Object.entries(d.contracts)) {
      if (!validContractStrKey(c.contract_id)) p.push(`deployment ${d.run_id}.${role}: invalid contract id`);
      else if (c.explorer_url !== EXPLORER.contract(c.contract_id)) p.push(`deployment ${d.run_id}.${role}: explorer_url is not canonical for its id`);
    }
  }
  for (const s of feed.scenarios) {
    let hasNetwork = false;
    for (const step of s.steps) {
      const label = `scenario ${s.id} step ${step.n}`;
      const off = OFFCHAIN_OPS.includes(step.operation);
      if (step.executable === off) p.push(`${label}: executable flag contradicts the operation`);
      if (off !== (step.expected_result === 'signed_offchain')) p.push(`${label}: expected_result contradicts the operation`);
      const ids = step.evidence.map(e => e.evidence_id);
      if (new Set(ids).size !== ids.length) p.push(`${label}: duplicate evidence`);
      for (const e of step.evidence) {
        entriesAll.push(e);
        const cls = e.evidence_class;
        if (isPublic && !TX_CLASSES.includes(cls)) p.push(`${label}: public projection carries non-terminal class ${cls}`);
        if (s.profile === 'local_only' && NETWORK_CLASSES.includes(cls)) p.push(`${label}: scenario is local_only; network evidence not allowed`);
        hasNetwork ||= NETWORK_CLASSES.includes(cls);
        if (!RESULTS_BY_CLASS[cls].includes(e.result)) p.push(`${label}: ${cls} cannot have result ${e.result}`);
        if ((e.result === 'rejected') !== (e.rejection_category !== null)) p.push(`${label}: rejection_category only (and always) for rejected results`);
        if (TX_CLASSES.includes(cls)) {
          if (!(e.tx_hash && e.ledger)) p.push(`${label}: ${cls} needs tx_hash and ledger`);
          else if (e.explorer_url !== EXPLORER.tx(e.tx_hash)) p.push(`${label}: explorer_url must be the canonical link of tx_hash`);
        } else {
          for (const f of NO_INCLUSION_FIELDS) if (e[f] !== null) p.push(`${label}: ${cls} must not carry ${f} (no inclusion)`);
        }
        if (SUBMISSION_BY_CLASS[cls]) {
          if (!SUBMISSION_BY_CLASS[cls].includes(e.submission_status)) p.push(`${label}: ${cls} requires a matching submission_status`);
        } else if (e.submission_status !== null && !TX_CLASSES.includes(cls)) p.push(`${label}: ${cls} must not carry a submission_status`);
        if (NO_AFTER_STATE.includes(cls) && e.state_after !== null) p.push(`${label}: ${cls} cannot report a state after`);
        if (e.fixture && !feed.provenance_summary.contains_fixtures) p.push('fixture evidence present but provenance_summary.contains_fixtures is false');
        if (step.actor !== null && e.actor !== step.actor) p.push(`${label}: evidence actor ${e.actor} is not the step actor ${step.actor}`);
        if (step.mandate_id !== null && ![null, step.mandate_id].includes(e.mandate_id)) p.push(`${label}: evidence mandate ${e.mandate_id} is not the step mandate`);
        if (step.sequence !== null && ![null, step.sequence].includes(e.sequence)) p.push(`${label}: evidence sequence ${e.sequence} is not the step sequence`);
        if (e.matches_expectation !== matches(e, step)) p.push(`${label}: matches_expectation is not derived from result and expectation`);
      }
      if (step.observed !== null && !entryById(step, step.observed.evidence_id)) p.push(`${label}: observed references an evidence entry that does not exist`);
      if (!jsonEqual(step.observed, observed(step.evidence))) p.push(`${label}: observed is not the strongest latest evidence`);
    }
    const byN = new Map(s.steps.map(st => [st.n, st]));
    for (const step of s.steps) {
      if (step.ordering_verified !== ordering(step, byN)) p.push(`scenario ${s.id} step ${step.n}: ordering_verified is not derived from the ledgers`);
      if (step.order_binding_verified !== orderBinding(step, s.steps)) p.push(`scenario ${s.id} step ${step.n}: order_binding_verified is not derived from the evidence`);
    }
    const summary = summarise(s.steps, isPublic);
    for (const key of ['status', 'coverage', 'expectation']) if (!jsonEqual(s[key], summary[key])) p.push(`scenario ${s.id}: ${key} is not derived from its steps`);
    if (hasNetwork) {
      if (!deployments.has(s.run_id)) p.push(`scenario ${s.id}: network evidence without a listed deployment run`);
      else if (!['verified', 'bootstrapped'].includes(deployments.get(s.run_id).status)) p.push(`scenario ${s.id}: deployment run ${s.run_id} is not verified`);
    } else if (s.run_id !== null || s.isolation !== null) p.push(`scenario ${s.id}: run_id/isolation only apply to network evidence`);
  }
  const summary = provenanceSummary(entriesAll);
  if (!jsonEqual(feed.provenance_summary, summary)) p.push('provenance_summary is not derived from the evidence entries');
  const kind = !entriesAll.length ? 'empty' : summary.contains_fixtures ? 'fixture' : 'real';
  if (feed.feed_kind !== kind) p.push(`feed_kind must be ${kind}`);
  if (summary.contains_fixtures && !allowFixtures) p.push('feed contains fixture evidence (refused unless explicitly allowed)');
  const leaks = findSensitive(feed);
  if (leaks.length) p.push('sensitive data present at: ' + leaks.join(', '));
  return p;
}

// ---------- description for a future UI (never a public display by itself) ----------
// Expected results stay labelled as expectations; facts come only from evidence.
export function feedView(feed) {
  const verdict = m => (m === true ? 'matched' : m === false ? 'mismatched' : 'unevaluated');
  const describe = e => {
    const stage = stageOf(e);
    return {
      evidenceId: e.evidence_id,
      evidenceClass: e.evidence_class,
      stage,
      badge: 'feed.badge.' + e.evidence_class,
      attempt: e.attempt,
      result: e.result,
      rejectionCategory: e.rejection_category,
      verdict: verdict(e.matches_expectation),
      proof: stage === 'terminal' ? { txHash: e.tx_hash, ledger: e.ledger, explorerUrl: e.explorer_url } : null,
      submissionReference: stage === 'submission' || stage === 'uncertain' ? e.submission_tx_hash : null, // reference only, never linked
      signatureExpirationLedger: stage === 'prior_authorization' ? e.signature_expiration_ledger : null,
      fixture: e.fixture,
    };
  };
  return {
    schemaVersion: feed.schema_version,
    generatedAt: feed.generated_at,
    feedKind: feed.feed_kind,
    projection: feed.projection || 'technical',
    empty: feed.provenance_summary.evidence_count === 0,
    parameters: { ...feed.parameters }, // decimal strings, never converted to Number
    scenarios: feed.scenarios.map(s => ({
      id: s.id,
      title: s.title,
      profile: s.profile || 'testnet',
      status: s.status,
      runId: s.run_id,
      sharedRun: s.isolation === 'shared_run',
      coverage: { ...s.coverage },
      expectation: { ...s.expectation },
      steps: s.steps.map(st => {
        const found = st.observed ? entryById(st, st.observed.evidence_id) : null;
        const obs = found ? describe(found) : null; // validated feeds always find it
        const alerts = [];
        if (obs && obs.verdict === 'mismatched') alerts.push('mismatch');
        if (st.ordering_verified === false) alerts.push('ordering-not-verified');
        if (st.order_binding_verified === false) alerts.push('order-binding-failed');
        return {
          n: st.n,
          operation: st.operation,
          actor: st.actor,
          mandateId: st.mandate_id,
          sequence: st.sequence,
          amount: st.amount,
          expectation: { result: st.expected_result, reason: st.expected_reason },
          observed: obs, // null = "no evidence", never filled from the expectation
          attempts: st.evidence.map(describe),
          orderingVerified: st.ordering_verified,
          orderBindingVerified: st.order_binding_verified,
          alerts,
        };
      }),
    })),
  };
}
