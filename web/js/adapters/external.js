// Boundary for evidence that comes from OUTSIDE this page (TASK-010).
//
// Supported: mandate.testnet.feed/v1 (TASK-007), validated by ./feed-v1.js
// against the vendored schema and every derived-field rule of the producer.
//
// Not enabled in this build:
//   - No feed source is configured (`configuredExternalSource()` is null).
//     The page loads no feed, no schema and makes no network request. The
//     delivery reader for C-01 (./feed-reader.js) exists and is tested
//     offline, but nothing imports it and it is not distributed.
//   - PUBLIC_DISPLAY is false: even a valid feed yields `displayable: []`.
//   - Fixture feeds are refused here. Only isolated tests call the adapter
//     with `allowFixtures`, and they do it on ./feed-v1.js directly.
// When display is enabled later, only a `real` feed in the producer's
// `public_confirmed` projection (terminal confirmations only) may qualify.
//
// The browser simulation and the recorded local Rust tests never pass
// through this boundary.
import { FEED_SCHEMA_V1, PUBLIC_PROJECTION, STAGES, stageOf, validateFeedV1, feedView } from './feed-v1.js';

export const STATUS = Object.freeze({
  notConfigured: 'not-configured', // no external source is set up (current state)
  rejected: 'rejected', // unknown schema, invalid feed, fixture outside tests
  empty: 'empty', // valid feed with no evidence: the page stays exactly as it is
  accepted: 'accepted-not-displayed', // valid, but public display is disabled
});
export const SUPPORTED_SCHEMAS = Object.freeze([FEED_SCHEMA_V1]);
export const PUBLIC_DISPLAY = false;

// Production entry point. Fixtures are never allowed here. It never throws:
// any input yields a status, and a failure is a rejection (fail closed).
export function evaluateExternal(doc, options = {}) {
  try {
    return evaluate(doc, options);
  } catch (e) {
    return { schemaId: null, feedKind: null, stages: {}, displayable: [], publicDisplay: PUBLIC_DISPLAY, status: STATUS.rejected, problems: [`feed refused: internally inconsistent (${e?.constructor?.name || 'Error'})`] };
  }
}

function evaluate(doc, { schema } = {}) {
  const base = { schemaId: null, feedKind: null, problems: [], stages: {}, displayable: [], publicDisplay: PUBLIC_DISPLAY };
  if (doc == null) return { ...base, status: STATUS.notConfigured };
  const schemaId = doc && typeof doc === 'object' && !Array.isArray(doc) && typeof doc.schema_version === 'string' ? doc.schema_version : null;
  if (!SUPPORTED_SCHEMAS.includes(schemaId)) return { ...base, schemaId, status: STATUS.rejected, problems: ['unsupported-schema'] };
  const problems = validateFeedV1(doc, { schema, allowFixtures: false });
  if (problems.length) return { ...base, schemaId, status: STATUS.rejected, problems };
  const stages = Object.fromEntries(STAGES.map(s => [s, 0]));
  for (const sc of doc.scenarios) for (const st of sc.steps) for (const e of st.evidence) stages[stageOf(e)]++;
  const eligibleLater = doc.feed_kind === 'real' && doc.projection === PUBLIC_PROJECTION;
  return {
    ...base,
    schemaId,
    feedKind: doc.feed_kind,
    status: doc.feed_kind === 'empty' ? STATUS.empty : STATUS.accepted,
    stages,
    eligibleForPublicDisplayLater: eligibleLater,
    view: feedView(doc),
    displayable: [], // the public display path is intentionally not implemented (PUBLIC_DISPLAY = false)
  };
}

// No external source is configured in this build.
export function configuredExternalSource() {
  return null;
}
