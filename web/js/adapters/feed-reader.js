// Reader for the published Testnet feed (TASK-010 R2, delivery contract C-01).
//
//   <site>/public/testnet/current.json                  pointer: read once, never cached
//   <site>/public/testnet/feeds/feed.v1.<sha256>.json   immutable object, named by its digest
//
// NOT ACTIVE IN THIS BUILD. No page module imports this file, it is not in the
// distribution include list (tools/dist-include.txt), configuredExternalSource()
// is null and PUBLIC_DISPLAY is false. Activating it is a separate decision.
//
// Contract, in order. Any failure returns { status: 'unavailable', reason }:
// nothing partial, no fallback to an earlier read, no state kept between reads.
//  1. Pointer URL: same origin as the page, http(s), no credentials, query or
//     fragment, path ending in public/testnet/current.json. The default is
//     resolved from this module's own URL, so a site prefix (/mandate/...) is kept.
//  2. Pointer: exactly one GET, cache "no-store", redirects refused, timeout,
//     status 200, size cap. Strict UTF-8 (no BOM), a JSON object with exactly
//     the producer's seven keys: schema (mandate.testnet.feed-pointer/v1),
//     feed (exactly feeds/feed.v1.<sha256>.json), sha256 (64 lower-case hex),
//     bytes (positive integer), feed_kind (real | empty), projection
//     (public_confirmed), generated_at (YYYY-MM-DDTHH:MM:SSZ).
//  3. Feed URL: pointer.feed resolved against the pointer URL; same origin.
//  4. Feed: one GET, redirects refused, timeout, status 200. The raw body is
//     read up to pointer.bytes + 1; its size and SHA-256 are checked on those
//     raw bytes BEFORE any decoding (a CRLF or truncated copy fails here).
//  5. Only then: strict UTF-8, JSON, schema_version exactly
//     mandate.testnet.feed/v1, and generated_at, feed_kind and projection
//     each equal to the pointer.
//  6. validateFeedV1 with the reviewed schema, requirePublic, no fixtures.
//
// A matching SHA-256 binds the object to the pointer. It does not authenticate
// the origin or prove ledger inclusion: that stays with the producer's own
// validation (spec, public projection, digest) before publication.
import { FEED_SCHEMA_V1, PUBLIC_PROJECTION, validateFeedV1 } from './feed-v1.js';

export const POINTER_SCHEMA = 'mandate.testnet.feed-pointer/v1';
export const POINTER_KEYS = Object.freeze(['bytes', 'feed', 'feed_kind', 'generated_at', 'projection', 'schema', 'sha256']);
// SHA-256 of web/data/contracts/mandate.testnet.feed.v1.schema.json, the reviewed copy.
export const FEED_SCHEMA_V1_SHA256 = '87d547a0789a16599cabf34f6f94c5179fe62b5c95dfdff0a825656cf0ed2900';
export const DEFAULTS = Object.freeze({ timeoutMs: 8000, maxPointerBytes: 4096, maxFeedBytes: 2 * 1024 * 1024, maxSchemaBytes: 256 * 1024 });

export const REASONS = Object.freeze({
  environment: 'environment-unsupported', // no fetch, WebCrypto or TextDecoder
  origin: 'origin-refused', // URL not on the page's origin, or not the expected path
  timeout: 'timeout',
  transport: 'transport-failed', // network error, refused redirect
  redirect: 'redirect-refused',
  status: 'http-status', // anything but 200
  tooLarge: 'too-large',
  encoding: 'encoding-invalid', // BOM or invalid UTF-8
  json: 'json-invalid',
  pointer: 'pointer-invalid', // shape, keys, types, path
  pointerVersion: 'pointer-version-unsupported',
  fixture: 'fixture-refused',
  rollback: 'rollback-refused', // older than the caller's notOlderThan
  size: 'size-mismatch',
  digest: 'digest-mismatch',
  feedVersion: 'feed-version-unsupported',
  metadata: 'metadata-mismatch',
  feed: 'feed-invalid', // validateFeedV1 problems
  schema: 'schema-unavailable',
});

const HEX64 = /^[0-9a-f]{64}$/;
const UTC = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$/;
const POINTER_PATH = 'public/testnet/current.json';

class Refusal extends Error {
  constructor(reason, detail = '') {
    super(detail || reason);
    this.reason = reason;
    this.detail = detail;
  }
}
const refuse = (reason, detail) => { throw new Refusal(reason, detail); };
const unavailable = e => Object.freeze({
  status: 'unavailable',
  reason: e instanceof Refusal ? e.reason : REASONS.transport,
  detail: e instanceof Refusal ? e.detail : (e?.constructor?.name || 'Error'),
});
const isObject = v => v !== null && typeof v === 'object' && !Array.isArray(v);

