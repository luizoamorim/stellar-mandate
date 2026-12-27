//! Mandate — shared ABI for the four TASK-004 contracts (no implementation).
//!
//! This crate holds only what two or more contracts or their clients must
//! agree on:
//! - storage-independent types: [`Mandate`], [`State`], [`Ctx`], [`Config`];
//! - typed errors of each contract;
//! - the encoding of the two authorizations checked by the Gate:
//!   [`attest_args`] (Executor, invocation scope) and [`agent_args`] (agent,
//!   the TASK-001 tuple, unchanged);
//! - the declared clients ([`GateClient`], [`ExecutorClient`],
//!   [`RwaTokenClient`], [`IdentityClient`]). Each contract implements the
//!   corresponding trait with `#[contractimpl]`, so the compiler rejects any
//!   divergence between the declared interface and the exported functions;
//! - the deterministic deployment salts.
//!
//! The Executor depends only on this crate, never on the Gate implementation.
//! The domains `exec` and `move` and the argument order are the ones reviewed
//! in TASK-002 Phase 2 (G5, G6).
#![no_std]

use soroban_sdk::{
    contractclient, contracterror, contractevent, contracttype, symbol_short, Address, Bytes, BytesN,
    Env, IntoVal, String, Val, Vec,
};
pub use stellar_tokens::rwa::compliance::{AccountSnapshot, TransferKind};

// ------------------------------------------------------------------ types

/// Immutable mandate terms (Gate, persistent key `Grant(id)`).
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Mandate {
    pub principal: Address,
    pub agent: Address,
    pub payee: Address,
    pub cap: i128,
    pub expires: u32,
}

/// Mutable per-mandate state (Gate, persistent key `State(id)`, created only by `issue`).
///
/// Three separate identifiers (G6):
/// - `seq`: the mandate sequence, part of the tuple signed by the agent;
/// - the agent's credential nonce lives in the host (AddressV2), never here;
/// - `last_corr`: correlation nonce of the last consumed context (generated
///   and attested by the Executor, not signed by the agent).
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct State {
    pub spent: i128,
    pub seq: u32,
    pub revoked: bool,
    pub last_corr: u64,
}

/// Staged context (Gate, temporary key `Ctx(from, to)`).
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Ctx {
    pub id: u32,
    pub amount: i128,
    pub corr: u64,
    pub ledger: u32,
}

/// Immutable Gate configuration, written only by its constructor (G7).
/// The four roles (issuer, token, Executor, the Gate itself) are distinct.
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Config {
    pub issuer: Address,
    pub token: Address,
    pub executor: Address,
}

// ------------------------------------------------------------------ errors

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum GateError {
    WrongToken = 1,
    UnsupportedKind = 2,
    WrongSpender = 3,
    NoContext = 4,
    StaleContext = 5,
    ContextMismatch = 6,
    UnknownMandate = 7,
    NoState = 8,
    PairMismatch = 9,
    Revoked = 10,
    Expired = 11,
    CapExceeded = 12,
    InvalidAmount = 13,
    Overflow = 14,
    AlreadyIssued = 15,
    InvalidMandate = 16,
    StateExists = 17,
    InvalidConfig = 18,
}

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum ExecError {
    /// Postcondition: the Gate hook did not consume the context (callback missing).
    NotConsumed = 901,
    /// The Gate `Config` does not name this Executor, or names the Gate as token.
    WrongWiring = 902,
}

/// Token errors of its own. OpenZeppelin errors keep their codes
/// (`FungibleTokenError` 100.., `RWAError` 300.., `PausableError` 1000).
#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum TokenError {
    /// `mint` with `amount <= 0`.
    InvalidAmount = 4001,
    /// Constructor with coinciding roles (issuer, compliance, identity, token).
    InvalidConfig = 4002,
}

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum IdentityError {
    /// The account has no eligibility record (absence means ineligible).
    NotEligible = 1,
}

// ------------------------------------------------------------------ events
//
// TASK-005. Emitted ONLY by the Gate, once per confirmed state transition.
// Topics: [event name, mandate id]. Data: a map with a schema version `v` and
// the minimum needed to reconcile with `State` (no addresses, credentials,
// nonces, signatures or identity data). Network, contract, transaction,
// ledger and event index belong to the indexer, not to the payload.
// A failed or reverted invocation confirms no event.

/// Version of the payload schema of the three Gate events (field `v`).
pub const EVENT_SCHEMA_V: u32 = 1;

/// After `Grant(id)` and `State(id)` are created and their TTL extended.
#[contractevent(topics = ["mandate_issued"])]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MandateIssued {
    #[topic]
    pub id: u32,
    pub v: u32,
    pub expires: u32,
}

/// Only on the transition `revoked: false -> true`; a repeated revoke emits
/// nothing. `seq` is the mandate sequence at revocation.
#[contractevent(topics = ["mandate_revoked"])]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MandateRevoked {
    #[topic]
    pub id: u32,
    pub v: u32,
    pub seq: u32,
}

