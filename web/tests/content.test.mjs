import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { STRINGS } from '../js/i18n.js';
import { LOCAL_TEST_RUN } from '../data/local-tests.js';
import { TESTNET_EVIDENCE } from '../data/testnet-evidence.js';
import { testnetEvidence } from '../js/evidence.js';
import { SCRIPTS, CHECKS } from '../js/engine.js';

const read = p => readFileSync(new URL(p, import.meta.url), 'utf8');
const html = read('../index.html');
const app = read('../js/app.js');
const en = STRINGS.en;
const pt = STRINGS.pt;

test('English and Portuguese have exactly the same keys, none empty', () => {
  assert.deepEqual(Object.keys(pt).sort(), Object.keys(en).sort());
  for (const [lang, dict] of Object.entries(STRINGS))
    for (const [k, v] of Object.entries(dict)) assert.ok(typeof v === 'string' && v.trim(), `${lang}.${k} is empty`);
});

test('placeholders match between languages', () => {
  const ph = s => (s.match(/\{\w+\}/g) || []).sort().join();
  for (const k of Object.keys(en)) assert.equal(ph(pt[k]), ph(en[k]), `placeholder mismatch in ${k}`);
});

test('Portuguese is actually translated', () => {
  const words = s => s.replace(/\{\w+\}/g, '').replace(/[^\p{L}]+/gu, ' ').trim();
  const properNouns = new Set(['tech.oz.t']);
  const same = Object.keys(en).filter(k => !properNouns.has(k) && en[k] === pt[k] && words(en[k]).length > 12);
  assert.deepEqual(same, [], 'long strings identical in both languages');
});

test('every data-i18n key used in index.html exists', () => {
  const keys = [...html.matchAll(/data-i18n(?:-aria)?="([^"]+)"/g)].map(m => m[1]);
  assert.ok(keys.length > 60);
  for (const k of keys) assert.ok(k in en, `missing key ${k}`);
});

test('every literal t() key used in app.js exists', () => {
  const keys = [...app.matchAll(/\bt\('([a-z][\w.]*[a-z0-9])'\s*[,)]/g)].map(m => m[1]);
  for (const k of keys) assert.ok(k in en, `missing key ${k}`);
});

test('dynamic keys used by the UI exist', () => {
  const need = [];
  for (const steps of Object.values(SCRIPTS)) for (const s of steps) need.push('guide.step.' + s.key, 'guide.x.' + s.key);
  for (const steps of Object.values(SCRIPTS)) for (const s of steps.slice(1)) need.push('guide.btn.' + s.key);
  for (const [n, k] of CHECKS) need.push('cn.' + n + '.' + k, 'node.' + n);
  for (const r of ['ok', 'revoked', 'scope', 'cap', 'ineligible', 'allowance', 'stale']) need.push('reason.' + r, 'rs.' + r);
  for (const r of ['prepare', 'submit', 'revoke', 'revoke.both', 'hold', 'suspend', 'reinstate']) need.push('record.' + r);
  need.push('reason.other.active', 'reason.other.revoked', 'prob.action.spender', 'prob.action.mandate');
  for (const m of ['spender', 'mandate']) for (const v of ['idle', 'revoked']) need.push(`prob.v.${m}.${v}`);
  for (const a of ['transfer', 'prepare', 'submit', 'decide', 'present', 'revoke', 'hold', 'suspend', 'reinstate']) need.push('log.a.' + a);
  for (const s of ['prepared', 'submitted', 'settled', 'rejected']) need.push('orders.s.' + s);
  for (const d of ['approved', 'rejected', 'recorded', 'pending']) need.push('decision.' + d);
  for (const k of need) assert.ok(k in en, `missing dynamic key ${k}`);
});

test('local test report lists the 16 tests in tests.txt, all passed', () => {
  const raw = read('../tests.txt');
  const names = [...raw.matchAll(/^test (\S+) \.\.\./gm)].map(m => m[1]).sort();
  assert.equal(names.length, 16);
  assert.deepEqual(LOCAL_TEST_RUN.tests.map(t => t.id).sort(), names);
  assert.match(raw, /test result: ok\. 16 passed; 0 failed/);
  assert.equal(LOCAL_TEST_RUN.tests.filter(t => t.auth === 'mock').length, 10);
  assert.equal(LOCAL_TEST_RUN.tests.filter(t => t.auth === 'ed25519').length, 6);
  for (const t of LOCAL_TEST_RUN.tests) assert.ok(t.en?.length === 2 && t.pt?.length === 2, `${t.id} needs en and pt`);
  for (const line of LOCAL_TEST_RUN.journey.printed) assert.ok(raw.includes(line), `printed line not in tests.txt: ${line}`);
});

test('Testnet evidence slot is empty: no deployment exists', () => {
  assert.equal(TESTNET_EVIDENCE.status, 'not-deployed');
  assert.deepEqual(TESTNET_EVIDENCE.records, []);
  assert.equal(testnetEvidence().records.length, 0);
});

test('page makes no unsupported claims and references no hashes', () => {
  const all = Object.values(en).join(' ') + ' ' + Object.values(pt).join(' ') + ' ' + html;
  assert.doesNotMatch(all, /\b[0-9a-f]{64}\b/i, 'no transaction-hash-like strings');
  assert.doesNotMatch(all, /\bG[A-Z2-7]{55}\b/, 'no Stellar account addresses');
  assert.doesNotMatch(all, /\b(certified|compliant with|certificad[oa])\b/i);
  assert.doesNotMatch(all, /A5-H|\bA3\b/, 'candidate architectures are not presented on the page');
});

test('no external network requests from the page', () => {
  const srcs = [...html.matchAll(/(?:src|href)="(https?:[^"]+)"/g)].map(m => m[1]);
  // Only outbound reference links (anchors) are allowed; no scripts, styles or fonts from the network.
  assert.doesNotMatch(html, /<script[^>]+src="https?:/);
  assert.doesNotMatch(html, /<link[^>]+href="https?:/);
  for (const u of srcs) assert.match(u, /^https:\/\/(developers\.stellar\.org\/|github\.com\/stellar\/|github\.com\/luizoamorim\/stellar-mandate$)/);
});
