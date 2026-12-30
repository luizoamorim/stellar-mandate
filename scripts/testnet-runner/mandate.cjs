#!/usr/bin/env node
'use strict';
// Mandate Testnet runner. Commands: plan | run | verify   (offline tests: test.cjs)
// Stellar Testnet ONLY. `run` creates NEW throw-away identities held in memory.
const fs = require('node:fs'), path = require('node:path'), nodeCrypto = require('node:crypto');
const S = require(process.env.MANDATE_SDK || '@stellar/stellar-sdk');
const x = S.xdr;

const PASSPHRASE = 'Test SDF Network ; September 2015';
const RPC_URL = 'https://soroban-testnet.stellar.org';
const CONFIRM = 'TESTNET ONLY WITH NEW IDENTITIES';
const MAX_FEE = 100_000_000n;          // stroops, per transaction
const MAX_TOTAL = 600_000_000n;        // stroops, per run (sum of max fees)
const PRESIGN_LEDGERS = 180;           // validity of Ember's pre-signed entry
const WINDOW = 30;                     // ledger bound of every transaction
const MARGIN = 6;                      // sign/send only while newest ledger <= hi - MARGIN
const SETTLE = 5;                      // absence is decided only after hi + SETTLE
const MAX_READ_MS = 15_000;            // freshness read -> use
const SENDS = { revocation: 18, control: 19, both: 34 }; // hard caps of submissions; revocation is also capped per journey
const U1 = 'demo_identity';            // code uploaded and confirmed in U1: must already be on Testnet, never re-uploaded
const ORDER = ['demo_identity', 'mandate_gate', 'executor', 'rwa_token'];
const SALT = { demo_identity: 'identity', mandate_gate: 'gate', executor: 'executor', rwa_token: 'rwa-token' };
const PINNED = {
  demo_identity: '16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917',
  mandate_gate: 'f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84',
  executor: 'ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f',
  rwa_token: '60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3',
};
// [holder, atlas, allowance, spentNova, spentEmber, seqNova, seqEmber]
const EXPECTED = {
  control: [800n, 200n, 200n, 100n, 100n, 2n, 2n],
  revocation: [850n, 150n, 250n, 100n, 50n, 2n, 1n],
};

class Stop extends Error {}
const check = (ok, what) => { if (!ok) throw new Stop(what); };
const sha = (b) => nodeCrypto.createHash('sha256').update(b).digest();
const hex = (b) => Buffer.from(b).toString('hex');
const same = (a, b) => Buffer.from(a).equals(Buffer.from(b));
const plain = (v) => JSON.parse(JSON.stringify(v, (_, y) => (typeof y === 'bigint' ? y.toString() : y)));

function loadWasm(dir = path.join(__dirname, 'wasm')) {
  const out = {};
  for (const role of ORDER) {
    const bytes = fs.readFileSync(path.join(dir, role + '.wasm'));
    check(hex(sha(bytes)) === PINNED[role], 'wasm hash mismatch: ' + role);
    out[role] = { bytes, hash: sha(bytes), spec: S.contract.Spec.fromWasm(bytes) };
  }
  return out;
}
const address = (a) => new S.Address(a).toScAddress();
const saltFor = (ns, role) => sha(Buffer.from(`mandate:testnet:${ns}:${SALT[role]}`));
function contractId(deployer, salt) {
  const preimage = x.HashIdPreimage.envelopeTypeContractId(new x.HashIdPreimageContractId({
    networkId: sha(Buffer.from(PASSPHRASE)),
    contractIdPreimage: x.ContractIdPreimage.contractIdPreimageFromAddress(
      new x.ContractIdPreimageFromAddress({ address: address(deployer), salt })),
  }));
  return S.StrKey.encodeContract(sha(Buffer.from(preimage.toXdr())));
}

// ---------------------------------------------------------- authorization
const addressCreds = (entry) => {
  const c = entry.credentials;
  return c.type === 'sorobanCredentialsSourceAccount' ? null : c.value;
};
function authArgs(entry) {
  const f = entry.rootInvocation.function.value;
  return { contract: S.Address.fromScAddress(f.contractAddress).toString(), fn: f.functionName.toString(), args: f.args };
}
const sameVals = (a, b) => a.length === b.length && a.every((v, i) => same(v.toXdr(), b[i].toXdr()));

// What an address is being asked to sign must be exactly what we expect.
function checkEntry(entry, want) {
  const c = addressCreds(entry);
  check(c, 'expected an address credential');
  check(S.Address.fromScAddress(c.address).toString() === want.signer, 'entry is for another signer');
  const got = authArgs(entry);
  check(got.contract === want.contract && got.fn === want.fn, 'entry authorizes another function');
  check(sameVals(got.args, want.args), 'entry authorizes other arguments');
  check(entry.rootInvocation.subInvocations.length === 0, 'unexpected sub-invocations');
}

