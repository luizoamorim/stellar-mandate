//! SOMENTE TESTE. Baseline A3+A9 para regressão (T04) e custo (T19, N-02).
//!
//! `GateA3` compõe as MESMAS funções internas do Gate definitivo, omitindo
//! apenas `require_attestation` (sem verificação). `ExecA3` compõe as mesmas
//! funções do Executor definitivo, omitindo apenas `attest` (sem emissão).
//! Assim a diferença medida é exatamente a atestação completa.
use soroban_sdk::{contract, contractimpl, Address, Env};
use stellar_tokens::rwa::compliance::{AccountSnapshot, TransferKind};

use crate::executor as ex;
use crate::gate::{self as g, Config, Ctx, Mandate, State};

#[contract]
pub struct GateA3;

#[contractimpl]
impl GateA3 {
    pub fn __constructor(e: Env, cfg: Config) {
        g::construct(&e, &cfg);
    }
    pub fn issue(e: Env, id: u32, m: Mandate) {
        g::issue(&e, id, &m);
    }
    pub fn revoke(e: Env, id: u32) {
        g::revoke(&e, id);
    }
    pub fn stage(e: Env, id: u32, from: Address, to: Address, amount: i128, corr: u64) {
        g::stage(&e, id, &from, &to, amount, corr);
    }
    pub fn transferred(
        e: Env,
        from: AccountSnapshot,
        to: AccountSnapshot,
        amount: i128,
        kind: TransferKind,
        token: Address,
    ) {
        let (_c, x, spender) = g::take_context(&e, &from, &to, amount, &kind, &token);
        // (sem require_attestation)
        g::settle(&e, &x, &from.address, &to.address, amount, &token, &spender);
    }
    pub fn config(e: Env) -> Config {
        g::config(&e)
    }
    pub fn grant(e: Env, id: u32) -> Option<Mandate> {
        e.storage().persistent().get(&g::Key::Grant(id))
    }
    pub fn state(e: Env, id: u32) -> Option<State> {
        e.storage().persistent().get(&g::Key::State(id))
    }
    pub fn ctx(e: Env, from: Address, to: Address) -> Option<Ctx> {
        e.storage().temporary().get(&g::Key::Ctx(from, to))
    }
}

#[contract]
pub struct ExecA3;

#[contractimpl]
impl ExecA3 {
    pub fn __constructor(e: Env, gate: Address) {
        ex::construct(&e, &gate);
    }
    /// `executor::run` sem `attest`.
    pub fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64 {
        let corr: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, corr);
        ex::pull(&e, &from, &to, amount);
        ex::require_consumed(&e, &from, &to);
        corr
    }
}
