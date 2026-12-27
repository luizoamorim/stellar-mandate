// TASK-010 R2.1: the producer's shared C-01 delivery vectors, read by the web reader.
//
// tests/fixtures/task-007/delivery/ is a byte-exact copy of the producer's
// infra/testnet/examples/delivery/ (TASK-007 Phase 2 R2, 26/12 17:47 -03; all
// vectors synthetic). Each case is a directory as it would be served under
// public/testnet/. cases.json gives, per case, the producer's verdict in
// production, its verdict with fixtures allowed, and the class of the first
// problem it reports (evidence.check_delivery).
//
// Every case is served over a real HTTP server on 127.0.0.1 and read with the
// global fetch. No Testnet, no RPC, no external host.
//
// The reader has no fixture mode, on purpose: it refuses fixtures in production.
// The "with fixtures" column is therefore checked by lifting only that gate in
// the test (same raw-byte integrity, metadata and validateFeedV1 with
// allowFixtures), never by changing the reader.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createServer } from 'node:http';
import { join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { readPublishedFeed, REASONS } from '../js/adapters/feed-reader.js';
import { validateFeedV1 } from '../js/adapters/feed-v1.js';
import { evaluateExternal, STATUS } from '../js/adapters/external.js';

const ROOT = fileURLToPath(new URL('./fixtures/task-007/delivery/', import.meta.url));
const sha = b => createHash('sha256').update(b).digest('hex');
const schema = JSON.parse(readFileSync(new URL('../data/contracts/mandate.testnet.feed.v1.schema.json', import.meta.url), 'utf8'));
const { cases } = JSON.parse(readFileSync(join(ROOT, 'cases.json'), 'utf8'));

// The vendored copy, pinned: "sha256  ./path" lines, sorted, as `shasum -a 256` prints them.
const PINNED = {
  'cases.json': '434b14e91c0f206ac8b8d1149743912c5138aa7f1dba2828d9aaff89684c1295',
  manifest: 'bf516426f3229916487519f262d32a6111e01d23bcf450ce1e292ac8046ccce8',
  files: 44,
};

// What this reader reports for each case, and the producer category it corresponds to.
// Three cases stop earlier in the reader than in the producer, with the same verdict:
// the reader checks the pointer values on their own (production allows only
// feed_kind real|empty, projection public_confirmed and a UTC generated_at) before
// requesting the object, while the producer reports them when comparing with the feed.
const EXPECTED = {
  'crlf': { reason: REASONS.size, category: 'size' },
  'digest-mismatch': { reason: REASONS.digest, category: 'digest' },
  'feed-missing': { reason: REASONS.status, category: 'missing' },
  'invalid-json': { reason: REASONS.json, category: 'utf8_json' },
  'invalid-utf8': { reason: REASONS.encoding, category: 'utf8_json' },
  'meta-feed-kind': { reason: REASONS.metadata, category: 'metadata' },
  'meta-generated-at': { reason: REASONS.metadata, category: 'metadata' },
  'meta-generated-at-type': { reason: REASONS.pointer, category: 'pointer', earlier: true },
  'meta-projection': { reason: REASONS.pointer, category: 'pointer', earlier: true },
  'ok-complete-fixture': { reason: REASONS.fixture, category: 'fixture' },
  'ok-empty': { reason: null, category: null },
  'pointer-bytes-bool': { reason: REASONS.pointer, category: 'pointer' },
  'pointer-bytes-wrong': { reason: REASONS.size, category: 'size' },
  'pointer-escape': { reason: REASONS.pointer, category: 'path' },
  'pointer-extra-field': { reason: REASONS.pointer, category: 'pointer' },
  'pointer-missing': { reason: REASONS.status, category: 'pointer' },
  'pointer-name-sha-mismatch': { reason: REASONS.pointer, category: 'pointer' },
  'pointer-not-json': { reason: REASONS.json, category: 'pointer' },
  'pointer-uppercase-sha': { reason: REASONS.pointer, category: 'pointer' },
  'technical-projection': { reason: REASONS.fixture, category: 'fixture', earlier: true },
  'truncated': { reason: REASONS.size, category: 'size' },
  'utf8-bom': { reason: REASONS.encoding, category: 'utf8_json' },
};

function walk(dir) {
  return readdirSync(dir).flatMap(n => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}
const manifest = () => walk(ROOT)
  .map(p => './' + relative(ROOT, p).split(sep).join('/'))
  .sort()
  .map(rel => `${sha(readFileSync(join(ROOT, rel)))}  ${rel}\n`)
  .join('');

// A plain static host: /<case>/public/testnet/<file> -> delivery/<case>/<file>.
// Anything else, and any hidden segment, is 404. Requests are recorded per case.
const requests = [];
const server = createServer((req, res) => {
  const path = decodeURIComponent(new URL(req.url, 'http://127.0.0.1').pathname);
  requests.push(path);
  const m = /^\/([a-z0-9-]+)\/public\/testnet\/((?:feeds\/)?[A-Za-z0-9._-]+)$/.exec(path);
  const file = m && !m[2].split('/').some(s => s.startsWith('.')) ? join(ROOT, m[1], m[2]) : null;
  if (!file || !existsSync(file) || !statSync(file).isFile()) {
    res.writeHead(404, { 'content-type': 'text/plain' });
    return res.end('not found');
  }
  const body = readFileSync(file);
  res.writeHead(200, { 'content-type': 'application/json', 'content-length': body.length });
  res.end(body);
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
after(() => new Promise(r => server.close(r)));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;
const pointerUrl = c => `${ORIGIN}/${c}/public/testnet/current.json`;
const readCase = c => readPublishedFeed({ origin: ORIGIN, pointerUrl: pointerUrl(c), schema, timeoutMs: 4000 });

// The "with fixtures" verdict: the reader's verdict, except that a refusal for
// being a fixture is replaced by the remaining checks with fixtures allowed.
async function withFixtures(c, production) {
  if (production.status === 'ok') return 'accept';
  if (production.reason !== REASONS.fixture) return 'refuse';
  const pointer = JSON.parse(readFileSync(join(ROOT, c, 'current.json'), 'utf8'));
  const res = await fetch(new URL(pointer.feed, pointerUrl(c)), { redirect: 'error' });
  if (res.status !== 200) return 'refuse';
  const raw = Buffer.from(await res.arrayBuffer());
  if (raw.length !== pointer.bytes || sha(raw) !== pointer.sha256) return 'refuse';
  let feed;
  try { feed = JSON.parse(new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(raw)); } catch { return 'refuse'; }
  if (raw[0] === 0xef) return 'refuse';
  for (const k of ['generated_at', 'feed_kind', 'projection']) if ((feed[k] ?? null) !== pointer[k]) return 'refuse';
  if (feed.schema_version !== 'mandate.testnet.feed/v1') return 'refuse';
  return validateFeedV1(feed, { schema, allowFixtures: true, requirePublic: true }).length ? 'refuse' : 'accept';
}

test('the vendored delivery vectors are the producer snapshot, byte for byte, CRLF preserved', () => {
  assert.equal(sha(readFileSync(join(ROOT, 'cases.json'))), PINNED['cases.json']);
  const m = manifest();
  assert.equal(m.trim().split('\n').length, PINNED.files);
  assert.equal(sha(m), PINNED.manifest);
  assert.equal(readFileSync(join(ROOT, '.gitattributes'), 'utf8'), '* -text\n', 'bytes kept exact by git');
  const crlf = walk(join(ROOT, 'crlf', 'feeds'))[0];
  assert.ok(readFileSync(crlf).includes('\r\n'), 'the CRLF vector still has CR LF on disk');
  assert.deepEqual(cases.map(c => c.case).sort(), Object.keys(EXPECTED).sort());
  assert.equal(cases.length, 22);
});

test('22 cases: the reader reaches the producer verdict in production and with fixtures', async () => {
  const table = [];
  for (const c of cases) {
    const before = requests.length;
    const r = await readCase(c.case);
    const seen = requests.slice(before);
    const exp = EXPECTED[c.case];
    const production = r.status === 'ok' ? 'accept' : 'refuse';
    assert.equal(production, c.production, `${c.case} production (${r.reason}: ${r.detail})`);
    assert.equal(r.status === 'ok' ? null : r.reason, exp.reason, `${c.case} reason (${r.detail})`);
    assert.equal(await withFixtures(c.case, r), c.with_fixtures, `${c.case} with fixtures`);
    // Same first-problem class as the producer, except the three documented earlier stops.
    if (exp.earlier) assert.notEqual(exp.category, c.category, c.case);
    else assert.equal(exp.category, c.category, `${c.case} category`);
    // A pointer-stage refusal never requests the object.
    const object = seen.some(p => p.includes('/feeds/'));
    const pointerStage = ['pointer', 'path', 'fixture'].includes(exp.category);
    assert.equal(object, !pointerStage, `${c.case} object requested: ${object}`);
    if (r.status === 'unavailable') assert.equal(r.feed, undefined);
    table.push([c.case, production, r.reason ?? 'ok']);
  }
  assert.equal(table.length, 22);
});

test('ok-empty: accepted, empty, public_confirmed, and still nothing displayed', async () => {
  const r = await readCase('ok-empty');
  assert.equal(r.status, 'ok', r.detail);
  assert.equal(r.feed.feed_kind, 'empty');
  assert.equal(r.feed.projection, 'public_confirmed');
  assert.equal(r.pointer.bytes, 28592);
  const e = evaluateExternal(r.feed, { schema });
  assert.equal(e.status, STATUS.empty);
  assert.deepEqual(e.displayable, []);
});
