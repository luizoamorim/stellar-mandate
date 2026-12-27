//! Mandate — TASK-004 integration suite (test-only crate, never built to Wasm).
//!
//! Two parts:
//! 1. [`harness`] (public, used by `tests/*.rs`): the four contracts deployed
//!    at precomputed deterministic addresses and bootstrapped only through
//!    public APIs and real authorizations, as native contracts or as the real
//!    Wasm artifacts (`target/wasm32v1-none/release/*.wasm`).
//! 2. The TASK-002 suite (`tests`, `signed`, `phase2`, `cfg(test)`), ported from
//!    `reference/task-002-native/` to run against the EXTRACTED contracts. The
//!    `gate` and `executor` modules below re-export the extracted crates under
//!    the paths the suite already uses, so the suite's sources stay
//!    byte-identical except for the changes listed in
//!    docs/TASK-004-IMPLEMENTATION.md.

/// TASK-002 path `crate::gate` -> extracted `mandate-gate` + shared ABI.
pub mod gate {
    pub use mandate_gate::{
        config, construct, issue, load, on_created, require_attestation, revoke, settle, stage,
        take_context, ttl_target, Key, MandateGate as Gate, TTL_MARGIN,
    };
    pub use mandate_interfaces::{
        agent_args, attest_args, Config, Ctx, GateClient, GateError, Mandate, State,
    };
}

/// TASK-002 path `crate::executor` -> extracted `executor` + shared ABI.
pub mod executor {
    pub use ::executor::{
        attest, construct, gate, pull, require_consumed, run, stage, token, ExKey, Executor,
    };
    pub use mandate_interfaces::{ExecError, ExecutorClient};
}

/// Test-only Executor variants and external callers (TASK-002 Phase 2), shared
/// by the ported suite and the TASK-004 harness.
#[path = "phase2/adversary.rs"]
pub mod adversary;

pub mod harness;

pub use executor::{ExecError, Executor, ExecutorClient};
pub use gate::{Config, Ctx, Gate, GateClient, GateError, Mandate, State};

#[cfg(test)]
mod fixtures;
#[cfg(test)]
use {
    fixtures::*,
    soroban_sdk::{contract, contractimpl, symbol_short, Address, Env, IntoVal},
    stellar_tokens::{fungible::Base, rwa::RWA},
};

#[cfg(test)]
mod phase2;
#[cfg(test)]
mod signed;
#[cfg(test)]
mod tests;
