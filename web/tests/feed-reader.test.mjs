// TASK-010 R2: the C-01 delivery reader (js/adapters/feed-reader.js), offline.
//
// Transport is either simulated (an injected fetch over an in-memory site) or a
// real HTTP server bound to 127.0.0.1. No Testnet, no RPC, no external host:
// "https://mandate.example" below is only a label for the simulated origin.
// The only non-empty shared feeds are fixtures, so they are used to prove
// refusal; the official public file (empty, public_confirmed) is the only
// document a production read may accept today. Variants marked "synthetic"
// are test vectors derived from it, not producer output.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { createServer } from 'node:http';
import { readPublishedFeed, loadFeedSchema, pointerProblems, defaultPointerUrl, REASONS, POINTER_SCHEMA, POINTER_KEYS, FEED_SCHEMA_V1_SHA256 } from '../js/adapters/feed-reader.js';
import { evaluateExternal, STATUS, PUBLIC_DISPLAY, configuredExternalSource } from '../js/adapters/external.js';
import { categoryForSimulatorReason } from '../js/adapters/feed-v1.js';

const file = p => readFileSync(new URL(p, import.meta.url));
const sha = b => createHash('sha256').update(b).digest('hex');
const SCHEMA_BYTES = file('../data/contracts/mandate.testnet.feed.v1.schema.json');
const schema = JSON.parse(SCHEMA_BYTES.toString('utf8'));
const OFFICIAL = file('./fixtures/task-007/public.feed.v1.json'); // empty, public_confirmed
const PUBLIC_COMPLETE = file('./fixtures/task-007/feed.public.complete.fixture.json'); // fixture

const ORIGIN = 'https://mandate.example';
const PREFIX = '/app/';
const DIR = ORIGIN + PREFIX + 'public/testnet/';
const POINTER_URL = DIR + 'current.json';

// The producer's pointer (evidence.py deliver_feed): same keys, same order, indent 2, final LF.
function pointerFor(bytes, over = {}) {
  const feed = JSON.parse(Buffer.from(bytes).toString('utf8'));
  const d = sha(bytes);
  const p = { schema: POINTER_SCHEMA, feed: `feeds/feed.v1.${d}.json`, sha256: d, bytes: bytes.length, feed_kind: feed.feed_kind, projection: feed.projection, generated_at: feed.generated_at, ...over };
  return Buffer.from(JSON.stringify(p, null, 2) + '\n');
}
const objectPath = bytes => `feeds/feed.v1.${sha(bytes)}.json`;
// A synthetic, still valid, variant of the official empty feed.
function emptyVariant(edit) {
  const f = JSON.parse(OFFICIAL.toString('utf8'));
  edit(f);
  return Buffer.from(JSON.stringify(f, null, 2) + '\n');
}

// In-memory same-origin site. Each entry: Buffer, or { status, body, redirected, url, type, hang, stall, headers }.
function site(files) {
  const calls = [];
  const fetch = async (url, init = {}) => {
    calls.push({ url, cache: init.cache, redirect: init.redirect, mode: init.mode, credentials: init.credentials });
    const rel = url.startsWith(DIR) ? url.slice(DIR.length) : null;
    let e = rel != null ? (typeof files === 'function' ? files(rel, calls) : files[rel]) : undefined;
    if (e === undefined) e = { status: 404, body: 'not found' };
    if (Buffer.isBuffer(e)) e = { body: e };
    if (e.throws) throw e.throws;
    if (e.hang) return new Promise(() => {}); // ignores the abort signal on purpose
    let body = e.body;
    if (e.stall) body = new ReadableStream({ start(c) { c.enqueue(new Uint8Array(e.body.subarray(0, 10))); } });
    const res = new Response(body ?? null, { status: e.status ?? 200, headers: e.headers ?? { 'content-type': 'application/json' } });
    Object.defineProperty(res, 'url', { value: e.url ?? url });
    Object.defineProperty(res, 'redirected', { value: !!e.redirected });
    if (e.type) Object.defineProperty(res, 'type', { value: e.type });
    return res;
  };
  return { fetch, calls };
}
const read = (s, opts = {}) => readPublishedFeed({ fetch: s.fetch, origin: ORIGIN, pointerUrl: POINTER_URL, schema, timeoutMs: 200, ...opts });
const published = (bytes, pointer = pointerFor(bytes)) => ({ 'current.json': pointer, [objectPath(bytes)]: bytes });
const refused = (r, reason, msg) => {
  assert.equal(r.status, 'unavailable', msg);
  assert.equal(r.reason, reason, `${msg ?? ''} (got ${r.reason}: ${r.detail})`);
  assert.equal(r.feed, undefined);
};