// Independent verification: own preimage + node:crypto, not the signing helper of the SDK.
function preimageOf(entry) {
  const c = addressCreds(entry);
  const base = {
    networkId: sha(Buffer.from(PASSPHRASE)), nonce: c.nonce, invocation: entry.rootInvocation,
    signatureExpirationLedger: c.signatureExpirationLedger,
  };
  const t = entry.credentials.type;
  if (t === 'sorobanCredentialsAddress')
    return x.HashIdPreimage.envelopeTypeSorobanAuthorization(new x.HashIdPreimageSorobanAuthorization(base));
  check(t === 'sorobanCredentialsAddressV2', 'unsupported credential type ' + t);
  return x.HashIdPreimage.envelopeTypeSorobanAuthorizationWithAddress(
    new x.HashIdPreimageSorobanAuthorizationWithAddress({ ...base, address: c.address }));
}
function verifyEntry(entry, want, currentLedger) {
  checkEntry(entry, want);
  const c = addressCreds(entry);
  check(c.signatureExpirationLedger > currentLedger, 'authorization expired');
  const sigs = S.scValToNative(c.signature);
  check(Array.isArray(sigs) && sigs.length === 1, 'expected exactly one signature');
  const pub = S.StrKey.decodeEd25519PublicKey(want.signer);
  check(same(sigs[0].public_key, pub), 'signature key is not the signer');
  const payload = Buffer.from(preimageOf(entry).toXdr());
  const key = nodeCrypto.createPublicKey({ format: 'jwk', key: { kty: 'OKP', crv: 'Ed25519', x: Buffer.from(pub).toString('base64url') } });
  check(nodeCrypto.verify(null, sha(payload), key, Buffer.from(sigs[0].signature)), 'bad signature');
  return { preimage_sha256: hex(sha(payload)), entry_sha256: hex(sha(Buffer.from(entry.toXdr()))) };
}
function tamper(entry) {
  const copy = x.SorobanAuthorizationEntry.fromXdr(entry.toXdr('base64'), 'base64');
  const bytes = Buffer.from(copy.toXdr());
  const sig = Buffer.from(S.scValToNative(addressCreds(entry).signature)[0].signature);
  const at = bytes.indexOf(sig);
  check(at > 0, 'signature not found');
  bytes[at] ^= 1;
  return x.SorobanAuthorizationEntry.fromXdr(bytes.toString('base64'), 'base64');
}

function decodeEvents(got) {
  return (got.events?.contractEventsXdr ?? []).flat().map((e) => ({
    contract: S.StrKey.encodeContract(Buffer.from(e.contractId.value ?? e.contractId)),
    topics: e.body.value.topics.map((t) => S.scValToNative(t)),
    data: S.scValToNative(e.body.value.data),
  }));
}

// ------------------------------------------------------- durable journal
function appendDurable(dir, o) {
  const file = path.join(dir, 'journal.jsonl'), line = JSON.stringify(plain(o)) + '\n';
  const fd = fs.openSync(file, 'a', 0o600);
  try { fs.writeSync(fd, line); fs.fsyncSync(fd); } finally { fs.closeSync(fd); }
  const d = fs.openSync(dir, 'r');
  try { fs.fsyncSync(d); } finally { fs.closeSync(d); }
  check(fs.readFileSync(file, 'utf8').endsWith(line), 'journal could not be re-read: ' + file);
}
function readJournal(dir) {
  const file = path.join(dir, 'journal.jsonl');
  if (!fs.existsSync(file)) return [];
  return fs.readFileSync(file, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)); // a torn line throws: stop
}
// An attempt stays open until it is proven included or proven not included.
function unresolved(dir) {
  const open = new Map();
  for (const e of readJournal(dir)) {
    if (e.state === 'prepared') open.set(e.hash, e);
    if (e.state === 'confirmed' || e.state === 'not_included') open.delete(e.hash);
  }
  return [...open.values()];
}
async function effectDigest(server, keys) {
  const found = await server.getLedgerEntries(...keys.map((k) => x.LedgerKey.fromXdr(k, 'base64')));
  const rows = found.entries.map((e) => e.key.toXdr('base64') + ':' + e.val.toXdr('base64')).sort();
  return hex(sha(Buffer.from(JSON.stringify(rows))));
}
const envelopeHash = (envelopeXdr) => hex(S.TransactionBuilder.fromXDR(envelopeXdr.toXdr('base64'), PASSPHRASE).hash());

// One terminal check for `run` confirmation and for `reconcile`: the answer is about H, its envelope hashes to H,
// result and meta are present and agree with the status, the ledger is inside [lo, hi) and the fee is within the signed maximum.
function terminal(got, a) {
  check(got.status === 'SUCCESS' || got.status === 'FAILED', `status ${got.status} is not terminal`);
  check(got.txHash === a.hash, `answer is for ${got.txHash}, not ${a.hash}`);
  check(got.envelopeXdr && envelopeHash(got.envelopeXdr) === a.hash, 'returned envelope is not the one sent');
  check(got.resultXdr && got.resultMetaXdr, 'result or meta missing');
  check(got.resultXdr.result?.type === (got.status === 'SUCCESS' ? 'txSuccess' : 'txFailed'), 'result disagrees with status');
  check(Number.isInteger(got.ledger) && got.ledger >= a.lo && got.ledger < a.hi, `ledger ${got.ledger} outside the window [${a.lo}, ${a.hi})`);
  const fee = BigInt(got.resultXdr.feeCharged);
  check(fee > 0n && fee <= BigInt(a.max_fee), `charged fee ${fee} outside (0, ${a.max_fee}]`);
  return { status: got.status, ledger: got.ledger, fee_charged: fee,
    result_sha256: hex(sha(Buffer.from(got.resultXdr.toXdr()))), meta_sha256: hex(sha(Buffer.from(got.resultMetaXdr.toXdr()))) };
}

