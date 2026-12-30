// Static Testnet receipts: strict validation and markup. No network access and
// no DOM. An index that breaks any rule is not displayed at all.
import { validContractStrKey, validUtcTimestamp } from './adapters/testnet-format.js';

export const RECEIPTS_SCHEMA = 'mandate.testnet.receipts/1';
export const PASSPHRASE = 'Test SDF Network ; September 2015';
export const CONFIRMERS = ['Codex-A'];
export const CONTRACTS = ['demo_identity', 'mandate_gate', 'executor', 'rwa_token'];
export const WASM_V2 = {
  demo_identity: '16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917',
  mandate_gate: 'f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84',
  executor: 'ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f',
  rwa_token: '60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3',
};
const SETUP = ['0.1', '0.2', '0.3', '0.4', '0.5', '0.6', '0.7'];
export const STEPS = {
  control: [...SETUP, '1', '2', '4', '5'].map(s => 'B' + s),
  revocation: [...SETUP, '1', '2', '4', '5', '6'].map(s => 'C' + s),
};
export const RESULTS = ['success', 'failed', 'refused_before_inclusion', 'simulation_refused'];
export const VALUES = ['holder', 'atlas', 'allowance', 'novaSpent', 'novaSeq', 'emberSpent', 'emberSeq'];
const IN_LEDGER = ['success', 'failed'];