test('reads the official public file: pointer once with no-store, then exactly the object it names', async () => {
  const s = site(published(OFFICIAL));
  const r = await read(s);
  assert.equal(r.status, 'ok', r.detail);
  assert.equal(r.pointer.sha256, sha(OFFICIAL));
  assert.equal(r.pointer.bytes, OFFICIAL.length);
  assert.equal(r.url, DIR + objectPath(OFFICIAL));
  assert.deepEqual(s.calls.map(c => c.url), [POINTER_URL, DIR + objectPath(OFFICIAL)]);
  assert.equal(s.calls[0].cache, 'no-store');
  for (const c of s.calls) {
    assert.equal(c.redirect, 'error');
    assert.equal(c.mode, 'same-origin');
  }
  // Downstream: the page boundary keeps it empty and displays nothing.
  const v = evaluateExternal(r.feed, { schema });
  assert.equal(v.status, STATUS.empty);
  assert.deepEqual(v.displayable, []);
  assert.equal(PUBLIC_DISPLAY, false);
  assert.equal(configuredExternalSource(), null);
});

test('keeps the application prefix: the default pointer is resolved from the module, not the page', () => {
  assert.equal(defaultPointerUrl('https://mandate.example/sub/dir/js/adapters/feed-reader.js').href, 'https://mandate.example/sub/dir/public/testnet/current.json');
  assert.equal(defaultPointerUrl('https://mandate.example/js/adapters/feed-reader.js').href, 'https://mandate.example/public/testnet/current.json');
  assert.match(defaultPointerUrl().pathname, /\/web\/public\/testnet\/current\.json$/);
});

test('CRLF: a copy with converted line endings fails on the raw bytes, before decoding', async () => {
  const crlf = Buffer.from(OFFICIAL.toString('utf8').replace(/\n/g, '\r\n'));
  assert.ok(crlf.length > OFFICIAL.length);
  refused(await read(site({ 'current.json': pointerFor(OFFICIAL), [objectPath(OFFICIAL)]: crlf })), REASONS.size, 'CRLF object under the LF pointer');
  // Same length, one byte changed to invalid UTF-8: the digest refuses it, so decoding never ran.
  const flipped = Buffer.from(OFFICIAL);
  flipped[100] = 0xff;
  refused(await read(site({ 'current.json': pointerFor(OFFICIAL), [objectPath(OFFICIAL)]: flipped })), REASONS.digest, 'same size, different bytes');
  // A pointer published with CRLF line endings is still a valid pointer (JSON whitespace).
  const p = Buffer.from(pointerFor(OFFICIAL).toString('utf8').replace(/\n/g, '\r\n'));
  assert.equal((await read(site(published(OFFICIAL, p)))).status, 'ok');
});

test('truncation: pointer or object cut short, object longer than announced', async () => {
  const ptr = pointerFor(OFFICIAL);
  refused(await read(site({ 'current.json': ptr.subarray(0, ptr.length - 20), [objectPath(OFFICIAL)]: OFFICIAL })), REASONS.json, 'truncated pointer');
  refused(await read(site({ 'current.json': ptr, [objectPath(OFFICIAL)]: OFFICIAL.subarray(0, 4096) })), REASONS.size, 'truncated object');
  refused(await read(site({ 'current.json': ptr, [objectPath(OFFICIAL)]: OFFICIAL.subarray(0, OFFICIAL.length - 1) })), REASONS.size, 'one byte short');
  refused(await read(site({ 'current.json': ptr, [objectPath(OFFICIAL)]: Buffer.concat([OFFICIAL, Buffer.from(' ')]) })), REASONS.size, 'one byte more');
  refused(await read(site({ 'current.json': ptr, [objectPath(OFFICIAL)]: Buffer.concat([OFFICIAL, Buffer.alloc(5000, 0x20)]) })), REASONS.size, 'much longer');
  refused(await read(site({ 'current.json': ptr, [objectPath(OFFICIAL)]: { body: OFFICIAL, headers: { 'content-length': String(10 ** 9) } } })), REASONS.size, 'declared longer than announced');
});

