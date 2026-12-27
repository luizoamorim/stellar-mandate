// FORMAT check for a Testnet evidence record. Passing it proves nothing about
// execution: it only says the record is shaped like one. Network confirmation
// is a separate gate (see ./external.js), not implemented yet (TASK-010).

export const TESTNET_FIELDS = ['network', 'operation', 'contract', 'txHash', 'ledger', 'outcome', 'observedAt', 'explorerUrl'];
export const TESTNET_OPERATIONS = ['deploy', 'issue', 'transfer', 'revoke'];
export const TESTNET_OUTCOMES = ['success', 'failed'];
// Allowed clock skew between the machine that observed the transaction and
// the one checking the record. Anything later than now + 5 minutes is rejected.
export const FUTURE_TOLERANCE_MS = 5 * 60 * 1000;

const HASH = /^[0-9a-f]{64}$/;
const ISO_UTC = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d{1,3})?Z$/;
const EXPLORERS = [
  hash => `https://stellar.expert/explorer/testnet/tx/${hash}`,
  hash => `https://horizon-testnet.stellar.org/transactions/${hash}`,
];

// Real calendar date and time in UTC. Date.parse alone would accept
// 2026-02-30 and silently roll it over to March 2.
export function validUtcTimestamp(s) {
  const m = typeof s === 'string' && s.match(ISO_UTC);
  if (!m) return false;
  const [y, mo, d, h, mi, se] = m.slice(1, 7).map(Number);
  if (mo < 1 || mo > 12 || d < 1 || h > 23 || mi > 59 || se > 59) return false;
  const t = new Date(Date.UTC(y, mo - 1, d, h, mi, se));
  return t.getUTCFullYear() === y && t.getUTCMonth() === mo - 1 && t.getUTCDate() === d;
}

// Stellar StrKey: base32(version byte + 32-byte payload + CRC16-XModem, little endian).
const B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
function base32Decode(s) {
  let bits = 0;
  let value = 0;
  const out = [];
  for (const ch of s) {
    const i = B32.indexOf(ch);
    if (i < 0) return null;
    value = (value << 5) | i;
    bits += 5;
    if (bits >= 8) {
      out.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }
  return Uint8Array.from(out);
}
export function crc16xmodem(bytes) {
  let crc = 0;
  for (const b of bytes) {
    crc ^= b << 8;
    for (let i = 0; i < 8; i++) crc = crc & 0x8000 ? ((crc << 1) ^ 0x1021) & 0xffff : (crc << 1) & 0xffff;
  }
  return crc;
}
export function validContractStrKey(s) {
  if (typeof s !== 'string' || !/^C[A-Z2-7]{55}$/.test(s)) return false;
  const raw = base32Decode(s);
  if (!raw || raw.length !== 35 || raw[0] !== 2 << 3) return false;
  const crc = crc16xmodem(raw.subarray(0, 33));
  return raw[33] === (crc & 0xff) && raw[34] === crc >> 8;
}

export function wellFormedTestnetRecord(r, now = Date.now()) {
  if (!r || typeof r !== 'object' || Array.isArray(r)) return false;
  const keys = Object.keys(r);
  if (keys.length !== TESTNET_FIELDS.length || !TESTNET_FIELDS.every(k => keys.includes(k))) return false; // no extra keys, e.g. "simulated"
  return (
    r.network === 'testnet' &&
    TESTNET_OPERATIONS.includes(r.operation) &&
    TESTNET_OUTCOMES.includes(r.outcome) &&
    validContractStrKey(r.contract) &&
    typeof r.txHash === 'string' && HASH.test(r.txHash) &&
    Number.isSafeInteger(r.ledger) && r.ledger > 0 &&
    validUtcTimestamp(r.observedAt) && Date.parse(r.observedAt) <= now + FUTURE_TOLERANCE_MS &&
    EXPLORERS.some(link => link(r.txHash) === r.explorerUrl)
  );
}