// Read-only recovery: never signs, never sends. It only closes attempts it can prove.
async function reconcile(dir, server, log = console.log) {
  check((await server.getNetwork()).passphrase === PASSPHRASE, 'RPC is not Testnet');
  const results = [];
  for (const a of unresolved(dir)) {
    const got = await server.getTransaction(a.hash);
    let state = 'pending', why, conf = {};
    if (got.status === 'SUCCESS' || got.status === 'FAILED') {
      try { conf = terminal(got, a); state = 'confirmed'; why = got.status + ' in ledger ' + got.ledger; }
      catch (e) { why = 'terminal answer rejected: ' + e.message; }
    } else if (got.status !== 'NOT_FOUND' || got.txHash !== a.hash) why = `answer ${got.status} for ${got.txHash}: not a NOT_FOUND for this hash`;
    // the NOT_FOUND answer itself must be from a ledger at or after hi + SETTLE and must cover the window
    else if (!(Number.isInteger(got.latestLedger) && got.latestLedger >= a.hi + SETTLE)) why = `NOT_FOUND at ledger ${got.latestLedger}; window open until ledger ${a.hi + SETTLE}`;
    else if (!(got.oldestLedger <= a.lo)) why = 'RPC history does not cover the window';
    else {
      const seq = BigInt((await server.getAccount(a.source)).sequenceNumber());
      if (seq !== BigInt(a.seq) - 1n) why = 'source sequence changed: investigate history';
      else if (await effectDigest(server, a.effect_keys) !== a.effect_before) why = 'effect present without confirmed hash: investigate';
      else { state = 'not_included'; why = 'window closed, history covers it, sequence and effect unchanged'; }
    }
    if (state !== 'pending') appendDurable(dir, { step: a.step, hash: a.hash, state, by: 'reconcile', ...conf, why });
    log(`${state.padEnd(12)} ${a.step}  ${a.hash}  ${why}`);
    results.push({ step: a.step, hash: a.hash, state, why });
  }
  if (!results.length) log('no open attempts');
  return results;
}