test('invalid pointers are refused and the object is never requested', async () => {
  const base = JSON.parse(pointerFor(OFFICIAL).toString('utf8'));
  const d = base.sha256;
  const cases = [
    ['not JSON', Buffer.from('current'), REASONS.json],
    ['array', Buffer.from('[]'), REASONS.pointer],
    ['null', Buffer.from('null'), REASONS.pointer],
    ['BOM', Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), pointerFor(OFFICIAL)]), REASONS.encoding],
    ['invalid UTF-8', Buffer.from([0x7b, 0xc3, 0x28, 0x7d]), REASONS.encoding],
    ['too large', Buffer.from(JSON.stringify({ ...base, pad: 'x'.repeat(5000) })), REASONS.tooLarge],
  ];
  const edits = [
    ['missing key', p => { delete p.generated_at; }, REASONS.pointer],
    ['extra key', p => { p.url = 'x'; }, REASONS.pointer],
    ['sha256 upper case', p => { p.sha256 = d.toUpperCase(); p.feed = `feeds/feed.v1.${p.sha256}.json`; }, REASONS.pointer],
    ['sha256 short', p => { p.sha256 = d.slice(1); p.feed = `feeds/feed.v1.${p.sha256}.json`; }, REASONS.pointer],
    ['path names another digest', p => { p.feed = `feeds/feed.v1.${'0'.repeat(64)}.json`; }, REASONS.pointer],
    ['path ./feeds', p => { p.feed = './' + p.feed; }, REASONS.pointer],
    ['path traversal', p => { p.feed = `feeds/../feeds/feed.v1.${d}.json`; }, REASONS.pointer],
    ['absolute path', p => { p.feed = `/public/testnet/feeds/feed.v1.${d}.json`; }, REASONS.pointer],
    ['other origin', p => { p.feed = `https://elsewhere.example/feeds/feed.v1.${d}.json`; }, REASONS.pointer],
    ['protocol relative', p => { p.feed = `//elsewhere.example/feeds/feed.v1.${d}.json`; }, REASONS.pointer],
    ['query', p => { p.feed += '?v=2'; }, REASONS.pointer],
    ['bytes zero', p => { p.bytes = 0; }, REASONS.pointer],
    ['bytes string', p => { p.bytes = String(p.bytes); }, REASONS.pointer],
    ['bytes fraction', p => { p.bytes += 0.5; }, REASONS.pointer],
    ['bytes huge', p => { p.bytes = 10 ** 9; }, REASONS.tooLarge],
    ['feed_kind unknown', p => { p.feed_kind = 'other'; }, REASONS.pointer],
    ['feed_kind fixture', p => { p.feed_kind = 'fixture'; }, REASONS.fixture],
    ['technical projection', p => { p.projection = 'technical'; }, REASONS.pointer],
    ['generated_at format', p => { p.generated_at = '2026-12-24 22:19:55'; }, REASONS.pointer],
    ['generated_at missing zone', p => { p.generated_at = '2026-12-24T22:19:55'; }, REASONS.pointer],
  ];
  for (const [label, edit, reason] of edits) {
    const p = structuredClone(base);
    edit(p);
    cases.push([label, Buffer.from(JSON.stringify(p, null, 2) + '\n'), reason]);
  }
  for (const [label, ptr, reason] of cases) {
    const s = site({ 'current.json': ptr, [objectPath(OFFICIAL)]: OFFICIAL });
    refused(await read(s), reason, label);
    assert.equal(s.calls.length, 1, `${label}: only the pointer was requested`);
  }
  assert.deepEqual([...POINTER_KEYS], ['bytes', 'feed', 'feed_kind', 'generated_at', 'projection', 'schema', 'sha256']);
  assert.equal(pointerProblems(base), null);
});

test('digest divergence: an object that does not hash to the pointer is refused', async () => {
  // The pointer announces OFFICIAL; its path holds another document of the same size.
  const same = Buffer.from(OFFICIAL.toString('utf8').replace('22:19:55', '22:19:56'));
  assert.equal(same.length, OFFICIAL.length);
  refused(await read(site({ 'current.json': pointerFor(OFFICIAL), [objectPath(OFFICIAL)]: same })), REASONS.digest);
});

