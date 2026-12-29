// SYNTHETIC test data. Never copy into data/: none of it exists on a network.
import { crc16xmodem } from '../../js/adapters/testnet-format.js';
import { CONTRACTS, WASM_V2, PASSPHRASE } from '../../js/receipts.js';

function contractId(fill) {
  const raw = new Uint8Array(35);
  raw[0] = 2 << 3;
  raw.fill(fill, 1, 33);
  const crc = crc16xmodem(raw.subarray(0, 33));
  raw[33] = crc & 0xff;
  raw[34] = crc >> 8;
  const A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  let bits = 0, value = 0, out = '';
  for (const b of raw) {
    value = ((value << 8) | b) & 0xffffff;
    bits += 8;
    while (bits >= 5) { out += A[(value >>> (bits - 5)) & 31]; bits -= 5; }
  }
  return out;
}

export function syntheticReceipts() {
  let n = 0;
  const hash = () => (++n).toString(16).padStart(64, '0');
  const at = '2026-01-01T00:00:00Z';
  const op = (scenario, step, result, extra = {}) => {
    const inLedger = result === 'success' || result === 'failed';
    return { scenario, step, result, txHash: inLedger ? hash() : null, ledger: inLedger ? 100 : null, observedAt: at, errorCode: null, events: [], ...extra };
  };
  return {
    schema: 'mandate.testnet.receipts/1', network: 'testnet', passphrase: PASSPHRASE, sourceCommit: '0'.repeat(40),
    confirmedBy: 'Codex-A', confirmedAt: at, reproductionUrl: null, priorAuthorizationCheck: 'not_verified',
    uploads: CONTRACTS.map(name => ({ name, wasmSha256: WASM_V2[name], txHash: hash(), ledger: 10, closedAt: at })),
    contracts: ['control', 'revocation'].flatMap((scenario, s) => CONTRACTS.map((name, i) => ({ scenario, name, contractId: contractId(s * 4 + i + 1), wasmSha256: WASM_V2[name], txHash: hash(), ledger: 20, closedAt: at }))),
    operations: [op('control', 'B1', 'success', { events: ['mandate_executed'] }), op('revocation', 'C4', 'success', { events: ['mandate_revoked'] }), op('revocation', 'C5', 'simulation_refused', { errorCode: 10 }), op('revocation', 'C6', 'success')],
    states: [{ scenario: 'revocation', afterStep: 'C6', ledger: 100, observedAt: at, holder: '850', atlas: '150', allowance: '250', novaSpent: '100', novaSeq: null, emberSpent: '50', emberSeq: '1' }],
  };
}