// Resolved from this module's URL (<site>/js/adapters/), so a site prefix is kept.
export function defaultPointerUrl(moduleUrl = import.meta.url) {
  return new URL('../../' + POINTER_PATH, moduleUrl);
}
export function defaultSchemaUrl(moduleUrl = import.meta.url) {
  return new URL('../../data/contracts/mandate.testnet.feed.v1.schema.json', moduleUrl);
}

function environment(options) {
  // Called through globalThis: a detached window.fetch throws "Illegal invocation".
  const fetcher = options.fetch ?? (typeof globalThis.fetch === 'function' ? (...args) => globalThis.fetch(...args) : undefined);
  const subtle = options.subtle ?? globalThis.crypto?.subtle;
  if (typeof fetcher !== 'function' || typeof subtle?.digest !== 'function' || typeof TextDecoder !== 'function') refuse(REASONS.environment);
  const origin = options.origin ?? globalThis.location?.origin;
  let o;
  try { o = new URL(origin); } catch { refuse(REASONS.origin, 'page origin unknown'); }
  if (!['http:', 'https:'].includes(o.protocol) || o.origin !== origin) refuse(REASONS.origin, 'page origin unknown');
  return {
    fetcher, subtle, origin,
    timeoutMs: options.timeoutMs ?? DEFAULTS.timeoutMs,
    maxPointerBytes: options.maxPointerBytes ?? DEFAULTS.maxPointerBytes,
    maxFeedBytes: options.maxFeedBytes ?? DEFAULTS.maxFeedBytes,
    maxSchemaBytes: options.maxSchemaBytes ?? DEFAULTS.maxSchemaBytes,
  };
}

function sameOrigin(raw, env, suffix) {
  let u;
  try { u = new URL(raw); } catch { refuse(REASONS.origin, 'invalid URL'); }
  if (u.origin !== env.origin || u.username || u.password || u.search || u.hash) refuse(REASONS.origin, u.origin);
  if (suffix && !u.pathname.endsWith('/' + suffix)) refuse(REASONS.origin, 'unexpected path');
  return u;
}

// One GET with a hard deadline that also covers reading the body. The deadline
// holds even if the transport ignores the abort signal.
async function getBytes(url, env, { cache, cap, overflow = REASONS.tooLarge }) {
  const ctrl = new AbortController();
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => { ctrl.abort(); reject(new Refusal(REASONS.timeout, url.pathname)); }, env.timeoutMs);
  });
  try {
    return await Promise.race([deadline, (async () => {
      let res;
      try {
        res = await env.fetcher(url.href, { method: 'GET', cache, redirect: 'error', credentials: 'same-origin', mode: 'same-origin', signal: ctrl.signal });
      } catch (e) {
        if (e instanceof Refusal) throw e;
        if (ctrl.signal.aborted) refuse(REASONS.timeout, url.pathname);
        refuse(/redirect/i.test(`${e?.message} ${e?.cause?.message}`) ? REASONS.redirect : REASONS.transport, e?.constructor?.name || 'Error');
      }
      if (res.redirected || (res.url && res.url !== url.href) || res.type === 'opaqueredirect') refuse(REASONS.redirect, res.url || 'redirected');
      if (res.type && !['basic', 'default'].includes(res.type)) refuse(REASONS.origin, `response type ${res.type}`);
      if (res.status !== 200) refuse(REASONS.status, String(res.status));
      const declared = res.headers?.get?.('content-length');
      if (declared != null && /^\d+$/.test(declared) && Number(declared) > cap) refuse(overflow, `declared ${declared}`);
      return await readCapped(res, cap, overflow);
    })()]);
  } catch (e) {
    if (e instanceof Refusal) throw e;
    if (ctrl.signal.aborted) refuse(REASONS.timeout, url.pathname);
    refuse(REASONS.transport, e?.constructor?.name || 'Error');
  } finally {
    clearTimeout(timer);
  }
}

async function readCapped(res, cap, overflow) {
  if (!res.body || typeof res.body.getReader !== 'function') {
    const all = new Uint8Array(await res.arrayBuffer());
    if (all.byteLength > cap) refuse(overflow, String(all.byteLength));
    return all;
  }
  const reader = res.body.getReader();
  const chunks = [];
  let n = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    n += value.byteLength;
    if (n > cap) {
      reader.cancel().catch(() => {});
      refuse(overflow, `more than ${cap - 1} bytes`);
    }
    chunks.push(value);
  }
  const out = new Uint8Array(n);
  let at = 0;
  for (const c of chunks) { out.set(c, at); at += c.byteLength; }
  return out;
}

function decodeJson(bytes) {
  if (bytes.length >= 3 && bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) refuse(REASONS.encoding, 'byte order mark');
  let text;
  try { text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes); } catch { refuse(REASONS.encoding, 'invalid UTF-8'); }
  try { return JSON.parse(text); } catch { refuse(REASONS.json); }
}

async function sha256Hex(subtle, bytes) {
  const d = new Uint8Array(await subtle.digest('SHA-256', bytes));
  return Array.from(d, b => b.toString(16).padStart(2, '0')).join('');
}