test('version change: unknown pointer schema or feed schema_version is refused', async () => {
  const v2 = Buffer.from(JSON.stringify({ schema: 'mandate.testnet.feed-pointer/v2', feed: 'feeds/feed.v2.x.json', sha256: sha(OFFICIAL) }));
  const s = site({ 'current.json': v2, [objectPath(OFFICIAL)]: OFFICIAL });
  refused(await read(s), REASONS.pointerVersion, 'pointer v2');
  assert.equal(s.calls.length, 1);
  const feedV2 = emptyVariant(f => { f.schema_version = 'mandate.testnet.feed/v2'; }); // synthetic
  refused(await read(site(published(feedV2))), REASONS.feedVersion, 'feed v2 with a consistent pointer');
});

test('metadata: generated_at, feed_kind and projection must each equal the pointer', async () => {
  // The review's case: only generated_at changed in the pointer.
  refused(await read(site(published(OFFICIAL, pointerFor(OFFICIAL, { generated_at: '2026-01-01T00:00:00Z' })))), REASONS.metadata, 'generated_at');
  refused(await read(site(published(OFFICIAL, pointerFor(OFFICIAL, { feed_kind: 'real' })))), REASONS.metadata, 'feed_kind');
  const technical = emptyVariant(f => { f.projection = 'technical'; }); // synthetic
  refused(await read(site(published(technical, pointerFor(technical, { projection: 'public_confirmed' })))), REASONS.metadata, 'projection');
  const r = await read(site(published(OFFICIAL, pointerFor(OFFICIAL, { generated_at: '2026-01-01T00:00:00Z' }))));
  assert.equal(r.detail, 'generated_at');
});

test('fixtures are refused in production, however they are labelled', async () => {
  // Honest pointer: refused at the pointer, the object is never fetched.
  const s = site(published(PUBLIC_COMPLETE));
  refused(await read(s), REASONS.fixture, 'fixture pointer');
  assert.equal(s.calls.length, 1);
  // Pointer claims a real feed: the feed's own metadata disagrees.
  refused(await read(site(published(PUBLIC_COMPLETE, pointerFor(PUBLIC_COMPLETE, { feed_kind: 'real' })))), REASONS.metadata, 'relabelled pointer');
  // Feed relabelled real as well: the validator recomputes the provenance and refuses it.
  const relabelled = Buffer.from(JSON.stringify({ ...JSON.parse(PUBLIC_COMPLETE.toString('utf8')), feed_kind: 'real' }, null, 2) + '\n');
  refused(await read(site(published(relabelled))), REASONS.feed, 'relabelled feed');
});

test('rollback: a pointer moved back is read exactly as published; notOlderThan refuses it', async () => {
  const older = emptyVariant(f => { f.generated_at = '2026-12-20T10:00:00Z'; }); // synthetic earlier version
  const files = { ...published(OFFICIAL), [objectPath(older)]: older, 'current.json': pointerFor(older) };
  const r = await read(site(files));
  assert.equal(r.status, 'ok', r.detail);
  assert.equal(r.feed.generated_at, '2026-12-20T10:00:00Z');
  assert.equal(r.pointer.generated_at, r.feed.generated_at);
  const s = site(files);
  refused(await read(s, { notOlderThan: '2026-12-24T22:19:55Z' }), REASONS.rollback);
  assert.equal(s.calls.length, 1, 'the older object is never fetched');
  refused(await read(site(files), { notOlderThan: 'yesterday' }), REASONS.rollback);
});

test('pointer swapped between reads: one pointer read, never a mixture, no fallback', async () => {
  const newer = emptyVariant(f => { f.generated_at = '2026-12-26T09:00:00Z'; }); // synthetic
  // The first GET sees the old pointer; any later GET would see the new one.
  const files = (rel, calls) => {
    if (rel === 'current.json') return calls.filter(c => c.url === POINTER_URL).length === 1 ? pointerFor(OFFICIAL) : pointerFor(newer);
    return { [objectPath(OFFICIAL)]: OFFICIAL, [objectPath(newer)]: newer }[rel];
  };
  const s = site(files);
  const r = await read(s);
  assert.equal(r.status, 'ok');
  assert.equal(r.pointer.sha256, sha(OFFICIAL));
  assert.equal(r.feed.generated_at, JSON.parse(OFFICIAL.toString('utf8')).generated_at);
  assert.equal(s.calls.filter(c => c.url === POINTER_URL).length, 1);
  // The old object was already removed: unavailable, and the new pointer is not tried.
  const gone = site((rel, calls) => (rel === 'current.json' ? files(rel, calls) : rel === objectPath(newer) ? newer : undefined));
  refused(await read(gone), REASONS.status);
  assert.equal(gone.calls.filter(c => c.url === POINTER_URL).length, 1);
});

