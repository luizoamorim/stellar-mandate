// Evidence registry. Three sources, never mixed:
//   browser-simulation  - produced live by js/engine.js in this tab
//   local-rust-test     - recorded output of the local cargo test run
//   stellar-testnet     - external network evidence: none is displayed
//
// External evidence (TASK-010) arrives only as a mandate.testnet.feed/v1
// document, validated by js/adapters/feed-v1.js. No source is configured and
// public display is disabled (js/adapters/external.js), so nothing external
// is ever displayed by this build. The manual slot below is kept empty.
// The old declarative `status: 'network-verified'` switch no longer displays
// anything: a global flag cannot prove that each record was checked.
import { LOCAL_TEST_RUN } from '../data/local-tests.js';
import { TESTNET_EVIDENCE } from '../data/testnet-evidence.js';
import { SOURCE as SIMULATION } from './engine.js';
import { wellFormedTestnetRecord } from './adapters/testnet-format.js';
import { evaluateExternal, configuredExternalSource, SUPPORTED_SCHEMAS } from './adapters/external.js';

export { wellFormedTestnetRecord, validContractStrKey, crc16xmodem, validUtcTimestamp, FUTURE_TOLERANCE_MS } from './adapters/testnet-format.js';
export const validTestnetRecord = wellFormedTestnetRecord;

export const SOURCES = { simulation: SIMULATION, local: LOCAL_TEST_RUN.source, testnet: TESTNET_EVIDENCE.source };

// Manual slot (data/testnet-evidence.js): format-checked, counted, never displayed.
export function testnetEvidenceFrom(slot) {
  const wellFormed = slot.records.filter(r => wellFormedTestnetRecord(r));
  return {
    source: slot.source,
    status: slot.records.length ? 'pending-network-verification' : slot.status,
    records: [], // displayable records: none until per-record network confirmation exists
    wellFormed: wellFormed.length,
    rejected: slot.records.length - wellFormed.length,
  };
}

export function testnetEvidence() {
  return testnetEvidenceFrom(TESTNET_EVIDENCE);
}

// Summary for the page and the JSON export. The feed view is not exported:
// nothing external is displayed or redistributed by this build.
export function externalEvidence(source = configuredExternalSource(), options = {}) {
  const { view, ...result } = evaluateExternal(source, options);
  return { ...result, supportedSchemas: [...SUPPORTED_SCHEMAS] };
}

export function localTests() {
  return LOCAL_TEST_RUN;
}
