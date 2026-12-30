'use strict';
// OFFLINE tests. The "chain" below is a SYNTHETIC JavaScript model of the four contracts.
// It exercises the runner's XDR, authorization handling and gates. It is NOT the Wasm and NOT Testnet.
const fs = require('node:fs'), path = require('node:path'), os = require('node:os'), assert = require('node:assert/strict');
const nc = require('node:crypto'), cp = require('node:child_process');
const S = require(process.env.MANDATE_SDK || '@stellar/stellar-sdk'), x = S.xdr;
const M = require('./mandate.cjs');
const wasm = M.loadWasm();
const net = nc.createHash('sha256').update(M.PASSPHRASE).digest();
const raw = (b) => Buffer.from(b.value ?? b); // SDK wraps Hash/Uint256
const b32 = (b) => raw(b).toString('hex');
const sc = (v, type) => S.nativeToScVal(v, type ? { type } : undefined);
const addrOf = (a) => S.Address.fromScAddress(a).toString();
const map = (o, types) => x.ScVal.scvMap(Object.keys(o).sort().map((k) => new x.ScMapEntry({ key: sc(k, 'symbol'), val: o[k] })));

function fakeChain(fault = {}) {
  let ledger = 1000, nonce = 1n;
  const seqs = new Map(), applied = new Map(), code = new Map(), at = new Map(), results = new Map(), calls = { send: 0, sim: 0, acc: 0 };
  let db = { eligible: new Set(), bal: {}, allow: {}, grants: {}, states: {}, used: new Set() };
  const clone = () => ({ eligible: new Set(db.eligible), bal: { ...db.bal }, allow: { ...db.allow }, grants: { ...db.grants },
    states: Object.fromEntries(Object.entries(db.states).map(([k, v]) => [k, { ...v }])), used: new Set(db.used) });
  const die = (s) => { throw new Error(s); };
  const codeKey = (h) => x.LedgerKey.contractCode(new x.LedgerKeyContractCode({ hash: Buffer.from(h, 'hex') }));
  // synthetic "written entry" of one operation
  if (!fault.noU1) code.set(M.PINNED[M.U1], true); // U1 already confirmed the demo_identity code
  const written = (tx) => codeKey(nc.createHash('sha256').update(Buffer.from(tx.operations[0].func.toXdr())).update(String(tx.sequence)).update(tx.source).digest('hex'));

  function run(tx, mode) {
    const op = tx.operations[0], func = op.func, auth = op.auth ?? [], src = tx.source, d = clone(), events = [], requested = [];
    let ret = x.ScVal.scvVoid();
    const need = (who, contract, fn, args) => {
      if (mode === 'record') {
        if (!requested.some((r) => r.who === who && r.fn === fn)) requested.push({ who, contract, fn, args });
        return;
      }
      for (const e of auth) {
        const f = e.rootInvocation.function.value;
        const fits = addrOf(f.contractAddress) === contract && f.functionName.toString() === fn && f.args.length === args.length && f.args.every((v, i) => b32(v.toXdr()) === b32(args[i].toXdr()));
        if (!fits) continue;
        if (e.credentials.type === 'sorobanCredentialsSourceAccount') { if (who === src) return; continue; }
        const c = e.credentials.value;
        if (addrOf(c.address) !== who) continue;
        const k = who + c.nonce;
        if (d.used.has(k) || c.signatureExpirationLedger < ledger) die('Error(Auth, ExistingValue)');
        try { M.verifyEntry(e, { signer: who, contract, fn, args }, ledger - 1); } catch { die('Error(Auth, InvalidInput)'); }
        d.used.add(k);
        return;
      }
      die('Error(Auth, InvalidAction)');
    };
    const event = (contract, name, id, data) => events.push(new x.ContractEvent({ ext: x.ExtensionPoint.v0(), contractId: new x.ContractId(S.StrKey.decodeContract(contract)),
      type: x.ContractEventType.contract, body: x.ContractEventBody.v0(new x.ContractEventV0({ topics: [sc(name, 'symbol'), sc(id, 'u32')], data: map({ v: sc(1, 'u32'), ...data }) })) }));

    if (func.type === 'hostFunctionTypeUploadContractWasm') code.set(b32(nc.createHash('sha256').update(func.wasm).digest()), true);
    else if (func.type !== 'hostFunctionTypeInvokeContract') {
      const c = func.createContractV2, from = c.contractIdPreimage.fromAddress, h = b32(c.executable.wasmHash);
      assert.ok(code.get(h), 'code not uploaded');
      const id = M.contractId(addrOf(from.address), raw(from.salt));
      const role = M.ORDER.find((r) => M.PINNED[r] === h);
      const args = c.constructorArgs.map((v) => S.scValToNative(v));
      if (role === 'executor') { const g = at.get(args[0]); assert.equal(g.args[0].executor, id, 'WrongWiring'); }
      if (mode === 'send') at.set(id, { role, args });
      ret = new S.Address(id).toScVal();
    } else {
      const inv = func.invokeContract, id = addrOf(inv.contractAddress), me = at.get(id), fn = inv.functionName.toString();
      const a = inv.args.map((v) => S.scValToNative(v));
      const k = (p) => `${id}:${p}`;
      if (me.role === 'demo_identity') {
        need(me.args[0], id, fn, inv.args); d.eligible.add(a[0]);
      } else if (me.role === 'mandate_gate') {
        const cfg = me.args[0];
        if (fn === 'config') ret = map({ executor: new S.Address(cfg.executor).toScVal(), issuer: new S.Address(cfg.issuer).toScVal(), token: new S.Address(cfg.token).toScVal() });
        if (fn === 'issue') {
          need(a[1].principal, id, fn, inv.args); need(cfg.issuer, id, fn, inv.args);
          d.grants[k(a[0])] = a[1]; d.states[k(a[0])] = { spent: 0n, seq: 0, revoked: false, last_corr: 0n };
          event(id, 'mandate_issued', a[0], { expires: sc(a[1].expires, 'u32') });
        }
        if (fn === 'revoke') { need(d.grants[k(a[0])].principal, id, fn, inv.args); const st = d.states[k(a[0])]; st.revoked = true; event(id, 'mandate_revoked', a[0], { seq: sc(st.seq, 'u32') }); }
        if (fn === 'grant') { const g = d.grants[k(a[0])]; ret = map({ agent: new S.Address(g.agent).toScVal(), cap: sc(g.cap, 'i128'), expires: sc(g.expires, 'u32'), payee: new S.Address(g.payee).toScVal(), principal: new S.Address(g.principal).toScVal() }); }
        if (fn === 'state') { const st = d.states[k(a[0])]; ret = map({ last_corr: sc(st.last_corr, 'u64'), revoked: sc(st.revoked), seq: sc(st.seq, 'u32'), spent: sc(st.spent, 'i128') }); }
      } else if (me.role === 'rwa_token') {
        const [issuer, gate, identity] = me.args;
        if (fn === 'compliance') ret = new S.Address(gate).toScVal();
        if (fn === 'identity_verifier') ret = new S.Address(identity).toScVal();
        if (fn === 'issuer') ret = new S.Address(issuer).toScVal();
        if (fn === 'mint') { need(issuer, id, fn, inv.args); if (!d.eligible.has(a[0])) die('Error(Contract, #1)'); d.bal[k(a[0])] = (d.bal[k(a[0])] ?? 0n) + a[1]; d.bal[k('supply')] = a[1]; }
        if (fn === 'approve') { need(a[0], id, fn, inv.args); d.allow[k(a[0] + a[1])] = a[2]; }
        if (fn === 'balance') ret = sc(d.bal[k(a[0])] ?? 0n, 'i128');
        if (fn === 'allowance') ret = sc(d.allow[k(a[0] + a[1])] ?? 0n, 'i128');
        if (fn === 'total_supply') ret = sc(d.bal[k('supply')] ?? 0n, 'i128');
      } else {
        const gate = me.args[0], cfg = at.get(gate).args[0];
        const [mid, from, to, amount] = a, gk = `${gate}:${mid}`, g = d.grants[gk], st = d.states[gk], tk = (p) => `${cfg.token}:${p}`;
        if (g.payee !== to || g.principal !== from) die('Error(Contract, #9)');
        if ((d.allow[tk(from + id)] ?? 0n) < amount) die('Error(Contract, #103)');
        if (st.revoked) die('Error(Contract, #10)');
        if (st.spent + amount > g.cap) die('Error(Contract, #12)');
        const args = [sc('move', 'symbol'), new S.Address(cfg.token).toScVal(), new S.Address(id).toScVal(), sc(mid, 'u32'), sc(st.seq, 'u32'), inv.args[1], inv.args[2], inv.args[3]];
        if (mode === 'record') requested.push({ who: g.agent, contract: gate, fn: 'transferred', args });
        else need(g.agent, gate, 'transferred', args);
        d.allow[tk(from + id)] -= amount; d.bal[tk(from)] -= amount; d.bal[tk(to)] = (d.bal[tk(to)] ?? 0n) + amount;
        st.spent += amount; st.seq += 1; st.last_corr = 7n + BigInt(st.seq) + BigInt(mid) * 100n;
        ret = sc(st.last_corr, 'u64');
        event(gate, 'mandate_executed', mid, { amount: sc(amount, 'i128'), seq_after: sc(st.seq, 'u32') });
      }
    }
    const entries = mode === 'record' ? requested.map((r) => {
      const root = new x.SorobanAuthorizedInvocation({ function: x.SorobanAuthorizedFunction.sorobanAuthorizedFunctionTypeContractFn(
        new x.InvokeContractArgs({ contractAddress: new S.Address(r.contract).toScAddress(), functionName: r.fn, args: r.args })), subInvocations: [] });
      const credentials = r.who === src ? x.SorobanCredentials.sorobanCredentialsSourceAccount()
        : x.SorobanCredentials.sorobanCredentialsAddressV2(new x.SorobanAddressCredentials({ address: new S.Address(r.who).toScAddress(), nonce: nonce++, signatureExpirationLedger: 0, signature: x.ScVal.scvVoid() }));
      return new x.SorobanAuthorizationEntry({ credentials, rootInvocation: root });
    }) : [...auth];
    return { d, events, ret, entries };
  }

  const server = {
    calls,
    async getNetwork() { return { passphrase: M.PASSPHRASE, protocolVersion: 'synthetic' }; },
    async getLatestLedger() { return { sequence: ledger }; },
    async fundAddress(a) { seqs.set(a, 1n); },
    async getAccount(a) { if (fault.seqDrift && calls.sim > 0) return new S.Account(a, String((seqs.get(a) ?? 1n) + BigInt(calls.acc++ % 2))); return new S.Account(a, String(seqs.get(a) ?? 1n)); },
    async getLedgerEntries(...keys) {
      const k = keys[0].toXdr('base64');
      if (applied.has(k)) return { entries: [{ key: keys[0], val: keys[0] }] };
      return { entries: [...code.keys()].filter((h) => codeKey(h).toXdr('base64') === k && !fault.effect).map(() => ({ key: keys[0], val: keys[0] })) };
    },
    async simulateTransaction(tx, _r, mode) {
      // "record*" returns unsigned entries; "enforce"/default checks them.
      const m = mode === 'record' || mode === 'record_allow_nonroot' || (mode === undefined && !(tx.operations[0].auth ?? []).length) ? 'record' : 'enforce';
      try {
        const r = run(tx, m);
        calls.sim++;
        return { _parsed: true, latestLedger: ledger, minResourceFee: '100', transactionData: new S.SorobanDataBuilder().setReadWrite([written(tx)]), result: { auth: r.entries, retval: r.ret } };
      } catch (e) { if (!/^Error\(/.test(e.message)) throw e; return { _parsed: true, latestLedger: ledger, error: 'HostError: ' + e.message }; }
    },
    async sendTransaction(tx) {
      calls.send++;
      const hash = b32(tx.hash());
      if (fault.throwSend) throw new Error('socket hang up');
      if (fault.sendStatus) return { status: fault.sendStatus, hash };
      ledger++;
      seqs.set(tx.source, BigInt(tx.sequence));
      const envelopeXdr = x.TransactionEnvelope.fromXdr(tx.toEnvelope().toXdr('base64'), 'base64');
      let res;
      try {
        const r = run(tx, 'send'); db = r.d;
        res = { status: 'SUCCESS', returnValue: r.ret, events: { contractEventsXdr: [r.events.map((e) => x.ContractEvent.fromXdr(e.toXdr('base64'), 'base64'))] } };
      } catch (e) { if (!/^Error\(/.test(e.message)) throw e; res = { status: 'FAILED', events: { contractEventsXdr: [] } }; }
      if (res.status === 'SUCCESS') applied.set(written(tx).toXdr('base64'), true);
      const resultXdr = { feeCharged: 100n, result: { type: res.status === 'SUCCESS' ? 'txSuccess' : 'txFailed' }, toXdr: () => Buffer.from(res.status) };
      results.set(hash, { ...res, txHash: hash, ledger, envelopeXdr, resultXdr, resultMetaXdr: { toXdr: () => Buffer.from('meta') } });
      return { status: 'PENDING', hash: fault.badHash ? '0'.repeat(64) : hash };
    },
    async getTransaction(h) {
      const found = results.get(h);
      if (found) return { ...(fault.terminal ? fault.terminal({ ...found }) : found), latestLedger: ledger, oldestLedger: 1 };
      // a lagging RPC node may answer NOT_FOUND from an older ledger than getLatestLedger reports
      const at = 'notFoundLedger' in fault ? fault.notFoundLedger : ledger - (fault.lagNotFound ?? 0);
      return { status: 'NOT_FOUND', txHash: fault.notFoundHash ?? h, oldestLedger: 1, ...(at !== null && { latestLedger: at }) };
    },
    advance(n) { ledger += n; },
  };
  return server;
}

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'mandate-test-'));
const dirs = () => ({ out: tmp(), mirror: tmp() });
const quiet = { sleep: async () => {}, log: () => {} };
let n = 0;
async function test(name, fn) { try { await fn(); console.log('ok   ' + name); n++; } catch (e) { console.log('FAIL ' + name + '\n' + e.stack); process.exitCode = 1; } }