test('out-of-order publication: pointer before its object, or object still uploading', async () => {
  refused(await read(site({ 'current.json': pointerFor(OFFICIAL) })), REASONS.status, 'object not there yet');
  refused(await read(site({ 'current.json': pointerFor(OFFICIAL), [objectPath(OFFICIAL)]: OFFICIAL.subarray(0, 1000) })), REASONS.size, 'partial object');
  refused(await read(site({ [objectPath(OFFICIAL)]: OFFICIAL })), REASONS.status, 'object without pointer');
});

test('redirects, other origins and non-200 answers are refused', async () => {
  const p = pointerFor(OFFICIAL);
  refused(await read(site({ 'current.json': { body: p, redirected: true } })), REASONS.redirect, 'redirected pointer');
  refused(await read(site({ 'current.json': p, [objectPath(OFFICIAL)]: { body: OFFICIAL, url: 'https://cdn.example/x.json' } })), REASONS.redirect, 'object answered from another URL');
  refused(await read(site({ 'current.json': { throws: new TypeError('fetch failed', { cause: new Error('unexpected redirect') }) } })), REASONS.redirect, 'redirect: error');
  refused(await read(site({ 'current.json': { body: p, type: 'opaqueredirect' } })), REASONS.redirect, 'opaque redirect');
  refused(await read(site({ 'current.json': { body: p, type: 'cors' } })), REASONS.origin, 'cors response');
  for (const status of [201, 204, 206, 304, 403, 404, 500]) refused(await read(site({ 'current.json': { body: status === 204 || status === 304 ? null : p, status } })), REASONS.status, `status ${status}`);
  refused(await read(site({ 'current.json': { throws: new TypeError('fetch failed') } })), REASONS.transport, 'network error');
  // Requests that would leave the origin are not even sent.
  for (const [label, opts] of [
    ['pointer on another origin', { pointerUrl: 'https://elsewhere.example/app/public/testnet/current.json' }],
    ['http instead of https', { pointerUrl: 'http://mandate.example/app/public/testnet/current.json' }],
    ['query string', { pointerUrl: POINTER_URL + '?t=1' }],
    ['credentials', { pointerUrl: 'https://u:p@mandate.example/app/public/testnet/current.json' }],
    ['unexpected path', { pointerUrl: ORIGIN + '/app/public/testnet/other.json' }],
    ['no page origin', { origin: undefined }],
    ['bad page origin', { origin: 'mandate.example' }],
  ]) {
    const s = site(published(OFFICIAL));
    refused(await read(s, opts), REASONS.origin, label);
    assert.equal(s.calls.length, 0, `${label}: nothing requested`);
  }
});

test('timeouts: a transport that never answers or a body that stalls', async () => {
  let t = Date.now();
  refused(await read(site({ 'current.json': { hang: true } }), { timeoutMs: 80 }), REASONS.timeout, 'pointer never answers');
  assert.ok(Date.now() - t < 2000);
  t = Date.now();
  refused(await read(site({ 'current.json': pointerFor(OFFICIAL), [objectPath(OFFICIAL)]: { body: OFFICIAL, stall: true } }), { timeoutMs: 80 }), REASONS.timeout, 'object body stalls');
  assert.ok(Date.now() - t < 2000);
});

test('fails closed without the reviewed schema, WebCrypto or a usable transport, and never throws', async () => {
  const s = site(published(OFFICIAL));
  refused(await read(s, { schema: undefined }), REASONS.schema);
  assert.equal(s.calls.length, 0);
  refused(await read(s, { subtle: {} }), REASONS.environment);
  refused(await read(s, { fetch: 'nope' }), REASONS.environment);
  for (const hostile of [async () => null, async () => ({}), async () => { throw null; }, async () => new Proxy({}, { get() { throw new Error('x'); } })]) {
    const r = await readPublishedFeed({ fetch: hostile, origin: ORIGIN, pointerUrl: POINTER_URL, schema, timeoutMs: 200 });
    assert.equal(r.status, 'unavailable');
  }
  // No state between reads: a good read, then a broken one, shows nothing old.
  assert.equal((await read(site(published(OFFICIAL)))).status, 'ok');
  refused(await read(site({ 'current.json': pointerFor(OFFICIAL) })), REASONS.status);
});