// ------------------------------------------------------------------ runner
function makeRunner({ server, mode, out, mirror, witness = null, now = () => performance.now(), maxSends = SENDS.both, wasm = loadWasm(), sleep = (ms) => new Promise((r) => setTimeout(r, ms)), log = console.log }) {
  check(mirror && path.resolve(mirror) !== path.resolve(out), 'a mirror directory distinct from the run directory is required');
  fs.mkdirSync(out, { recursive: true, mode: 0o700 });
  fs.mkdirSync(mirror, { recursive: true, mode: 0o700 });
  const open = unresolved(mirror);
  check(!open.length, `open attempt ${open[0]?.hash} (${open[0]?.step}): run \`reconcile\` first; no new run`);
  let sends = 0, newest = 0, halted = false;
  const evidence = { schema: 'mandate.run/v1', mode, network_passphrase: PASSPHRASE, started: new Date().toISOString(), wasm_sha256: PINNED, scenarios: [] };
  let total = 0n;
  const save = () => {
    const tmp = path.join(out, 'evidence.json.tmp');
    fs.writeFileSync(tmp, JSON.stringify(plain(evidence), null, 2));
    fs.renameSync(tmp, path.join(out, 'evidence.json'));
  };
  const journal = (o) => { appendDurable(out, o); appendDurable(mirror, o); };
  const latest = async () => {
    const seq = (await server.getLatestLedger()).sequence;
    check(seq >= newest, `ledger went backwards (${newest} -> ${seq}): stop`);
    return (newest = seq);
  };

  const build = (account, operation, ledgerbounds) => new S.TransactionBuilder(account, { fee: '1000', networkPassphrase: PASSPHRASE, ...(ledgerbounds && { ledgerbounds }) })
    .addOperation(operation).setTimeout(300).build();
  const hostOp = (func, auth = []) => S.Operation.invokeHostFunction({ func, auth });
  const funcOf = (operation) => build(new S.Account(S.Keypair.random().publicKey(), '0'), operation).operations[0].func;
  const call = (contract, fn, args) => funcOf(S.Operation.invokeContractFunction({ contract, function: fn, args }));

  async function simulate(tx, authMode) {
    const sim = await server.simulateTransaction(tx, undefined, authMode);
    check(!S.rpc.Api.isSimulationRestore(sim), 'restore required: stop');
    return sim;
  }
  const errorText = (sim) => (S.rpc.Api.isSimulationError(sim) ? sim.error : null);

  // Freeze one transaction: record auth -> sign entries -> enforce simulation -> assemble.
  async function prepare(source, func, signers = [], presigned = null) {
    let auth = presigned;
    if (!auth) {
      const rec = await simulate(build(await server.getAccount(source.publicKey()), hostOp(func)), signers.length ? 'record_allow_nonroot' : 'record');
      check(!errorText(rec), 'simulation (record) failed: ' + errorText(rec));
      const validUntil = (await latest()) + 60;
      auth = [];
      for (const entry of rec.result?.auth ?? []) {
        if (!addressCreds(entry)) { auth.push(entry); continue; }
        const who = S.Address.fromScAddress(addressCreds(entry).address).toString();
        const s = signers.find((y) => y.want.signer === who);
        check(s, 'unexpected authorization requested');
        checkEntry(entry, s.want);
        const signed = await S.authorizeEntry(entry, s.key, validUntil, PASSPHRASE);
        verifyEntry(signed, s.want, await latest());
        auth.push(signed);
      }
      check(auth.filter(addressCreds).length === signers.length, 'a required authorization is missing');
    }
    const lo = await latest(), hi = lo + WINDOW; // window fixed BEFORE the final simulation
    const tx = build(await server.getAccount(source.publicKey()), hostOp(func, auth), { minLedger: 0, maxLedger: hi });
    const sim = await simulate(tx, 'enforce');
    check(!errorText(sim), 'simulation (enforce) failed: ' + errorText(sim));
    return { source, tx, sim, auth, func, lo, hi };
  }

  // Only fee and resources may differ between what was simulated and what is signed.
  function assemble(p) {
    const tx = S.rpc.assembleTransaction(p.tx, p.sim).build();
    const op = tx.operations[0], xdrs = (l) => (l ?? []).map((e) => e.toXdr('base64')).join();
    check(tx.operations.length === 1 && tx.source === p.tx.source && tx.sequence === p.tx.sequence, 'assembly changed source/sequence');
    check(tx.ledgerBounds?.maxLedger === p.hi && tx.timeBounds?.maxTime === p.tx.timeBounds?.maxTime, 'assembly lost the window');
    check(op.func.toXdr('base64') === p.func.toXdr('base64') && xdrs(op.auth) === xdrs(p.auth), 'assembly changed the operation or authorizations');
    check(BigInt(tx.fee) === 1000n + BigInt(p.sim.transactionData.build().resourceFee), 'fee differs from inclusion + simulated resources');
    for (const e of p.auth.filter(addressCreds)) check(addressCreds(e).signatureExpirationLedger >= p.hi, 'authorization expires inside the window');
    return tx;
  }

  // Possession, sequence, window, network and absent effect, read within MAX_READ_MS.
  async function fresh(a) {
    const t0 = now();
    check(!halted, 'queue is halted');
    check((await server.getNetwork()).passphrase === PASSPHRASE, 'RPC is not Stellar Testnet');
    check(BigInt((await server.getAccount(a.source)).sequenceNumber()) === BigInt(a.seq) - 1n, 'source sequence changed');
    check(await effectDigest(server, a.effect_keys) === a.effect_before, 'effect footprint changed before sending');
    check(await latest() <= a.hi - MARGIN, `window too close to ledger ${a.hi}`);
    const young = () => check(now() - t0 <= MAX_READ_MS, 'freshness read is older than 15 s');
    young();
    return young;
  }

  // Exactly one submission. Anything uncertain halts the queue; never resend.
  async function submit(label, p) {
    check(!halted, 'queue is halted');
    halted = true; // released only after the attempt is confirmed
    const tx = assemble(p), fee = BigInt(tx.fee), hash = hex(tx.hash());
    check(fee <= MAX_FEE, `fee ${fee} above per-transaction cap`);
    total += fee;
    check(total <= MAX_TOTAL, 'cumulative fee cap reached');
    check(++sends <= maxSends, `send budget of ${maxSends} reached`);
    check(!readJournal(mirror).some((e) => e.hash === hash), 'this transaction was already attempted');
    const keys = p.sim.transactionData.getReadWrite().map((k) => k.toXdr('base64'));
    check(keys.length > 0, 'simulation reports no written entry: effect could not be checked');
    const a = { step: label, state: 'prepared', hash, source: p.source.publicKey(), seq: tx.sequence, lo: p.lo, hi: p.hi, max_fee: fee,
      operation_sha256: hex(sha(Buffer.from(p.func.toXdr()))), unsigned_envelope_sha256: hex(sha(Buffer.from(tx.toEnvelope().toXdr()))),
      effect_keys: keys, effect_before: await effectDigest(server, keys), read: { method: 'getTransaction', hash }, run_dir: out };
    journal(a);
    halted = false;
    await fresh(a);
    tx.sign(p.source);
    halted = true;
    journal({ step: label, hash, state: 'signed' });
    halted = false;
    const young = await fresh(a);
    halted = true;
    journal({ step: label, hash, state: 'send_started' }); // durable in both copies before the only call
    young();
    let sent, got, conf;
    try {
      sent = await server.sendTransaction(tx);
      journal({ step: label, hash, state: 'send_response', status: sent.status, returned_hash: sent.hash });
      check(sent.status === 'PENDING' && sent.hash === hash, `submission ${sent.status} / hash ${sent.hash}`);
      for (let i = 0; i < 45; i++) {
        await sleep(2000);
        got = await server.getTransaction(hash);
        if (got.status !== 'NOT_FOUND') break;
      }
      check(got.status === 'SUCCESS' || got.status === 'FAILED', 'not found after polling');
      conf = terminal(got, a);
      check(BigInt((await server.getAccount(a.source)).sequenceNumber()) === BigInt(a.seq), 'sequence was not consumed as expected');
      if (got.status === 'SUCCESS') check(await effectDigest(server, keys) !== a.effect_before, 'no effect observed');
    } catch (e) {
      journal({ step: label, hash, state: 'uncertain', why: e.message });
      throw new Stop(`${label}: submission uncertain (${e.message}); do NOT resend; run \`reconcile\` for ${hash}`);
    }
    journal({ step: label, hash, state: 'confirmed', ...conf });
    check(got.status === 'SUCCESS', `${label}: included as FAILED; hash ${hash}`); // stays halted
    halted = false;
    log(`  ${got.status.padEnd(7)} ${label}  ledger ${got.ledger}  ${hash}`);
    return { step: label, hash, status: got.status, ledger: got.ledger, explorer: `https://stellar.expert/explorer/testnet/tx/${hash}`, returnValue: got.returnValue, events: decodeEvents(got) };
  }
  async function read(src, contract, fn, args = []) {
    const sim = await simulate(build(new S.Account(src, '0'), hostOp(call(contract, fn, args))));
    check(!errorText(sim), `read ${fn} failed: ${errorText(sim)}`);
    return S.scValToNative(sim.result.retval);
  }

  async function newIdentities() {
    check((await server.getNetwork()).passphrase === PASSPHRASE, 'RPC is not Stellar Testnet');
    const k = {};
    for (const role of ['deployer', 'issuer', 'holder', 'nova', 'ember', 'relayer']) {
      k[role] = S.Keypair.random();
      journal({ step: 'fund', role, address: k[role].publicKey() });
      await server.fundAddress(k[role].publicKey());
      log(`  funded ${role} ${k[role].publicKey()}`);
    }
    k.atlas = S.Keypair.random(); k.vega = S.Keypair.random(); // recipients: never sign
    return k;
  }

  async function scenario(name, k, ns) {
    check(EXPECTED[name], 'unknown scenario');
    log(`\n== ${name} (namespace ${ns})`);
    const G = Object.fromEntries(Object.entries(k).map(([r, v]) => [r, v.publicKey()]));
    const sc = { name, namespace: ns, identities: G, contracts: {}, transactions: [], checks: [], vectors: [] };
    evidence.scenarios.push(sc);
    const ID = {};
    for (const role of ORDER) ID[role] = contractId(G.deployer, saltFor(ns, role));
    sc.contracts = ID;
    save();
    const [IDN, GATE, EXE, TOK] = ORDER.map((r) => ID[r]);
    const spec = (role, fn, a) => wasm[role].spec.funcArgsToScVals(fn, a);
    const inv = (role, fn, a) => call(ID[role], fn, spec(role, fn, a));
    let journeySends = 0;
    const send = async (label, p) => {
      if (name === 'revocation') check(++journeySends <= SENDS.revocation, `revocation journey budget of ${SENDS.revocation} sends reached`);
      const r = await submit(`${name}:${label}`, p); sc.transactions.push(r); save(); return r;
    };
    const tx = async (label, source, func, signers) => send(label, await prepare(source, func, signers));
    const gateEvent = (r, ev, id, data) => {
      const found = r.events.filter((e) => e.contract === GATE);
      check(found.length === 1 && found[0].topics[0] === ev && Number(found[0].topics[1]) === id, `${r.step}: missing event ${ev}`);
      for (const [key, v] of Object.entries(data)) check(String(found[0].data[key]) === String(v), `${r.step}: event ${key}`);
    };

    // ---- bootstrap: isolated instances
    for (const role of ORDER) {
      const found = await server.getLedgerEntries(x.LedgerKey.contractCode(new x.LedgerKeyContractCode({ hash: wasm[role].hash })));
      if (found.entries.length) { sc.checks.push({ check: `code ${role} already installed`, ok: true }); continue; }
      check(role !== U1, `code ${role} confirmed in U1 is absent from Testnet: stop, no upload, nothing sent`);
      await tx('upload_' + role, k.deployer, funcOf(S.Operation.uploadContractWasm({ wasm: wasm[role].bytes })));
    }
    const ctor = {
      demo_identity: { admin: G.issuer },
      mandate_gate: { cfg: { issuer: G.issuer, token: TOK, executor: EXE } },
      executor: { gate: GATE },
      rwa_token: { issuer: G.issuer, compliance: GATE, identity: IDN, decimals: 0, name: 'Mandate Demo Asset', symbol: 'MDA' },
    };
    for (const role of ORDER) {
      const op = S.Operation.createCustomContract({ address: new S.Address(G.deployer), wasmHash: wasm[role].hash, salt: saltFor(ns, role), constructorArgs: spec(role, '__constructor', ctor[role]) });
      await tx('deploy_' + role, k.deployer, funcOf(op));
    }
    const cfg = await read(G.deployer, GATE, 'config');
    check(cfg.issuer === G.issuer && cfg.token === TOK && cfg.executor === EXE, 'Gate config mismatch');
    check(await read(G.deployer, TOK, 'compliance') === GATE && await read(G.deployer, TOK, 'identity_verifier') === IDN && await read(G.deployer, TOK, 'issuer') === G.issuer, 'token wiring mismatch');
    sc.checks.push({ check: 'gate config and token wiring', ok: true });

    for (const who of ['holder', 'atlas', 'vega'])
      await tx('set_eligible_' + who, k.issuer, inv('demo_identity', 'set_eligible', { account: G[who], eligible: true }));
    await tx('mint_1000', k.issuer, inv('rwa_token', 'mint', { to: G.holder, amount: 1000n }));
    check(await read(G.deployer, TOK, 'balance', spec('rwa_token', 'balance', { owner: G.holder })) === 1000n, 'mint not reflected');
    const start = await latest();
    await tx('approve_400', k.holder, inv('rwa_token', 'approve', { owner: G.holder, spender: EXE, amount: 400n, live_until_ledger: start + 50000 }));
    check(await read(G.deployer, TOK, 'allowance', spec('rwa_token', 'allowance', { owner: G.holder, spender: EXE })) === 400n, 'approve not reflected');
    const expires = start + 2000;
    for (const [id, agent] of [[1, 'nova'], [2, 'ember']]) {
      const a = { id, m: { principal: G.holder, agent: G[agent], payee: G.atlas, cap: 200n, expires } };
      const func = inv('mandate_gate', 'issue', a);
      const want = { signer: G.issuer, contract: GATE, fn: 'issue', args: spec('mandate_gate', 'issue', a) };
      if (id === 1) { // refusal: holder alone cannot issue
        const rec0 = await simulate(build(await server.getAccount(G.holder), hostOp(func)), 'record');
        check(!errorText(rec0), 'issue record failed: ' + errorText(rec0));
        const holderOnly = rec0.result.auth.filter((e) => !addressCreds(e));
        check(holderOnly.length === 1 && rec0.result.auth.length === 2, 'issue must require holder AND issuer');
        const bare = await simulate(build(await server.getAccount(G.holder), hostOp(func, holderOnly)), 'enforce');
        check(/Error\(Auth/.test(errorText(bare) ?? ''), 'issue without issuer was not refused');
        sc.checks.push({ check: 'issue without issuer refused', ok: true, class: 'network_simulation' });
      }
      const r = await tx(`issue_${id}`, k.holder, func, [{ key: k.issuer, want }]);
      gateEvent(r, 'mandate_issued', id, { expires });
      const g = await read(G.deployer, GATE, 'grant', spec('mandate_gate', 'grant', { id }));
      check(g.principal === G.holder && g.agent === G[agent] && g.payee === G.atlas && g.cap === 200n && g.expires === expires, 'grant mismatch');
    }

    const model = { holder: 1000n, atlas: 0n, allowance: 400n, spent: [0n, 0n], seq: [0n, 0n], revoked: false };
    async function observe(label) {
      const bal = (a) => read(G.deployer, TOK, 'balance', spec('rwa_token', 'balance', { owner: a }));
      const state = (id) => read(G.deployer, GATE, 'state', spec('mandate_gate', 'state', { id }));
      const [h, a, v, supply, al, s1, s2, ctx] = [await bal(G.holder), await bal(G.atlas), await bal(G.vega),
        await read(G.deployer, TOK, 'total_supply'),
        await read(G.deployer, TOK, 'allowance', spec('rwa_token', 'allowance', { owner: G.holder, spender: EXE })),
        await state(1), await state(2),
        await read(G.deployer, GATE, 'ctx', spec('mandate_gate', 'ctx', { from: G.holder, to: G.atlas }))];
      check(h === model.holder && a === model.atlas && v === 0n && supply === 1000n && al === model.allowance, `${label}: balances/allowance differ`);
      check(s1.spent === model.spent[0] && s2.spent === model.spent[1], `${label}: spent differs`);
      check(BigInt(s1.seq) === model.seq[0] && BigInt(s2.seq) === model.seq[1], `${label}: seq differs`);
      check(!s1.revoked && s2.revoked === model.revoked, `${label}: revoked flag differs`);
      check(ctx === null || ctx === undefined, `${label}: context left behind`);
      sc.vectors.push({ after: label, holder: h, atlas: a, allowance: al, spent_nova: s1.spent, spent_ember: s2.spent, seq_nova: s1.seq, seq_ember: s2.seq, ember_revoked: s2.revoked });
      save();
      return [s1, s2];
    }
    await observe('bootstrap');

    const move = (id, seq, amount) => ({
      signer: id === 1 ? G.nova : G.ember, contract: GATE, fn: 'transferred',
      args: [S.nativeToScVal('move', { type: 'symbol' }), new S.Address(TOK).toScVal(), new S.Address(EXE).toScVal(),
        S.nativeToScVal(id, { type: 'u32' }), S.nativeToScVal(seq, { type: 'u32' }),
        new S.Address(G.holder).toScVal(), new S.Address(G.atlas).toScVal(), S.nativeToScVal(amount, { type: 'i128' })],
    });
    const execFunc = (id, amount, to = G.atlas) => inv('executor', 'execute', { id, from: G.holder, to, amount });
    const agentKey = (id) => (id === 1 ? k.nova : k.ember);
    async function executed(label, id, amount, prepared) {
      const i = id - 1;
      const r = await send(label, prepared);
      gateEvent(r, 'mandate_executed', id, { seq_after: model.seq[i] + 1n, amount });
      model.holder -= amount; model.atlas += amount; model.allowance -= amount; model.spent[i] += amount; model.seq[i] += 1n;
      const states = await observe(label);
      check(BigInt(S.scValToNative(r.returnValue)) === BigInt(states[i].last_corr), `${label}: corr differs`);
    }
    const run = async (label, id) => executed(label, id, 50n, await prepare(k.relayer, execFunc(id, 50n), [{ key: agentKey(id), want: move(id, Number(model.seq[id - 1]), 50n) }]));

    await run('nova_50_a', 1);
    await run('ember_50', 2);

    // ---- Ember signs the NEXT order while the mandate is active
    const want = move(2, 1, 50n);
    const func = execFunc(2, 50n);
    const rec = await simulate(build(await server.getAccount(G.relayer), hostOp(func)), 'record_allow_nonroot');
    check(!errorText(rec) && rec.result.auth.length === 1, 'unexpected record result for presign');
    checkEntry(rec.result.auth[0], want);
    const signedAt = await latest();
    const entry = await S.authorizeEntry(rec.result.auth[0], k.ember, signedAt + PRESIGN_LEDGERS, PASSPHRASE);
    const digests = verifyEntry(entry, want, signedAt);              // proof 1: ed25519, off chain
    await prepare(k.relayer, func, [], [entry]);                          // proof 2: the network accepts it while active
    const forged = await simulate(build(await server.getAccount(G.relayer), hostOp(func, [tamper(entry)])), 'enforce');
    check(/Error\((Auth|Crypto)/.test(errorText(forged) ?? ''), 'forged signature was not refused'); // discriminating control
    sc.presigned = { agent: G.ember, mandate: 2, seq: 1, amount: 50n, signed_at_ledger: signedAt, expires_ledger: signedAt + PRESIGN_LEDGERS, ...digests,
      ed25519_verified: true, enforce_simulation_while_active: 'success', forged_signature: 'refused' };
    journal({ step: `${name}:presigned`, ...digests, ledger: signedAt });
    save();
    log(`  Ember pre-signed seq 1 at ledger ${signedAt}; entry sha256 ${digests.entry_sha256}`);

    if (name === 'control') {
      verifyEntry(entry, want, await latest());
      await executed('ember_presigned_50', 2, 50n, await prepare(k.relayer, func, [], [entry]));
      await run('nova_50_b', 1);
    } else {
      if (witness) await witness(digests); // let a third party record the digest BEFORE the revocation exists
      const revoked = await tx('revoke_2', k.holder, inv('mandate_gate', 'revoke', { id: 2 }));
      gateEvent(revoked, 'mandate_revoked', 2, { seq: 1 });
      model.revoked = true;
      await observe('revoke_2');
      const again = verifyEntry(entry, want, await latest());           // same bytes, still unexpired
      check(again.entry_sha256 === digests.entry_sha256, 'entry changed');
      const after = await simulate(build(await server.getAccount(G.relayer), hostOp(func, [entry])), 'enforce');
      check(/Error\(Contract, #10\)/.test(errorText(after) ?? ''), 'expected Gate #10, got: ' + errorText(after));
      sc.checks.push({ check: 'pre-signed order refused after revocation (Gate #10)', ok: true, class: 'network_simulation', entry_sha256: again.entry_sha256, latest_ledger: after.latestLedger, revoke_ledger: revoked.ledger });
      log('  REFUSED Ember pre-signed order: Gate #10 (SIMULATION only, not a transaction)');
      await observe('refused_after_revoke');                          // refusal changed nothing
      await run('nova_50_after_revoke', 1);
    }

    // ---- refusals (simulation only, nothing is sent)
    const refuse = async (label, f, auth, mode_, pattern) => {
      const sim = await simulate(build(await server.getAccount(G.relayer), hostOp(f, auth)), mode_);
      check(pattern.test(errorText(sim) ?? ''), `${label}: expected refusal, got ${errorText(sim)}`);
      sc.checks.push({ check: label, ok: true, class: 'network_simulation' });
    };
    await refuse('over cap (Gate #12)', execFunc(1, 101n), [], 'record_allow_nonroot', /Error\(Contract, #12\)/);
    await refuse('other recipient (Gate #9)', execFunc(1, 50n, G.vega), [], 'record_allow_nonroot', /Error\(Contract, #9\)/);
    await refuse('agent authorization missing', execFunc(1, 50n), [], 'enforce', /Error\(Auth/);

    const v = sc.vectors.at(-1);
    const got = [v.holder, v.atlas, v.allowance, v.spent_nova, v.spent_ember, BigInt(v.seq_nova), BigInt(v.seq_ember)];
    check(got.every((n, i) => n === EXPECTED[name][i]), 'final vector differs');
    sc.verdict = 'PASS';
    save();
    log(`  PASS ${name}: holder ${got[0]} atlas ${got[1]} allowance ${got[2]} nova ${got[3]} ember ${got[4]}`);
    return sc;
  }

  return { scenario, newIdentities, evidence, save, prepare };
}

// ------------------------------------------------------ read-only verify
async function verifyRun(file, server) {
  const ev = JSON.parse(fs.readFileSync(file, 'utf8'));
  check(ev.mode === 'testnet', 'not a Testnet evidence file (mode=' + ev.mode + ')');
  check((await server.getNetwork()).passphrase === PASSPHRASE, 'RPC is not Testnet');
  let n = 0;
  for (const sc of ev.scenarios) {
    check(sc.verdict === 'PASS', sc.name + ': run did not finish');
    for (const t of sc.transactions) {
      const got = await server.getTransaction(t.hash);
      check(got.status === t.status && got.ledger === t.ledger, `${t.step}: network says ${got.status}`);
      check(JSON.stringify(plain(decodeEvents(got))) === JSON.stringify(t.events), `${t.step}: events differ`);
      if (t.step.endsWith('ember_presigned_50')) {
        const entry = got.envelopeXdr.value.tx.operations[0].body.value.auth[0];
        check(hex(sha(Buffer.from(entry.toXdr()))) === sc.presigned.entry_sha256, 'on-chain entry is not the pre-signed one');
        const a = authArgs(entry);
        verifyEntry(entry, { signer: sc.presigned.agent, contract: sc.contracts.mandate_gate, fn: 'transferred', args: a.args }, got.ledger - 1);
        check(S.scValToNative(a.args[0]) === 'move' && S.scValToNative(a.args[3]) === 2 && S.scValToNative(a.args[4]) === 1 && S.scValToNative(a.args[7]) === 50n, 'signed tuple differs');
        console.log(`  signature of the pre-signed order verified from chain (${t.status})`);
      }
      n++;
    }
    const last = sc.vectors.at(-1), G = sc.identities;
    const view = async (role, fn, args) => {
      const spec = loadWasm()[role].spec;
      const func = S.Operation.invokeContractFunction({ contract: sc.contracts[role], function: fn, args: spec.funcArgsToScVals(fn, args) });
      const tx = new S.TransactionBuilder(new S.Account(G.holder, '0'), { fee: '1000', networkPassphrase: PASSPHRASE }).addOperation(func).setTimeout(120).build();
      const sim = await server.simulateTransaction(tx);
      check(!S.rpc.Api.isSimulationError(sim), 'read failed: ' + fn);
      return S.scValToNative(sim.result.retval);
    };
    const now = [await view('rwa_token', 'balance', { owner: G.holder }), await view('rwa_token', 'balance', { owner: G.atlas }),
      await view('rwa_token', 'allowance', { owner: G.holder, spender: sc.contracts.executor })];
    const s1 = await view('mandate_gate', 'state', { id: 1 }), s2 = await view('mandate_gate', 'state', { id: 2 });
    now.push(s1.spent, s2.spent, BigInt(s1.seq), BigInt(s2.seq));
    check(now.every((v, i) => v === EXPECTED[sc.name][i]), sc.name + ': state on chain differs from the expected vector');
    check(s2.revoked === (sc.name === 'revocation') && s1.revoked === false && BigInt(last.holder) === now[0], sc.name + ': revoked flags differ');
    console.log(`${sc.name}: ${sc.transactions.length} transactions and final state confirmed [${now.join(', ')}]`);
  }
  return n;
}

function plan() {
  console.log(`Stellar Testnet. New identities per run; one set of 4 contracts per scenario.
Order: revocation first, then control. Sends: revocation at most 18 (3 uploads + 15), control 15. No intentionally failing transaction.
The demo_identity code confirmed in U1 must already be on Testnet: if absent, stop (never re-uploaded).
Both: upload gate/executor/token (if absent) -> deploy Identity, Gate, Executor, Token -> eligibility x3 -> mint 1000
      -> approve 400 -> issue(1 Nova), issue(2 Ember), cap 200 each, payee Atlas
      -> Nova 50 -> Ember 50 -> Ember pre-signs seq 1 (ed25519 check, enforce simulation, forged refused)
control:    pre-signed order executes -> Nova 50      => holder 800 atlas 200 allowance 200 nova 100 ember 100
revocation: revoke(2) -> same entry: Gate #10 (simulation) -> Nova 50 => holder 850 atlas 150 allowance 250 nova 100 ember 50`);
}

async function main(argv) {
  const [cmd, ...rest] = argv;
  const opt = (name) => { const i = rest.indexOf(name); return i < 0 ? undefined : rest[i + 1]; };
  if (cmd === 'plan') return plan();
  const server = new S.rpc.Server(RPC_URL);
  if (cmd === 'verify') return void (await verifyRun(rest[0], server));
  if (cmd === 'reconcile') return void (await reconcile(path.resolve(rest[0]), server));
  if (cmd !== 'run') return console.log('usage: mandate.cjs plan | run --confirm "' + CONFIRM + '" --mirror DIR [--scenario revocation|control|both] [--pause-before-revoke] [--out DIR] | reconcile MIRROR_DIR | verify evidence.json');
  check(opt('--confirm') === CONFIRM, `refusing to write: pass --confirm "${CONFIRM}"`);
  const net = await server.getNetwork();
  check(net.passphrase === PASSPHRASE, 'RPC is not Stellar Testnet');
  check(!rest.includes('--submit-rejected'), '--submit-rejected was removed: no intentionally failing submission');
  const which = opt('--scenario') ?? 'revocation';
  const mirror = opt('--mirror');
  check(mirror, 'pass --mirror DIR (keep the SAME directory for every run)');
  check(['control', 'revocation', 'both'].includes(which), 'unknown scenario');
  const id = nodeCrypto.randomBytes(4).toString('hex');
  const out = path.resolve(opt('--out') ?? `run-${id}`);
  check(!fs.existsSync(out), 'output directory already exists');
  const witness = !rest.includes('--pause-before-revoke') ? null : async (d) => {
    const rl = require('node:readline/promises').createInterface({ input: process.stdin, output: process.stdout });
    await rl.question(`\nRecord with a third party now (within a few minutes):\n  entry sha256    ${d.entry_sha256}\n  preimage sha256 ${d.preimage_sha256}\nPress Enter to revoke. `);
    rl.close();
  };
  fs.mkdirSync(mirror, { recursive: true, mode: 0o700 });
  const lock = path.join(mirror, 'LOCK');
  fs.closeSync(fs.openSync(lock, 'wx')); // one queue; a leftover LOCK means a run died: reconcile, then decide
  process.on('exit', () => fs.rmSync(lock, { force: true }));
  const names = which === 'both' ? ['revocation', 'control'] : [which];
  const r = makeRunner({ server, mode: 'testnet', out, mirror: path.resolve(mirror), witness, maxSends: SENDS[which] });
  console.log(`protocol ${net.protocolVersion}; evidence in ${out}`);
  const keys = await r.newIdentities();
  for (const name of names) await r.scenario(name, keys, `run-${id}-${name}`);
  console.log(`\nDONE. ${path.join(out, 'evidence.json')}`);
}

module.exports = { makeRunner, reconcile, unresolved, terminal, verifyRun, loadWasm, contractId, saltFor, checkEntry, verifyEntry, tamper, preimageOf, PASSPHRASE, PINNED, EXPECTED, CONFIRM, ORDER, SENDS, U1 };
if (require.main === module) main(process.argv.slice(2)).catch((e) => { console.error('STOP: ' + e.message); process.exitCode = 1; });