export function pointerProblems(p, { maxFeedBytes = DEFAULTS.maxFeedBytes } = {}) {
  if (!isObject(p)) return [REASONS.pointer, 'not an object'];
  if (typeof p.schema === 'string' && p.schema !== POINTER_SCHEMA) return [REASONS.pointerVersion, p.schema];
  const keys = Object.keys(p).sort();
  if (keys.length !== POINTER_KEYS.length || keys.some((k, i) => k !== POINTER_KEYS[i])) return [REASONS.pointer, 'keys ' + keys.join(',')];
  if (p.schema !== POINTER_SCHEMA) return [REASONS.pointerVersion, String(p.schema)];
  if (typeof p.sha256 !== 'string' || !HEX64.test(p.sha256)) return [REASONS.pointer, 'sha256'];
  if (p.feed !== `feeds/feed.v1.${p.sha256}.json`) return [REASONS.pointer, 'feed path'];
  if (!Number.isSafeInteger(p.bytes) || p.bytes < 1) return [REASONS.pointer, 'bytes'];
  if (p.bytes > maxFeedBytes) return [REASONS.tooLarge, String(p.bytes)];
  if (p.feed_kind === 'fixture') return [REASONS.fixture, 'pointer'];
  if (!['real', 'empty'].includes(p.feed_kind)) return [REASONS.pointer, 'feed_kind'];
  if (p.projection !== PUBLIC_PROJECTION) return [REASONS.pointer, 'projection'];
  if (typeof p.generated_at !== 'string' || !UTC.test(p.generated_at)) return [REASONS.pointer, 'generated_at'];
  return null;
}

// Reads the reviewed schema copy and checks its pinned digest before use.
export async function loadFeedSchema(options = {}) {
  try {
    const env = environment(options);
    const url = sameOrigin(options.schemaUrl ?? defaultSchemaUrl(), env);
    const bytes = await getBytes(url, env, { cache: 'no-store', cap: env.maxSchemaBytes });
    if (await sha256Hex(env.subtle, bytes) !== FEED_SCHEMA_V1_SHA256) refuse(REASONS.schema, 'digest');
    const schema = decodeJson(bytes);
    if (!isObject(schema)) refuse(REASONS.schema, 'not an object');
    return Object.freeze({ status: 'ok', schema });
  } catch (e) {
    return unavailable(e);
  }
}

// Never throws. Returns { status: 'ok', feed, pointer, url } or
// { status: 'unavailable', reason, detail }.
export async function readPublishedFeed(options = {}) {
  try {
    const env = environment(options);
    if (!isObject(options.schema)) refuse(REASONS.schema, 'no reviewed schema');
    const pointerUrl = sameOrigin(options.pointerUrl ?? defaultPointerUrl(), env, POINTER_PATH);

    const pointer = decodeJson(await getBytes(pointerUrl, env, { cache: 'no-store', cap: env.maxPointerBytes }));
    const bad = pointerProblems(pointer, env);
    if (bad) refuse(...bad);
    if (options.notOlderThan != null) {
      if (typeof options.notOlderThan !== 'string' || !UTC.test(options.notOlderThan)) refuse(REASONS.rollback, 'invalid notOlderThan');
      if (pointer.generated_at < options.notOlderThan) refuse(REASONS.rollback, pointer.generated_at);
    }

    const feedUrl = sameOrigin(new URL(pointer.feed, pointerUrl), env);
    if (feedUrl.href !== new URL(`feeds/feed.v1.${pointer.sha256}.json`, pointerUrl).href) refuse(REASONS.pointer, 'feed path');
    // Read at most one byte more than announced: a longer object is a size mismatch.
    const raw = await getBytes(feedUrl, env, { cache: 'default', cap: pointer.bytes + 1, overflow: REASONS.size });
    if (raw.byteLength !== pointer.bytes) refuse(REASONS.size, `${raw.byteLength} != ${pointer.bytes}`);
    if (await sha256Hex(env.subtle, raw) !== pointer.sha256) refuse(REASONS.digest);

    const feed = decodeJson(raw);
    if (!isObject(feed)) refuse(REASONS.json, 'not an object');
    if (feed.schema_version !== FEED_SCHEMA_V1) refuse(REASONS.feedVersion, String(feed.schema_version));
    for (const k of ['generated_at', 'feed_kind', 'projection']) if (feed[k] !== pointer[k]) refuse(REASONS.metadata, k);
    const problems = validateFeedV1(feed, { schema: options.schema, allowFixtures: false, requirePublic: true });
    if (problems.length) refuse(feed.feed_kind === 'fixture' ? REASONS.fixture : REASONS.feed, problems[0]);

    return Object.freeze({
      status: 'ok',
      feed,
      url: feedUrl.href,
      pointer: Object.freeze({ sha256: pointer.sha256, bytes: pointer.bytes, generated_at: pointer.generated_at, feed_kind: pointer.feed_kind, projection: pointer.projection }),
    });
  } catch (e) {
    return unavailable(e);
  }
}