test('loadFeedSchema: same-origin, pinned digest of the reviewed copy', async () => {
  const url = ORIGIN + PREFIX + 'data/contracts/mandate.testnet.feed.v1.schema.json';
  const serve = body => async (u, init) => {
    assert.equal(init.cache, 'no-store');
    const r = new Response(u === url ? body : 'nf', { status: u === url ? 200 : 404 });
    Object.defineProperty(r, 'url', { value: u });
    return r;
  };
  assert.equal(sha(SCHEMA_BYTES), FEED_SCHEMA_V1_SHA256);
  const ok = await loadFeedSchema({ fetch: serve(SCHEMA_BYTES), origin: ORIGIN, schemaUrl: url });
  assert.equal(ok.status, 'ok');
  assert.deepEqual(ok.schema, schema);
  refused(await loadFeedSchema({ fetch: serve(Buffer.concat([SCHEMA_BYTES, Buffer.from(' ')])), origin: ORIGIN, schemaUrl: url }), REASONS.schema);
  refused(await loadFeedSchema({ fetch: serve(SCHEMA_BYTES), origin: ORIGIN, schemaUrl: 'https://elsewhere.example/s.json' }), REASONS.origin);
});

test('C-05: only the reason codes the simulator observes are translated; issuer is an actor, not a reason', () => {
  assert.equal(categoryForSimulatorReason('ineligible'), 'recipient_ineligible');
  for (const r of ['issuer', 'suspend', 'reinstate', 'revoke', 'unknown-reason']) assert.equal(categoryForSimulatorReason(r), 'inconclusive', r);
});

// ---------- real loopback transport (node:http on 127.0.0.1, global fetch) ----------
async function loopback(handler) {
  const server = createServer(handler);
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const { address, port } = server.address();
  assert.equal(address, '127.0.0.1');
  return { origin: `http://127.0.0.1:${port}`, close: () => new Promise(r => { server.closeAllConnections?.(); server.close(r); }) };
}

test('loopback: real HTTP, same origin, redirect refused, hanging server times out', async () => {
  const files = { '/m/public/testnet/current.json': pointerFor(OFFICIAL), ['/m/public/testnet/' + objectPath(OFFICIAL)]: OFFICIAL };
  const srv = await loopback((req, res) => {
    if (req.url === '/m/public/testnet/current.json' && req.headers['x-mode'] === 'redirect') return res.writeHead(302, { location: '/m/public/testnet/elsewhere.json' }).end();
    if (req.url.startsWith('/redirect/')) return res.writeHead(302, { location: '/m/public/testnet/current.json' }).end();
    if (req.url.startsWith('/hang/')) return; // never answers
    const b = files[req.url];
    if (!b) return res.writeHead(404).end();
    res.writeHead(200, { 'content-type': 'application/json', 'cache-control': req.url.endsWith('current.json') ? 'no-store' : 'public, max-age=31536000, immutable' }).end(b);
  });
  try {
    const ok = await readPublishedFeed({ origin: srv.origin, pointerUrl: srv.origin + '/m/public/testnet/current.json', schema, timeoutMs: 2000 });
    assert.equal(ok.status, 'ok', ok.detail);
    assert.equal(ok.url, srv.origin + '/m/public/testnet/' + objectPath(OFFICIAL));
    refused(await readPublishedFeed({ origin: srv.origin, pointerUrl: srv.origin + '/redirect/public/testnet/current.json', schema, timeoutMs: 2000 }), REASONS.redirect, 'real 302');
    const t = Date.now();
    refused(await readPublishedFeed({ origin: srv.origin, pointerUrl: srv.origin + '/hang/public/testnet/current.json', schema, timeoutMs: 150 }), REASONS.timeout, 'real hang');
    assert.ok(Date.now() - t < 3000);
    refused(await readPublishedFeed({ origin: 'http://127.0.0.1:1', pointerUrl: srv.origin + '/m/public/testnet/current.json', schema }), REASONS.origin, 'other port is another origin');
  } finally {
    await srv.close();
  }
});