(async () => {
  await test('wasm v2 hashes and ABI parameter names match the runner calls', () => {
    const sig = (r, f) => wasm[r].spec.getFunc(f).inputs.map((i) => i.name.toString());
    assert.deepEqual(sig('executor', 'execute'), ['id', 'from', 'to', 'amount']);
    assert.deepEqual(sig('mandate_gate', 'issue'), ['id', 'm']);
    assert.deepEqual(sig('mandate_gate', 'revoke'), ['id']);
    assert.deepEqual(sig('rwa_token', '__constructor'), ['issuer', 'compliance', 'identity', 'decimals', 'name', 'symbol']);
    assert.deepEqual(sig('rwa_token', 'approve'), ['owner', 'spender', 'amount', 'live_until_ledger']);
    assert.deepEqual(sig('demo_identity', 'set_eligible'), ['account', 'eligible']);
  });
  await test('contract id equals `stellar contract id wasm` (offline CLI), when the CLI is present', () => {
    const g = S.Keypair.random().publicKey(), salt = M.saltFor('v2', 'mandate_gate');
    let cli;
    try { cli = cp.execFileSync('stellar', ['contract', 'id', 'wasm', '--salt', b32(salt), '--source-account', g, '--network-passphrase', M.PASSPHRASE, '--rpc-url', 'https://soroban-testnet.stellar.org'], { env: { HOME: tmp(), PATH: process.env.PATH }, stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim(); }
    catch (e) { if (e.code === 'ENOENT') return console.log('     (CLI absent: skipped)'); throw e; }
    assert.equal(M.contractId(g, salt), cli);
  });

  const out = tmp(), mirror = tmp(), chain = fakeChain(), r = M.makeRunner({ server: chain, mode: 'offline-synthetic', out, mirror, ...quiet });
  const keys = await r.newIdentities();
  await test('control scenario on the synthetic model reaches 800/200/200/100/100', async () => {
    const s = await r.scenario('control', keys, 't-ctl');
    const v = s.vectors.at(-1);
    assert.deepEqual([v.holder, v.atlas, v.allowance, v.spent_nova, v.spent_ember], [800n, 200n, 200n, 100n, 100n]);
    assert.equal(s.presigned.forged_signature, 'refused');
    assert.equal(s.transactions.filter((t) => t.step.includes('upload')).length, 3);
    assert.ok(!s.transactions.some((t) => t.step.includes('upload_' + M.U1)));
  });
  await test('revocation scenario: pre-signed order refused (#10), no rejected send, Nova continues: 850/150/250/100/50', async () => {
    const s = await r.scenario('revocation', keys, 't-rev');
    const v = s.vectors.at(-1);
    assert.deepEqual([v.holder, v.atlas, v.allowance, v.spent_nova, v.spent_ember, v.ember_revoked], [850n, 150n, 250n, 100n, 50n, true]);
    assert.equal(s.transactions.filter((t) => t.status === 'FAILED').length, 0);
    assert.ok(s.transactions.length <= M.SENDS.revocation);
    assert.equal(s.transactions.filter((t) => t.step.includes('upload')).length, 0);
  });
  await test('verify: refuses synthetic evidence; re-reads hashes and checks the on-chain signature otherwise', async () => {
    r.save();
    const file = path.join(out, 'evidence.json');
    await assert.rejects(M.verifyRun(file, chain), /not a Testnet evidence/);
    const copy = path.join(out, 'relabelled-for-test.json');
    fs.writeFileSync(copy, fs.readFileSync(file, 'utf8').replace('offline-synthetic', 'testnet'));
    const log = console.log; console.log = () => {};
    try { assert.ok(await M.verifyRun(copy, chain) > 30); } finally { console.log = log; fs.rmSync(copy); }
  });

  await test('authorization refusals: other signer, other amount, other seq, expired, forged, unsigned', async () => {
    const ember = S.Keypair.random(), gate = S.StrKey.encodeContract(Buffer.alloc(32, 3));
    const args = (seq, amt) => [sc('move', 'symbol'), sc(seq, 'u32'), sc(amt, 'i128')];
    const want = { signer: ember.publicKey(), contract: gate, fn: 'transferred', args: args(1, 50n) };
    const root = new x.SorobanAuthorizedInvocation({ function: x.SorobanAuthorizedFunction.sorobanAuthorizedFunctionTypeContractFn(
      new x.InvokeContractArgs({ contractAddress: new S.Address(gate).toScAddress(), functionName: 'transferred', args: want.args })), subInvocations: [] });
    for (const arm of ['sorobanCredentialsAddress', 'sorobanCredentialsAddressV2']) {
      const unsigned = new x.SorobanAuthorizationEntry({ rootInvocation: root, credentials: x.SorobanCredentials[arm](
        new x.SorobanAddressCredentials({ address: new S.Address(ember.publicKey()).toScAddress(), nonce: 5n, signatureExpirationLedger: 0, signature: x.ScVal.scvVoid() })) });
      const signed = await S.authorizeEntry(unsigned, ember, 100, M.PASSPHRASE);
      assert.ok(M.verifyEntry(signed, want, 99).entry_sha256);
      assert.throws(() => M.verifyEntry(signed, { ...want, signer: S.Keypair.random().publicKey() }, 99), /another signer/);
      assert.throws(() => M.verifyEntry(signed, { ...want, args: args(1, 51n) }, 99), /other arguments/);
      assert.throws(() => M.verifyEntry(signed, { ...want, args: args(2, 50n) }, 99), /other arguments/);
      assert.throws(() => M.verifyEntry(signed, want, 100), /expired/);
      assert.throws(() => M.verifyEntry(M.tamper(signed), want, 99), /bad signature/);
      assert.throws(() => M.verifyEntry(unsigned, want, -1));
      const foreign = await S.authorizeEntry(unsigned, ember, 100, S.Networks.PUBLIC);
      assert.throws(() => M.verifyEntry(foreign, want, 99), /bad signature/);
    }
  });
  const attempt = async (fault, extra = {}) => {
    const c = fakeChain(fault), d = dirs(), run = M.makeRunner({ server: c, mode: 'offline-synthetic', ...d, ...quiet, ...extra });
    const keys = await run.newIdentities();
    let error;
    await run.scenario('revocation', keys, 't-x').catch((e) => { error = e.message; });
    return { c, d, run, keys, error, log: fs.existsSync(path.join(d.mirror, 'journal.jsonl')) ? fs.readFileSync(path.join(d.mirror, 'journal.jsonl'), 'utf8') : '' };
  };
  await test('uncertain submission: one send, journaled uncertain, queue halted, new run refused', async () => {
    for (const fault of [{ sendStatus: 'ERROR' }, { sendStatus: 'TRY_AGAIN_LATER' }, { sendStatus: 'DUPLICATE' }, { sendStatus: 'PENDING' }, { throwSend: true }, { badHash: true }]) {
      const t = await attempt(fault);
      assert.match(t.error, /uncertain/);
      assert.equal(t.c.calls.send, 1);
      assert.match(t.log, /send_started[\s\S]*"uncertain"/);
      assert.ok(!t.log.includes('"confirmed"'));
      await assert.rejects(t.run.scenario('control', t.keys, 't-y'), /halted/);
      assert.equal(t.c.calls.send, 1);
      assert.throws(() => M.makeRunner({ server: t.c, mode: 'offline-synthetic', out: tmp(), mirror: t.d.mirror, ...quiet }), /open attempt/);
    }
  });
  await test('reconcile: read only; pending inside the window, not_included only after hi+5', async () => {
    const t = await attempt({ sendStatus: 'PENDING' });
    assert.equal((await M.reconcile(t.d.mirror, t.c, () => {}))[0].state, 'pending');
    t.c.advance(40);
    assert.equal((await M.reconcile(t.d.mirror, t.c, () => {}))[0].state, 'not_included');
    assert.equal(M.unresolved(t.d.mirror).length, 0);
    assert.equal(t.c.calls.send, 1);
    const found = await attempt({ badHash: true });
    assert.equal((await M.reconcile(found.d.mirror, found.c, () => {}))[0].state, 'confirmed');
  });
  await test('nothing is sent when the read is stale, the window is near, the sequence moves or the journal fails', async () => {
    let clock = 0;
    const slow = await attempt({}, { now: () => (clock += 16000) });
    assert.match(slow.error, /older than 15 s/);
    const c = fakeChain(), d = dirs(), run = M.makeRunner({ server: c, mode: 'offline-synthetic', ...d, ...quiet });
    const keys = await run.newIdentities(), read = c.getNetwork;
    let first = true;
    const run2 = run.scenario('revocation', keys, 't-w');
    c.getNetwork = async () => { if (first) { first = false; c.advance(25); } return read(); };
    await assert.rejects(run2, /window too close/);
    const moved = await attempt({ seqDrift: true });
    assert.ok(moved.error);
    const e = fakeChain(), de = dirs(), r3 = M.makeRunner({ server: e, mode: 'offline-synthetic', ...de, ...quiet });
    const k3 = await r3.newIdentities();
    fs.rmSync(de.mirror, { recursive: true });
    await assert.rejects(r3.scenario('revocation', k3, 't-j'), /ENOENT/);
    assert.equal(slow.c.calls.send + c.calls.send + moved.c.calls.send + e.calls.send, 0);
  });

  // ---------------------------------------------------------------- R3 regressions (Codex B R2 blockers)
  const lines = (dir) => M.unresolved(dir);
  const states = (t) => t.log.split('\n').filter(Boolean).map((l) => JSON.parse(l));
  await test('R3-1 reconcile: not_included only if the NOT_FOUND answer itself is at ledger >= hi+5 and is for H', async () => {
    const fault = { sendStatus: 'PENDING', lagNotFound: 1000 };
    const t = await attempt(fault);
    const a = lines(t.d.mirror)[0];
    t.c.advance(200); // getLatestLedger is far past hi+5, but the NOT_FOUND answer lags behind
    const lag = await M.reconcile(t.d.mirror, t.c, () => {});
    assert.equal(lag[0].state, 'pending');
    assert.match(lag[0].why, /NOT_FOUND at ledger/);
    fault.lagNotFound = 0;
    for (const [at, want] of [[a.hi + 4, 'pending'], [null, 'pending'], [a.hi + 5, 'not_included']]) {
      fault.notFoundLedger = at;
      if (want === 'not_included') {
        fault.notFoundHash = '0'.repeat(64);
        assert.equal((await M.reconcile(t.d.mirror, t.c, () => {}))[0].state, 'pending', 'NOT_FOUND for another hash');
        delete fault.notFoundHash;
      }
      assert.equal((await M.reconcile(t.d.mirror, t.c, () => {}))[0].state, want, `NOT_FOUND latestLedger ${at}`);
    }
    assert.equal(lines(t.d.mirror).length, 0);
    assert.equal(t.c.calls.send, 1);
  });

  const bad = {
    'txHash of another transaction': (r) => ({ ...r, txHash: 'f'.repeat(64) }),
    'result disagrees with SUCCESS': (r) => ({ ...r, resultXdr: { ...r.resultXdr, result: { type: 'txFailed' } } }),
    'result missing': (r) => ({ ...r, resultXdr: undefined }),
    'meta missing': (r) => ({ ...r, resultMetaXdr: undefined }),
    'ledger at hi (outside the window)': (r) => ({ ...r, ledger: r.ledger + 30 }),
    'ledger before lo': (r) => ({ ...r, ledger: 1 }),
    'fee above the signed maximum': (r) => ({ ...r, resultXdr: { ...r.resultXdr, feeCharged: 10n ** 15n } }),
    'zero fee': (r) => ({ ...r, resultXdr: { ...r.resultXdr, feeCharged: 0n } }),
  };
  await test('R3-2 one terminal check for confirmation and reconcile: txHash, result, ledger and fee', async () => {
    for (const [what, mutate] of Object.entries(bad)) {
      const fault = { terminal: mutate };
      const t = await attempt(fault);
      assert.match(t.error, /uncertain/, what);
      assert.equal(t.c.calls.send, 1, what);
      assert.ok(!t.log.includes('"confirmed"'), what);
      const r = await M.reconcile(t.d.mirror, t.c, () => {});
      assert.equal(r[0].state, 'pending', 'reconcile accepted: ' + what);
      assert.match(r[0].why, /terminal answer rejected/, what);
      assert.equal(lines(t.d.mirror).length, 1, what);
      delete fault.terminal; // the honest answer closes it, with the same record as `run` writes
      assert.equal((await M.reconcile(t.d.mirror, t.c, () => {}))[0].state, 'confirmed', what);
      const closed = fs.readFileSync(path.join(t.d.mirror, 'journal.jsonl'), 'utf8').split('\n').filter(Boolean).map(JSON.parse).at(-1);
      assert.deepEqual(Object.keys(closed).filter((k) => ['status', 'ledger', 'fee_charged', 'result_sha256', 'meta_sha256'].includes(k)).length, 5, what);
      assert.equal(t.c.calls.send, 1, what);
    }
    // a run confirmation and a reconcile confirmation produce the same terminal record
    const ok = await attempt({});
    const conf = states(ok).filter((e) => e.state === 'confirmed')[0];
    assert.deepEqual(Object.keys(conf).sort(), ['fee_charged', 'hash', 'ledger', 'meta_sha256', 'result_sha256', 'state', 'status', 'step']);
  });

  await test('R3-3 the U1 code (demo_identity) absent: stop before any upload or send', async () => {
    const t = await attempt({ noU1: true });
    assert.match(t.error, /confirmed in U1 is absent/);
    assert.equal(t.c.calls.send, 0);
    assert.ok(!t.log.includes('"prepared"'));
  });
  await test('R3-3 revocation journey: 18 sends with only U1 on chain; the cap stops before a further send', async () => {
    assert.equal(M.SENDS.revocation, 18);
    const t = await attempt({});
    assert.equal(t.error, undefined);
    const sc = t.run.evidence.scenarios[0];
    assert.equal(sc.verdict, 'PASS');
    assert.equal(sc.transactions.length, 18);
    assert.equal(t.c.calls.send, 18);
    assert.deepEqual(sc.transactions.filter((x) => x.step.includes('upload')).map((x) => x.step), ['revocation:upload_mandate_gate', 'revocation:upload_executor', 'revocation:upload_rwa_token']);
    M.SENDS.revocation = 17; // same journey under a lower cap: the 18th is never prepared or sent
    try {
      const c = await attempt({});
      assert.match(c.error, /revocation journey budget of 17 sends reached/);
      assert.equal(c.c.calls.send, 17);
      assert.equal(states(c).filter((e) => e.state === 'prepared').length, 17);
      assert.equal(M.unresolved(c.d.mirror).length, 0);
    } finally { M.SENDS.revocation = 18; }
  });
  await test('wrong network is refused before any funding', async () => {
    const c = fakeChain(); let funded = 0;
    c.getNetwork = async () => ({ passphrase: S.Networks.PUBLIC }); c.fundAddress = async () => { funded++; };
    const run = M.makeRunner({ server: c, mode: 'offline-synthetic', ...dirs(), ...quiet });
    await assert.rejects(run.newIdentities(), /not Stellar Testnet/);
    assert.equal(funded + c.calls.send, 0);
  });
  await test('no secret key reaches the files a run leaves behind', () => {
    const all = fs.readdirSync(out).map((f) => fs.readFileSync(path.join(out, f), 'utf8')).join('\n');
    for (const k of Object.values(keys)) assert.ok(!all.includes(k.secret()));
  });
  await test('CLI gate: `run` without the confirmation phrase writes nothing and exits non-zero', () => {
    const p = cp.spawnSync(process.execPath, [path.join(__dirname, 'mandate.cjs'), 'run'], { env: process.env, encoding: 'utf8' });
    assert.notEqual(p.status, 0);
    assert.match(p.stderr, /refusing to write/);
  });
  console.log(`\n${n} tests passed${process.exitCode ? ' (WITH FAILURES)' : ''} — synthetic model, no network`);
})();
