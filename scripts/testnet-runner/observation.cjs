#!/usr/bin/env node
// Dated snapshot of the public Testnet record of a run, and an offline replay of `mandate.cjs verify` on it.
//   capture evidence.json OUT.json [HASH...]   read-only: getNetwork, getHealth, getLatestLedger, getTransaction,
//                                               getLedgerEntries, simulateTransaction. Never signs or sends.
//                                               Extra HASHes are stored as status and ledger only, without XDR.
//   replay OUT.json evidence.json              no network: runs the unchanged verifyRun of mandate.cjs against the
//                                               stored RPC answers, after checking that each stored envelope hashes
//                                               to its transaction hash and that each stored code matches its hash.
// The snapshot documents what the public RPC answered during the capture. The answers can span several ledgers, so it is
// not an atomic snapshot; each answer keeps its own latestLedger. The transaction hash covers the transaction body, not
// the envelope signatures, and the replay verifies no signature. It is not a proof of inclusion.
'use strict';
const fs = require('node:fs'), nodeCrypto = require('node:crypto');
const M = require('./mandate.cjs');
const S = require(process.env.MANDATE_SDK || '@stellar/stellar-sdk');
const x = S.xdr;
const RPC_URL = 'https://soroban-testnet.stellar.org';
const SCHEMA = 'mandate-testnet-observation/1';
const check = (ok, what) => { if (!ok) throw new Error(what); };
const sha = (b) => nodeCrypto.createHash('sha256').update(b).digest('hex');
const envelopeHash = (b64) => Buffer.from(S.TransactionBuilder.fromXDR(b64, M.PASSPHRASE).hash()).toString('hex');
const plain = (v) => JSON.parse(JSON.stringify(v, (_, y) => (typeof y === 'bigint' ? y.toString() : y)));

// the views of verifyRun, plus the two grants and the supply; built exactly as verifyRun builds them
function views(sc) {
  const G = sc.identities, C = sc.contracts;
  return [
    ['rwa_token', 'balance', { owner: G.holder }], ['rwa_token', 'balance', { owner: G.atlas }],
    ['rwa_token', 'allowance', { owner: G.holder, spender: C.executor }], ['rwa_token', 'total_supply', {}],
    ['mandate_gate', 'state', { id: 1 }], ['mandate_gate', 'state', { id: 2 }],
    ['mandate_gate', 'grant', { id: 1 }], ['mandate_gate', 'grant', { id: 2 }],
  ];
}
const viewTx = (sc, role, fn, args) => new S.TransactionBuilder(new S.Account(sc.identities.holder, '0'), { fee: '1000', networkPassphrase: M.PASSPHRASE })
  .addOperation(S.Operation.invokeContractFunction({ contract: sc.contracts[role], function: fn, args: M.loadWasm()[role].spec.funcArgsToScVals(fn, args) }))
  .setTimeout(120).build();
const opKey = (tx) => tx.toEnvelope().value.tx.operations[0].body.toXDR('base64');

function touchedKeys(metaB64) {
  const keys = [];
  for (const op of x.TransactionMeta.fromXDR(metaB64, 'base64').value.operations) for (const ch of op.changes) {
    if (ch.type === 'ledgerEntryRemoved') { keys.push(ch.removed); continue; }
    const d = ch[ch.type.slice('ledgerEntry'.length).toLowerCase()].data;
    if (d.type === 'contractData') {
      const c = d.contractData;
      keys.push(x.LedgerKey.contractData(new x.LedgerKeyContractData({ contract: c.contract, key: c.key, durability: c.durability })));
    } else if (d.type === 'contractCode') keys.push(x.LedgerKey.contractCode(new x.LedgerKeyContractCode({ hash: d.contractCode.hash })));
  }
  return keys.filter((k) => ['contractData', 'contractCode'].includes(k.type));
}
function describe(key) {
  if (key.type === 'contractCode') return { kind: 'code', wasm_sha256: Buffer.from(key.contractCode.hash.value ?? key.contractCode.hash).toString('hex') };
  const d = key.contractData, instance = d.key.type === 'scvLedgerKeyContractInstance';
  return { kind: instance ? 'instance' : 'data', contract: S.Address.fromScAddress(d.contract).toString(), data_key: instance ? 'instance' : plain(S.scValToNative(d.key)), durability: d.durability.name };
}

