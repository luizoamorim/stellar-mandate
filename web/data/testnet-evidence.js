// Legacy manual slot for Stellar Testnet evidence (kept empty).
//
// There is NO Testnet deployment yet, so this list MUST stay empty, and this
// build displays none of these records whatever `status` says: records are
// only format-checked and counted (js/evidence.js). Real evidence arrives
// through the mandate.testnet.feed/v1 adapter instead (js/adapters/), which
// also displays nothing in this build. See docs/TASK-010-evidence-adapter.md.
//
// When a deployment exists, append records with exactly these fields:
//   {
//     network: 'testnet',
//     operation: 'deploy' | 'issue' | 'transfer' | 'revoke',
//     contract: 'C...',          // contract StrKey (checksum is verified)
//     txHash: '<64 lowercase hex>',
//     ledger: 123456,            // ledger sequence, positive integer
//     outcome: 'success' | 'failed',
//     observedAt: '2027-01-01T12:00:00Z',            // ISO-8601, UTC
//     explorerUrl: 'https://stellar.expert/explorer/testnet/tx/<txHash>'
//                  // or 'https://horizon-testnet.stellar.org/transactions/<txHash>'
//   }
// js/adapters/testnet-format.js only checks the FORMAT and counts malformed
// records. A well-formed record is not proof of execution, and this build
// displays NONE of these records: display needs a network confirmation bound
// to each record (TASK-010), which is not implemented. Changing `status` does
// not display anything.

export const TESTNET_EVIDENCE = {
  source: 'stellar-testnet',
  status: 'not-deployed',
  records: [],
};