/// After `State(id)` is written by the transfer hook. `seq_after` is the new
/// sequence (unique per mandate: deduplication key with the id), `amount` the
/// units moved (sum over a mandate = `State.spent`).
#[contractevent(topics = ["mandate_executed"])]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MandateExecuted {
    #[topic]
    pub id: u32,
    pub v: u32,
    pub seq_after: u32,
    pub amount: i128,
}

// ------------------------------------------------------- signed arguments

/// Executor attestation arguments (invocation scope, A9-H):
/// `(exec, id, from, to, amount, corr)`.
pub fn attest_args(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) -> Vec<Val> {
    (symbol_short!("exec"), id, from.clone(), to.clone(), amount, corr).into_val(e)
}

/// Arguments signed by the agent: the TASK-001 tuple, unchanged (G5):
/// `(move, token, spender, id, seq, from, to, amount)`.
#[allow(clippy::too_many_arguments)]
pub fn agent_args(
    e: &Env,
    token: &Address,
    spender: &Address,
    id: u32,
    seq: u32,
    from: &Address,
    to: &Address,
    amount: i128,
) -> Vec<Val> {
    (
        symbol_short!("move"),
        token.clone(),
        spender.clone(),
        id,
        seq,
        from.clone(),
        to.clone(),
        amount,
    )
        .into_val(e)
}

// ---------------------------------------------------------- deployment

/// Labels of the deterministic deployment salts (TASK-004-PLAN §8).
pub const SALT_IDENTITY: &str = "mandate:testnet:v1:identity";
pub const SALT_GATE: &str = "mandate:testnet:v1:gate";
pub const SALT_EXECUTOR: &str = "mandate:testnet:v1:executor";
pub const SALT_TOKEN: &str = "mandate:testnet:v1:rwa-token";

/// Salt = SHA-256 of the label's UTF-8 bytes (32 bytes). The contract address
/// is then `SHA-256(HashIdPreimage::ContractId { network_id,
/// ContractIdPreimage::Address { deployer, salt } })`, so it depends on the
/// network and on the deployer address.
pub fn salt(e: &Env, label: &str) -> BytesN<32> {
    e.crypto().sha256(&Bytes::from_slice(e, label.as_bytes())).into()
}

// ---------------------------------------------------- declared clients

/// MandateGate: mandate policy and the RWA compliance hooks it supports.
#[contractclient(name = "GateClient")]
pub trait GateInterface {
    /// Requires the principal and the issuer. Creates `Grant(id)` and `State(id)` together.
    fn issue(e: Env, id: u32, m: Mandate);
    /// Requires the principal. Terminal and idempotent.
    fn revoke(e: Env, id: u32);
    /// Only the configured Executor (invoker). Overwrites `Ctx(from, to)`.
    fn stage(e: Env, id: u32, from: Address, to: Address, amount: i128, corr: u64);
    /// Compliance hook called by the configured token after `transfer_from`.
    fn transferred(e: Env, from: AccountSnapshot, to: AccountSnapshot, amount: i128, kind: TransferKind, token: Address);
    /// Compliance hook called by the configured token after `mint`.
    fn created(e: Env, to: AccountSnapshot, amount: i128, token: Address);
    fn config(e: Env) -> Config;
    fn grant(e: Env, id: u32) -> Option<Mandate>;
    fn state(e: Env, id: u32) -> Option<State>;
    fn ctx(e: Env, from: Address, to: Address) -> Option<Ctx>;
}

/// Executor: the only operational function.
#[contractclient(name = "ExecutorClient")]
pub trait ExecutorInterface {
    /// Returns the consumed correlation nonce (equal to `State.last_corr`).
    fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64;
}

/// RWA token: delegated movement only (no `transfer`, forced, recovery, burn,
/// freeze, pause, compliance or identity change, or upgrade).
#[contractclient(name = "RwaTokenClient")]
pub trait RwaTokenInterface {
    /// Requires the issuer. Runs the OpenZeppelin `RWA::mint` (identity, `created` hook).
    fn mint(e: Env, to: Address, amount: i128);
    /// Requires the owner (OpenZeppelin `Base::approve`).
    fn approve(e: Env, owner: Address, spender: Address, amount: i128, live_until_ledger: u32);
    /// Requires the spender (OpenZeppelin `RWA::transfer_from`, `transferred` hook).
    fn transfer_from(e: Env, spender: Address, from: Address, to: Address, amount: i128);
    fn balance(e: Env, owner: Address) -> i128;
    fn allowance(e: Env, owner: Address, spender: Address) -> i128;
    fn total_supply(e: Env) -> i128;
    fn decimals(e: Env) -> u32;
    fn name(e: Env) -> String;
    fn symbol(e: Env) -> String;
    fn compliance(e: Env) -> Address;
    fn identity_verifier(e: Env) -> Address;
    fn issuer(e: Env) -> Address;
}

/// Demo identity verifier: eligibility set by an administrator. Not KYC.
#[contractclient(name = "IdentityClient")]
pub trait IdentityInterface {
    /// Requires the administrator. `false` removes the record.
    fn set_eligible(e: Env, account: Address, eligible: bool);
    /// Fails with `IdentityError::NotEligible` when there is no record.
    fn verify_identity(e: Env, account: Address);
    fn is_eligible(e: Env, account: Address) -> bool;
    fn admin(e: Env) -> Address;
}
