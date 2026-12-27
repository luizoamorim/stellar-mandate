import { test } from 'node:test';
import assert from 'node:assert/strict';
import { wellFormedTestnetRecord, validContractStrKey, crc16xmodem, testnetEvidence } from '../js/evidence.js';

// Encodes a synthetic contract StrKey for the format tests. It identifies
// nothing on any network.
function contractStrKey(fill) {
  const raw = new Uint8Array(35);
  raw[0] = 2 << 3;
  raw.fill(fill, 1, 33);
  const crc = crc16xmodem(raw.subarray(0, 33));
  raw[33] = crc & 0xff;
  raw[34] = crc >> 8;
  const A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  let bits = 0, value = 0, out = '';
  for (const b of raw) {
    value = (value << 8) | b;
    bits += 8;
    while (bits >= 5) { out += A[(value >>> (bits - 5)) & 31]; bits -= 5; }
  }
  if (bits) out += A[(value << (5 - bits)) & 31];
  return out;
}

const hash = 'ab'.repeat(32);
const shaped = () => ({
  network: 'testnet', operation: 'transfer', contract: contractStrKey(7), txHash: hash, ledger: 42,
  outcome: 'success', observedAt: '2026-01-01T00:00:00Z', explorerUrl: `https://stellar.expert/explorer/testnet/tx/${hash}`,
});

test('CRC16-XModem matches the reference check value', () => {
  assert.equal(crc16xmodem(new TextEncoder().encode('123456789')), 0x31c3);
});

test('contract StrKey: checksum and version byte are verified', () => {
  const good = contractStrKey(7);
  assert.equal(good.length, 56);
  assert.equal(validContractStrKey(good), true);
  assert.equal(validContractStrKey('C' + 'A'.repeat(55)), false, 'right alphabet, wrong checksum');
  const flipped = good.slice(0, 20) + (good[20] === 'A' ? 'B' : 'A') + good.slice(21);
  assert.equal(validContractStrKey(flipped), false);
  assert.equal(validContractStrKey('G' + good.slice(1)), false);
});

test('a well-formed record passes the format check', () => {
  assert.equal(wellFormedTestnetRecord(shaped()), true);
  assert.equal(wellFormedTestnetRecord({ ...shaped(), explorerUrl: `https://horizon-testnet.stellar.org/transactions/${hash}` }), true);
});

test('format check rejects wrong types, enums, timestamps, links and extra keys', () => {
  const bad = [
    null, [], {},
    { ...shaped(), operation: '?' },
    { ...shaped(), outcome: '?' },
    { ...shaped(), observedAt: '?' },
    { ...shaped(), observedAt: '2026-01-01 00:00:00' },
    { ...shaped(), observedAt: '2999-01-01T00:00:00Z' },
    { ...shaped(), network: 'public' },
    { ...shaped(), txHash: hash.toUpperCase() },
    { ...shaped(), txHash: 'abc' },
    { ...shaped(), ledger: '42' },
    { ...shaped(), ledger: 0 },
    { ...shaped(), ledger: 1.5 },
    { ...shaped(), contract: 'C' + 'A'.repeat(55) },
    { ...shaped(), explorerUrl: 'https://' },
    { ...shaped(), explorerUrl: 'https://example.invalid/tx' },
    { ...shaped(), explorerUrl: `https://stellar.expert/explorer/public/tx/${hash}` },
    { ...shaped(), explorerUrl: `https://stellar.expert/explorer/testnet/tx/${'cd'.repeat(32)}` },
    { ...shaped(), simulated: true },
  ];
  for (const r of bad) assert.equal(wellFormedTestnetRecord(r), false, JSON.stringify(r));
});

test('nothing is displayed: the Testnet slot is empty and not deployed', () => {
  const ev = testnetEvidence();
  assert.equal(ev.status, 'not-deployed');
  assert.deepEqual(ev.records, []);
});