async function capture(evFile, outFile, extra) {
  check(evFile && outFile, 'usage: observation.cjs capture evidence.json OUT.json [HASH...]');
  check(!fs.existsSync(outFile), 'output file already exists: ' + outFile);
  const evBytes = fs.readFileSync(evFile), ev = JSON.parse(evBytes);
  const server = new S.rpc.Server(RPC_URL);
  const network = await server.getNetwork();
  check(network.passphrase === M.PASSPHRASE, 'RPC is not Stellar Testnet');
  const out = { schema: SCHEMA, note: 'Raw answers of the public Testnet RPC, collected from latest_ledger onwards. They can span several ledgers and are not an atomic snapshot; each answer reports its own latestLedger. Not a proof of inclusion.', rpc: RPC_URL,
    observed_at: new Date().toISOString(), network, health: await server.getHealth(), latest_ledger: (({ id, sequence, protocolVersion, closeTime }) => ({ id, sequence, protocolVersion, closeTime }))(await server.getLatestLedger()),
    evidence_sha256: sha(evBytes), transactions: [], other_transactions: [], ledger_entries: null, views: [] };
  const keys = new Map();
  for (const hash of Object.values(ev.wasm_sha256 ?? {})) {
    const k = x.LedgerKey.contractCode(new x.LedgerKeyContractCode({ hash: Buffer.from(hash, 'hex') })); keys.set(k.toXDR('base64'), k);
  }
  for (const sc of ev.scenarios) {
    for (const t of sc.transactions) {
      const raw = await server._getTransaction(t.hash);
      check(raw.status === 'SUCCESS', `${t.step}: RPC says ${raw.status}`);
      out.transactions.push({ step: t.step, hash: t.hash, raw });
      for (const k of touchedKeys(raw.resultMetaXdr)) keys.set(k.toXDR('base64'), k);
    }
    for (const [role, fn, args] of views(sc)) {
      const tx = viewTx(sc, role, fn, args), raw = await server._simulateTransaction(tx);
      const sim = S.rpc.parseRawSimulation(raw);
      out.views.push({ scenario: sc.name, contract: sc.contracts[role], fn, args, op_xdr: opKey(tx), result: S.rpc.Api.isSimulationError(sim) ? { error: sim.error } : plain(S.scValToNative(sim.result.retval)), raw });
    }
  }
  for (const hash of extra) {
    const raw = await server._getTransaction(hash);
    out.other_transactions.push({ hash, status: raw.status, ledger: raw.ledger, createdAt: raw.createdAt, latestLedger: raw.latestLedger, oldestLedger: raw.oldestLedger });
  }
  const list = [...keys.values()];
  const raw = await server._getLedgerEntries(...list);
  const found = new Map((raw.entries ?? []).map((e) => [e.key, e]));
  out.ledger_entries = { latestLedger: raw.latestLedger, entries: list.map((k) => ({ ...describe(k), key_xdr: k.toXDR('base64'), live: found.has(k.toXDR('base64')), raw: found.get(k.toXDR('base64')) ?? null })) };
  fs.writeFileSync(outFile, JSON.stringify(out, null, 2) + '\n', { flag: 'wx' });
  const live = out.ledger_entries.entries.filter((e) => e.live).length;
  console.log(`captured ${out.transactions.length} transactions, ${out.other_transactions.length} by status only, ${list.length} ledger entries (${live} live) and ${out.views.length} views, starting at ledger ${out.latest_ledger.sequence}`);
  for (const v of out.views) console.log(`  ${v.fn}(${Object.values(v.args).join(', ')}) = ${JSON.stringify(v.result)}`);
}

async function replay(obsFile, evFile) {
  check(obsFile && evFile, 'usage: observation.cjs replay OBSERVATION.json evidence.json');
  const obs = JSON.parse(fs.readFileSync(obsFile, 'utf8'));
  check(obs.schema === SCHEMA && obs.network.passphrase === M.PASSPHRASE, 'not a Testnet observation file');
  check(obs.evidence_sha256 === sha(fs.readFileSync(evFile)), 'the observation was taken for a different evidence file');
  const txs = new Map();
  for (const t of obs.transactions) {
    check(envelopeHash(t.raw.envelopeXdr) === t.hash, `${t.step}: stored envelope does not hash to ${t.hash}`);
    txs.set(t.hash, t.raw);
  }
  let codes = 0;
  for (const e of obs.ledger_entries.entries.filter((y) => y.kind === 'code' && y.live)) {
    check(sha(x.LedgerEntryData.fromXDR(e.raw.xdr, 'base64').contractCode.code) === e.wasm_sha256, 'stored code does not match its hash'); codes++;
  }
  const sims = new Map(obs.views.map((v) => [v.op_xdr, v.raw]));
  const offline = {
    getNetwork: async () => obs.network,
    getTransaction: (hash) => S.rpc.Server.prototype.getTransaction.call({ _getTransaction: async () => {
      check(txs.has(hash), 'transaction not in the observation: ' + hash); return txs.get(hash);
    } }, hash),
    simulateTransaction: async (tx) => { const k = opKey(tx); check(sims.has(k), 'view not in the observation'); return S.rpc.parseRawSimulation(sims.get(k)); },
  };
  const n = await M.verifyRun(evFile, offline);
  console.log(`replayed offline: ${n} stored envelopes hash to their transaction hashes; ${codes} stored codes match their hashes`);
  console.log(`observation: ledger ${obs.latest_ledger.sequence}, ${obs.observed_at}, ${obs.rpc}. This replays stored RPC answers; it is not a live read.`);
}

const [cmd, ...rest] = process.argv.slice(2);
(cmd === 'capture' ? capture(rest[0], rest[1], rest.slice(2)) : cmd === 'replay' ? replay(rest[0], rest[1])
  : Promise.reject(new Error('usage: observation.cjs capture evidence.json OUT.json [HASH...] | replay OBSERVATION.json evidence.json')))
  .catch((e) => { console.error('STOP: ' + e.message); process.exitCode = 1; });