const HEX64 = /^[0-9a-f]{64}$/;
const isHash = v => typeof v === 'string' && HEX64.test(v);
const isLedger = v => Number.isInteger(v) && v > 0 && v < 2 ** 32;
const isTime = v => validUtcTimestamp(v);
// Times may be unrecorded (the ledger number dates a transaction); never guessed.
const isTimeOrNull = v => v === null || isTime(v);
const REPRO = /^https:\/\/github\.com\/luizoamorim\/stellar-mandate\/(blob|tree)\/[A-Za-z0-9._\/-]+(#[A-Za-z0-9._-]+)?$/;

// Exact key sets: an unknown key is an error, so nothing unreviewed travels.
function shape(o, where, keys, errors) {
  if (!o || typeof o !== 'object' || Array.isArray(o)) { errors.push(`${where}: not an object`); return false; }
  for (const k of Object.keys(o)) if (!keys.includes(k)) errors.push(`${where}: unknown key ${k}`);
  for (const k of keys) if (!(k in o)) errors.push(`${where}: missing key ${k}`);
  return true;
}
function list(v, where, errors) {
  if (Array.isArray(v)) return v;
  errors.push(`${where}: not a list`);
  return [];
}

export function receiptProblems(x) {
  const errors = [];
  const bad = (cond, msg) => { if (cond) errors.push(msg); };
  const top = ['schema', 'network', 'passphrase', 'sourceCommit', 'confirmedBy', 'confirmedAt', 'reproductionUrl', 'priorAuthorizationCheck', 'uploads', 'contracts', 'operations', 'states'];
  if (!shape(x, 'index', top, errors)) return errors;
  bad(x.schema !== RECEIPTS_SCHEMA, 'schema');
  bad(x.network !== 'testnet', 'network: only testnet');
  bad(x.passphrase !== PASSPHRASE, 'passphrase: not the Testnet passphrase');
  bad(!/^[0-9a-f]{40}$/.test(x.sourceCommit), 'sourceCommit');
  bad(!CONFIRMERS.includes(x.confirmedBy), 'confirmedBy: not a confirming reviewer');
  bad(!isTime(x.confirmedAt), 'confirmedAt');
  bad(x.reproductionUrl !== null && !(typeof x.reproductionUrl === 'string' && REPRO.test(x.reproductionUrl) && !x.reproductionUrl.includes('..')), 'reproductionUrl');
  bad(!['verified', 'not_verified'].includes(x.priorAuthorizationCheck), 'priorAuthorizationCheck');

  const txs = new Set();
  const tx = (h, where) => {
    bad(!isHash(h), `${where}: transaction hash`);
    bad(txs.has(h), `${where}: transaction hash used twice`);
    txs.add(h);
  };
  const seen = new Set();
  const once = k => { bad(seen.has(k), `${k}: listed twice`); seen.add(k); };

  for (const [i, u] of list(x.uploads, 'uploads', errors).entries()) {
    const w = `uploads[${i}]`;
    if (!shape(u, w, ['name', 'wasmSha256', 'txHash', 'ledger', 'closedAt'], errors)) continue;
    bad(!CONTRACTS.includes(u.name), `${w}: name`);
    bad(u.wasmSha256 !== WASM_V2[u.name], `${w}: not the reviewed v2 Wasm`);
    tx(u.txHash, w);
    bad(!isLedger(u.ledger) || !isTimeOrNull(u.closedAt), `${w}: ledger or time`);
    once(`upload ${u.name}`);
  }
  const ids = new Set();
  for (const [i, c] of list(x.contracts, 'contracts', errors).entries()) {
    const w = `contracts[${i}]`;
    if (!shape(c, w, ['scenario', 'name', 'contractId', 'wasmSha256', 'txHash', 'ledger', 'closedAt'], errors)) continue;
    bad(!['control', 'revocation', 'shared'].includes(c.scenario), `${w}: scenario`);
    bad(!CONTRACTS.includes(c.name), `${w}: name`);
    bad(!validContractStrKey(c.contractId), `${w}: contract ID checksum`);
    bad(ids.has(c.contractId), `${w}: contract ID used twice`);
    ids.add(c.contractId);
    bad(c.wasmSha256 !== WASM_V2[c.name], `${w}: installed code is not the reviewed v2 Wasm`);
    tx(c.txHash, w);
    bad(!isLedger(c.ledger) || !isTimeOrNull(c.closedAt), `${w}: ledger or time`);
    once(`instance ${c.scenario} ${c.name}`);
  }
  for (const [i, o] of list(x.operations, 'operations', errors).entries()) {
    const w = `operations[${i}]`;
    if (!shape(o, w, ['scenario', 'step', 'result', 'txHash', 'ledger', 'observedAt', 'errorCode', 'events'], errors)) continue;
    bad(!STEPS[o.scenario]?.includes(o.step), `${w}: step does not belong to the scenario`);
    bad(!RESULTS.includes(o.result), `${w}: result`);
    bad(!isTimeOrNull(o.observedAt), `${w}: observedAt`);
    bad(o.errorCode !== null && !(Number.isInteger(o.errorCode) && o.errorCode > 0), `${w}: errorCode`);
    bad(o.result === 'success' && o.errorCode !== null, `${w}: a success has no error code`);
    if (IN_LEDGER.includes(o.result)) {
      tx(o.txHash, w);
      bad(!isLedger(o.ledger), `${w}: ledger`);
    } else bad(o.txHash !== null || o.ledger !== null, `${w}: a refusal outside the ledger has no hash or ledger`);
    const ev = list(o.events, `${w}.events`, errors);
    bad(!ev.every(e => typeof e === 'string' && /^[a-z_]{2,32}$/.test(e)), `${w}: event names`);
    bad(o.result !== 'success' && ev.length > 0, `${w}: only a success emits events`);
    // A refusal shown in simulation may sit beside the FAILED transaction of the same step.
    once(`step ${o.step} ${IN_LEDGER.includes(o.result) ? 'in ledger' : 'outside'}`);
  }
  for (const [i, s] of list(x.states, 'states', errors).entries()) {
    const w = `states[${i}]`;
    if (!shape(s, w, ['scenario', 'afterStep', 'ledger', 'observedAt', ...VALUES], errors)) continue;
    bad(!STEPS[s.scenario]?.includes(s.afterStep), `${w}: afterStep`);
    bad((s.ledger !== null && !isLedger(s.ledger)) || !isTimeOrNull(s.observedAt), `${w}: ledger or time`);
    for (const k of VALUES) bad(s[k] !== null && !(typeof s[k] === "string" && /^(0|[1-9]\d{0,38})$/.test(s[k])), `${w}: ${k}`);
    once(`state after ${s.afterStep}`);
  }
  bad(!x.uploads?.length && !x.contracts?.length && !x.operations?.length, 'index: empty, use null');
  return errors;
}

// Scenarios that have no Testnet operation, state or own instance in the index.
export const localOnly = x => (x.operations.length ? ['control', 'revocation'].filter(s => !x.operations.some(o => o.scenario === s) && !x.states.some(v => v.scenario === s) && !x.contracts.some(c => c.scenario === s)) : []);

// The index to display, or null.
export const confirmedReceipts = x => (x && receiptProblems(x).length === 0 ? x : null);

const EXPLORER = 'https://stellar.expert/explorer/testnet/';
export const txUrl = h => `${EXPLORER}tx/${h}`;
export const contractUrl = id => `${EXPLORER}contract/${id}`;
export const commitUrl = c => `https://github.com/luizoamorim/stellar-mandate/tree/${c}`;

// `t` translates, `esc` escapes. Every value was validated above.
export function receiptsMarkup(x, t, esc) {
  const link = (url, text) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>`;
  const when = s => esc(s.replace('T', ' ').replace(/(\.\d+)?Z$/, ' UTC'));
  const item = (title, tag, lines) => `<li><p class="rc-title"><b>${title}</b>${tag}</p>${lines.map(l => `<p class="mono rc-line">${l}</p>`).join('')}</li>`;
  const at = (ledger, time) => [ledger === null ? '' : `${esc(t('rc.ledger'))} ${esc(ledger)}`, time === null ? '' : when(time)].filter(Boolean).join(' · ');
  const group = (title, items) => (items.length ? `<h4 class="field-label">${esc(title)}</h4><ul class="rc-list">${items.join('')}</ul>` : '');
  const names = { demo_identity: 'Demo Identity', mandate_gate: 'Mandate Gate', executor: 'Executor', rwa_token: 'RWA Token' };
  const name = n => names[n];

  const meta = [
    `${esc(t('rc.network'))}: ${esc(x.passphrase)}`,
    `${esc(t('rc.source'))}: ${link(commitUrl(x.sourceCommit), x.sourceCommit)}`,
    `${esc(t('rc.confirmed'))}: ${when(x.confirmedAt)}`,
  ];
  let html = `<p class="hint">${esc(t('rc.lead'))}</p><div class="rc-meta">${meta.map(m => `<p class="mono rc-line">${m}</p>`).join('')}`;
  html += `<p class="rc-line">${x.reproductionUrl ? link(x.reproductionUrl, t('rc.repro')) : esc(t('rc.repro.none'))}</p></div>`;

  for (const scenario of ['shared', 'control', 'revocation']) {
    html += group(
      `${t('rc.contracts')} · ${t('rc.s.' + scenario)}`,
      x.contracts.filter(c => c.scenario === scenario).map(c => item(name(c.name), '', [
        link(contractUrl(c.contractId), c.contractId),
        `Wasm SHA-256 ${esc(c.wasmSha256)}`,
        `${esc(t('rc.tx'))} ${link(txUrl(c.txHash), c.txHash)}`,
        at(c.ledger, c.closedAt),
      ])),
    );
  }
  html += group(t('rc.uploads'), x.uploads.map(u => item(name(u.name), '', [
    `Wasm SHA-256 ${esc(u.wasmSha256)}`, `${esc(t('rc.tx'))} ${link(txUrl(u.txHash), u.txHash)}`, at(u.ledger, u.closedAt),
  ])));

  for (const scenario of ['control', 'revocation']) {
    const ops = x.operations.filter(o => o.scenario === scenario).sort((a, b) => STEPS[scenario].indexOf(a.step) - STEPS[scenario].indexOf(b.step));
    html += group(`${t('rc.journey')} · ${t('rc.s.' + scenario)}`, ops.map(o => {
      const lines = [];
      if (o.txHash) lines.push(`${esc(t('rc.tx'))} ${link(txUrl(o.txHash), o.txHash)}`, at(o.ledger, o.observedAt));
      else lines.push([esc(t('rc.noledger')), o.observedAt === null ? '' : when(o.observedAt)].filter(Boolean).join(' · '));
      if (o.errorCode !== null) lines.push(`${esc(t('rc.error'))} ${esc(o.errorCode)}`);
      if (o.events.length) lines.push(`${esc(t('rc.events'))}: ${esc(o.events.join(', '))}`);
      const tag = `<span class="rc-result ${o.result === 'success' ? 'ok' : 'no'}">${esc(t('rc.r.' + o.result))}</span>`;
      return item(`${esc(o.step)} · ${esc(t('rc.step.' + (/^[BC][45]$/.test(o.step) ? o.step : o.step.slice(1))))}`, tag, lines);
    }));
    html += group(`${t('rc.values')} · ${t('rc.s.' + scenario)}`, x.states.filter(s => s.scenario === scenario).map(s => item(
      `${esc(t('rc.after'))} ${esc(s.afterStep)}`, '',
      [VALUES.map(k => `${esc(t('rc.v.' + k))} <b>${s[k] === null ? esc(t('rc.unobserved')) : esc(s[k])}</b>`).join(' · '), at(s.ledger, s.observedAt)].filter(Boolean),
    )));
  }
  if (x.operations.some(o => o.step === 'C5')) html += `<p class="hint">${esc(t('rc.c3'))}</p><p class="hint">${esc(t('rc.prior.' + x.priorAuthorizationCheck))}</p>`;
  // A scenario with no Testnet row at all is named as local simulation, never left implicit.
  for (const s of localOnly(x)) html += `<p class="hint">${esc(t('rc.local.' + s))}</p>`;
  return html;
}
