// TASK-010: the external evidence boundary accepts mandate.testnet.feed/v1,
// displays nothing, and the simulation and local tests do not depend on it.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { evaluateExternal, SUPPORTED_SCHEMAS, STATUS, configuredExternalSource, PUBLIC_DISPLAY } from '../js/adapters/external.js';
import { validUtcTimestamp, wellFormedTestnetRecord, FUTURE_TOLERANCE_MS, crc16xmodem } from '../js/adapters/testnet-format.js';
import { externalEvidence, testnetEvidence, testnetEvidenceFrom, localTests, SOURCES } from '../js/evidence.js';
import { runScript, stateVector } from '../js/engine.js';

const contract = JSON.parse(readFileSync(new URL('../data/contracts/mandate.testnet.feed.v1.schema.json', import.meta.url), 'utf8'));
const feedFile = name => JSON.parse(readFileSync(new URL('./fixtures/task-007/' + name, import.meta.url), 'utf8'));

test('only mandate.testnet.feed/v1 is supported; other versions are rejected (R3: replaces "no schema supported yet")', () => {
  assert.deepEqual([...SUPPORTED_SCHEMAS], ['mandate.testnet.feed/v1']);
  for (const v of ['mandate.testnet.feed/v2', 'mandate.testnet.feed/v0', 'anything', '', undefined]) {
    const r = evaluateExternal({ ...feedFile('feed.empty.json'), schema_version: v }, { schema: contract });
    assert.equal(r.status, STATUS.rejected, String(v));
    assert.deepEqual(r.problems, ['unsupported-schema']);
  }
});

test('no external source is configured; the registry reports it and displays nothing', () => {
  assert.equal(configuredExternalSource(), null);
  const ev = externalEvidence();
  assert.equal(ev.status, STATUS.notConfigured);
  assert.deepEqual(ev.displayable, []);
  assert.deepEqual(ev.supportedSchemas, ['mandate.testnet.feed/v1']);
  assert.equal(ev.publicDisplay, false);
});

test('a valid feed is never displayed in this build (R3: replaces the injected-adapter test)', () => {
  const r = evaluateExternal(feedFile('feed.empty.json'), { schema: contract });
  assert.equal(r.status, STATUS.empty);
  assert.deepEqual(r.displayable, []);
  assert.equal(PUBLIC_DISPLAY, false);
});

test('a malformed feed is rejected (R3: replaces the injected-adapter malformed test)', () => {
  const bad = { ...feedFile('feed.empty.json'), extra_field: true };
  const r = evaluateExternal(bad, { schema: contract });
  assert.equal(r.status, STATUS.rejected);
  assert.ok(r.problems.some(p => /unexpected field extra_field/.test(p)));
  assert.equal(evaluateExternal([], { schema: contract }).status, STATUS.rejected);
  assert.equal(evaluateExternal(feedFile('feed.empty.json')).status, STATUS.rejected, 'no schema, no acceptance');
});

test('the manual slot never displays records, even if marked network-verified', () => {
  const hash = 'ab'.repeat(32);
  const raw = new Uint8Array(35); raw[0] = 16; raw.fill(7, 1, 33);
  const crc = crc16xmodem(raw.subarray(0, 33)); raw[33] = crc & 0xff; raw[34] = crc >> 8;
  const A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'; let bits = 0, v = 0, contract = '';
  for (const b of raw) { v = (v << 8) | b; bits += 8; while (bits >= 5) { contract += A[(v >>> (bits - 5)) & 31]; bits -= 5; } }
  if (bits) contract += A[(v << (5 - bits)) & 31];
  const record = { network: 'testnet', operation: 'transfer', contract, txHash: hash, ledger: 9, outcome: 'success', observedAt: '2026-01-01T00:00:00Z', explorerUrl: `https://stellar.expert/explorer/testnet/tx/${hash}` };
  assert.equal(wellFormedTestnetRecord(record), true);
  const ev = testnetEvidenceFrom({ source: 'stellar-testnet', status: 'network-verified', records: [record, { bad: true }] });
  assert.deepEqual(ev.records, []);
  assert.equal(ev.wellFormed, 1);
  assert.equal(ev.rejected, 1);
  assert.equal(ev.status, 'pending-network-verification');
  assert.deepEqual(testnetEvidence().records, []);
});

test('timestamps must be real UTC calendar dates; the future tolerance is 5 minutes', () => {
  for (const ok of ['2024-02-29T00:00:00Z', '2026-12-31T23:59:59Z', '2026-01-01T00:00:00.123Z']) assert.equal(validUtcTimestamp(ok), true, ok);
  for (const bad of ['2026-02-30T00:00:00Z', '2025-02-29T00:00:00Z', '2026-04-31T00:00:00Z', '2026-13-01T00:00:00Z', '2026-00-10T00:00:00Z', '2026-01-01T24:00:00Z', '2026-01-01T00:60:00Z', '2026-01-01T00:00:60Z', '2026-01-01T00:00:00+00:00', '2026-1-1T00:00:00Z'])
    assert.equal(validUtcTimestamp(bad), false, bad);
  assert.equal(FUTURE_TOLERANCE_MS, 300000);
});

test('simulation and recorded local tests are independent of the external boundary', () => {
  assert.equal(SOURCES.simulation, 'browser-simulation');
  assert.equal(SOURCES.local, 'local-rust-test');
  assert.equal(localTests().passed, 16);
  assert.deepEqual(stateVector(runScript('revocation')), localTests().journey.revocation);
  const engine = readFileSync(new URL('../js/engine.js', import.meta.url), 'utf8');
  assert.doesNotMatch(engine, /adapters|evidence/, 'the engine imports no evidence code');
});
