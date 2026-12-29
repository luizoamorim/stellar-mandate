// Converts the Testnet runner's evidence.json (schema mandate.run/v1) into the
// receipts file for the reviewer to check. Only public fields are copied; the
// run's PRIVATE-* files and journal are never read.
//
//   node tools/from-run.mjs <evidence.json> --commit <40 hex> --confirmed-at <UTC> \
//        --confirmed-by Codex-A [--repro <github url>] > receipts.json
//
// Run it only after the reviewer verified the run against the network. It
// refuses synthetic runs and unfinished scenarios, and invents no value:
// times the run did not record stay null.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { receiptProblems, RECEIPTS_SCHEMA, PASSPHRASE, CONTRACTS, WASM_V2 } from '../js/receipts.js';

const STEP = {
  control: { nova_50_a: 'B1', ember_50: 'B2', ember_presigned_50: 'B4', nova_50_b: 'B5' },
  revocation: { nova_50_a: 'C1', ember_50: 'C2', revoke_2: 'C4', ember_presigned_after_revoke: 'C5', nova_50_after_revoke: 'C6' },
};
const SETUP = { set_eligible_holder: '0.1', set_eligible_atlas: '0.2', set_eligible_vega: '0.3', mint_1000: '0.4', approve_400: '0.5', issue_1: '0.6', issue_2: '0.7' };
const PREFIX = { control: 'B', revocation: 'C' };
const EVENTS = /^(mandate_[a-z_]+|transfer|approve|mint)$/;

export function fromRun(run, { commit, confirmedAt, confirmedBy, repro = null }) {
  if (run.schema !== 'mandate.run/v1') throw new Error('not a mandate.run/v1 file');
  if (run.mode !== 'testnet') throw new Error(`refusing a non-Testnet run (mode=${run.mode})`);
  if (run.network_passphrase !== PASSPHRASE) throw new Error('not the Testnet passphrase');
  const out = { uploads: [], contracts: [], operations: [], states: [] };
  let prior = 'not_verified';
  for (const sc of run.scenarios) {
    const name = sc.name;
    if (!STEP[name]) throw new Error(`unknown scenario ${name}`);
    if (sc.verdict !== 'PASS') throw new Error(`${name}: the run did not finish; write the receipts by hand from what was confirmed`);
    const stepOf = label => STEP[name][label] ?? (SETUP[label] && PREFIX[name] + SETUP[label]);
    for (const t of sc.transactions) {
      const label = t.step.slice(name.length + 1);
      const at = { txHash: t.hash, ledger: t.ledger };
      const role = label.replace(/^(upload|deploy)_/, '');
      if (label.startsWith('upload_') && CONTRACTS.includes(role)) out.uploads.push({ name: role, wasmSha256: WASM_V2[role], ...at, closedAt: null });
      else if (label.startsWith('deploy_') && CONTRACTS.includes(role)) out.contracts.push({ scenario: name, name: role, contractId: sc.contracts[role], wasmSha256: run.wasm_sha256[role], ...at, closedAt: null });
      else {
        const step = stepOf(label);
        if (!step) throw new Error(`${name}: unknown step ${label}`);
        const events = (t.events ?? []).map(e => String(e.topics?.[0])).filter(e => EVENTS.test(e));
        out.operations.push({ scenario: name, step, result: t.status === 'SUCCESS' ? 'success' : 'failed', ...at, observedAt: null, errorCode: null, events: t.status === 'SUCCESS' ? events : [] });
      }
    }
    if (name === 'revocation' && sc.checks.some(c => c.ok && /Gate #10/.test(c.check))) {
      out.operations.push({ scenario: name, step: 'C5', result: 'simulation_refused', txHash: null, ledger: null, observedAt: null, errorCode: 10, events: [] });
    }
    if (name === 'revocation') {
      const p = sc.presigned ?? {};
      if (p.ed25519_verified === true && p.enforce_simulation_while_active === 'success' && p.forged_signature === 'refused') prior = 'verified';
    }
    for (const v of sc.vectors) {
      const afterStep = stepOf(v.after);
      if (!afterStep) continue; // bootstrap and re-reads are not journey steps
      out.states.push({ scenario: name, afterStep, ledger: null, observedAt: null, holder: String(v.holder), atlas: String(v.atlas), allowance: String(v.allowance), novaSpent: String(v.spent_nova), novaSeq: String(v.seq_nova), emberSpent: String(v.spent_ember), emberSeq: String(v.seq_ember) });
    }
  }
  const index = { schema: RECEIPTS_SCHEMA, network: 'testnet', passphrase: PASSPHRASE, sourceCommit: commit, confirmedBy, confirmedAt, reproductionUrl: repro, priorAuthorizationCheck: prior, ...out };
  const problems = receiptProblems(index);
  if (problems.length) throw new Error('receipts refused:\n  ' + problems.join('\n  '));
  return index;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [file, ...rest] = process.argv.slice(2);
  const opt = n => { const i = rest.indexOf(n); return i < 0 ? undefined : rest[i + 1]; };
  try {
    const index = fromRun(JSON.parse(readFileSync(file, 'utf8')), { commit: opt('--commit'), confirmedAt: opt('--confirmed-at'), confirmedBy: opt('--confirmed-by'), repro: opt('--repro') ?? null });
    console.log(JSON.stringify(index, null, 2));
  } catch (e) {
    console.error(e.message);
    process.exit(1);
  }
}
