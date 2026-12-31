// Rewrites the repository statements that say "nothing is on Testnet" once a
// reviewer-confirmed receipts index exists. Each statement is replaced by text
// derived only from what the index contains: uploads, instances and the steps
// that have a receipt. Nothing is claimed beyond the index.
//
// Every anchor must occur exactly once. If any anchor is missing or repeated,
// nothing is written. With no receipts this module is never called, so the
// documentation keeps saying that nothing has been deployed.
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { CONTRACTS, STEPS, localOnly } from '../js/receipts.js';

const NAMES = { demo_identity: 'Demo Identity', mandate_gate: 'Mandate Gate', executor: 'Executor', rwa_token: 'RWA Token' };
const SCENARIO = { control: 'control', revocation: 'selective revocation' };
const list = items => (items.length < 2 ? items.join('') : `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`);

// What the index shows, counted only from confirmed rows.
export function coverage(x) {
  const uploaded = CONTRACTS.filter(n => x.uploads.some(u => u.name === n));
  const instances = x.contracts.length;
  const scenarios = Object.keys(STEPS)
    .map(s => ({ s, steps: x.operations.filter(o => o.scenario === s && o.txHash).length }))
    .filter(r => r.steps > 0);
  return { uploaded, instances, scenarios };
}

// One plain sentence about the Testnet state, from the index alone. Every row
// with a transaction hash is one confirmed transaction: code uploads, instance
// creations and contract invocations (the scenario steps).
export function summary(x) {
  const { uploaded, instances, scenarios } = coverage(x);
  const confirmed = [x.uploads, x.contracts, x.operations].reduce((n, rows) => n + rows.filter(r => r.txHash).length, 0);
  const parts = [];
  if (uploaded.length) parts.push(`${uploaded.length} of 4 contract Wasm modules uploaded (${list(uploaded.map(n => NAMES[n]))})`);
  if (instances) parts.push(`${instances} contract instance${instances === 1 ? '' : 's'} created`);
  for (const r of scenarios) parts.push(`${r.steps} contract invocation${r.steps === 1 ? '' : 's'} in the ${SCENARIO[r.s]} scenario`);
  const missing = [];
  if (!instances) missing.push('no contract instance has been created');
  if (!scenarios.length) missing.push('no scenario has run on Testnet');
  const notes = [];
  if (x.operations.some(o => o.step === 'C5' && o.result === 'simulation_refused')) notes.push("According to the demo run record, Ember's earlier order was refused in a simulation against the live Testnet state; it was never submitted and is not a transaction.");
  for (const sc of localOnly(x)) notes.push(`The ${SCENARIO[sc]} scenario was not run on Testnet; it is a local simulation only.`);
  return `On Stellar Testnet: ${confirmed} confirmed transaction${confirmed === 1 ? '' : 's'}: ${list(parts)}.${missing.length ? ` ${missing.join(' and ').replace(/^./, c => c.toUpperCase())} yet.` : ''}${notes.map(n => ' ' + n).join('')}`;
}

const REVIEW = 'confirmed by an internal reviewer (Codex-A), not an external audit';

export function docEdits(x) {
  const s = summary(x);
  const { instances, scenarios } = coverage(x);
  const edits = [
    ['README.md',
      'No verified deployment IDs or on-chain transaction receipts are available.',
      `${s} Every hash and ID is listed in [docs/TESTNET-RECEIPTS.md](docs/TESTNET-RECEIPTS.md), ${REVIEW}.`],
    ['README.md',
      '| The deployment workflow has been tested offline. The plan blocks network writes. Read-only network checks do not demonstrate contract execution. | None | No verified deployment IDs or on-chain transaction receipts. See the [evidence register](docs/TESTNET-EVIDENCE.md). |',
      `| Only the transactions listed in the receipts. Steps without a receipt were not run on Testnet. | Testnet accounts, no real assets | ${s} See the [receipts](docs/TESTNET-RECEIPTS.md). |`],
    ['README.md',
      '- **Not deployed.** There is no Testnet or Mainnet evidence yet. The [evidence register](docs/TESTNET-EVIDENCE.md) lists exactly what a deployment must record. Its entries stay pending until observed on the network.',
      `- **Testnet only.** ${s} There is no Mainnet deployment. Anything not listed in the [receipts](docs/TESTNET-RECEIPTS.md) stays pending in the [evidence register](docs/TESTNET-EVIDENCE.md).`],
    ['README.md',
      '- [Testnet evidence register](docs/TESTNET-EVIDENCE.md)',
      '- [Testnet receipts](docs/TESTNET-RECEIPTS.md) and [evidence register](docs/TESTNET-EVIDENCE.md)'],
    ['SECURITY.md',
      'It has not been audited and is not deployed.',
      'It has not been audited. It runs only on Stellar Testnet, as listed in [the receipts](docs/TESTNET-RECEIPTS.md), and is not deployed on Mainnet.'],
    ['docs/README.md',
      '| The register for future network evidence. It is currently empty. |',
      '| The register for network evidence. Confirmed receipts are in [TESTNET-RECEIPTS.md](TESTNET-RECEIPTS.md). |'],
    ['docs/TESTNET-EVIDENCE.md',
      '**No deployment has been made, and no network observation is recorded here.**',
      `**Confirmed receipts are listed in [TESTNET-RECEIPTS.md](TESTNET-RECEIPTS.md). ${s} Every entry below that is not in that list remains pending.**`],
  ];
  if (instances) {
    edits.push(['README.md',
      '**Deployment order (planned, not executed).**',
      '**Deployment order** (the Testnet instances are listed in [the receipts](docs/TESTNET-RECEIPTS.md)).']);
  }
  if (scenarios.length) {
    edits.push(['README.md',
      'The table distinguishes two local environments from the planned Testnet demonstration.',
      'The table distinguishes two local environments from the Testnet receipts.']);
  }
  return edits.map(([file, from, to]) => ({ file, from, to }));
}

// Checks every anchor and returns the new file contents. Writes nothing.
export function planDocs(root, x) {
  const files = new Map();
  const problems = [];
  for (const e of docEdits(x)) {
    const text = files.get(e.file) ?? readFileSync(join(root, e.file), 'utf8');
    const count = text.split(e.from).length - 1;
    if (count !== 1) { problems.push(`${e.file}: anchor found ${count} times: ${e.from.slice(0, 60)}…`); continue; }
    files.set(e.file, text.replace(e.from, () => e.to));
  }
  if (problems.length) throw new Error('documentation not updated:\n  ' + problems.join('\n  '));
  return files;
}

export function writeDocs(root, files) {
  for (const [file, text] of files) writeFileSync(join(root, file), text);
  return [...files.keys()];
}
