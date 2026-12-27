//! Executor — TASK-004 (Wasm), extracted from the TASK-002 Phase 2 A9-H Executor
//! (`reference/task-002-native/src/executor.rs`). The only spender, controlled
//! by the issuer.
//!
//! Exported surface: `__constructor(gate)` and `execute`. No upgrade, no
//! setter, no open initialization (N-04) and no `try_` calls (transfer
//! failures always propagate and revert the whole invocation).
//!
//! Gate/Executor wiring without an open circular dependency:
//! 1. the Executor address is computed beforehand (deployer + salt);
//! 2. the Gate is created with that address in its `Config` (constructor);
//! 3. the Executor is created at that address with the Gate address
//!    (constructor), reads `Gate.config()` and requires that it names this
//!    Executor; otherwise creation fails with `WrongWiring`. The Gate must
//!    therefore exist before the Executor (mandatory order Gate -> Executor).
//!
//! Change from the reference (TASK-004): depends only on `mandate-interfaces`
//! (declared `GateClient` and `attest_args`), never on the Gate
//! implementation. The internal functions are `pub` in the rlib (test-only
//! compositions) but are not contract functions.
#![no_std]

use mandate_interfaces::{attest_args, ExecError, ExecutorInterface, GateClient};
use soroban_sdk::{
    auth::{ContractContext, InvokerContractAuthEntry, SubContractInvocation},
    contract, contractimpl, contracttype, panic_with_error, token::TokenClient, vec, Address, Env,
    Symbol,
};

#[contracttype]
#[derive(Clone)]
pub enum ExKey {
    Gate,
    Token,
}

// ------------------------------------------------------------------ lógica
// Funções internas (não exportadas). `Executor::execute` usa exatamente `run`.

pub fn construct(e: &Env, gate: &Address) {
    let c = GateClient::new(e, gate).config();
    if c.executor != e.current_contract_address() || &c.token == gate {
        panic_with_error!(e, ExecError::WrongWiring);
    }
    let s = e.storage().instance();
    s.set(&ExKey::Gate, gate);
    s.set(&ExKey::Token, &c.token);
}

pub fn gate(e: &Env) -> Address {
    e.storage().instance().get(&ExKey::Gate).unwrap()
}

pub fn token(e: &Env) -> Address {
    e.storage().instance().get(&ExKey::Token).unwrap()
}

pub fn stage(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) {
    GateClient::new(e, &gate(e)).stage(&id, from, to, &amount, &corr);
}

/// Atestação de invoker: vale só para a PRÓXIMA sub-chamada deste frame.
pub fn attest(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) {
    e.authorize_as_current_contract(vec![
        e,
        InvokerContractAuthEntry::Contract(SubContractInvocation {
            context: ContractContext {
                contract: gate(e),
                fn_name: Symbol::new(e, "transferred"),
                args: attest_args(e, id, from, to, amount, corr),
            },
            sub_invocations: vec![e],
        }),
    ]);
}

pub fn pull(e: &Env, from: &Address, to: &Address, amount: i128) {
    TokenClient::new(e, &token(e)).transfer_from(&e.current_contract_address(), from, to, &amount);
}

pub fn require_consumed(e: &Env, from: &Address, to: &Address) {
    if GateClient::new(e, &gate(e)).ctx(from, to).is_some() {
        panic_with_error!(e, ExecError::NotConsumed);
    }
}

/// Caminho operacional único: stage -> attest -> transfer_from -> pós-condição.
pub fn run(e: &Env, id: u32, from: &Address, to: &Address, amount: i128) -> u64 {
    let corr: u64 = e.prng().gen();
    stage(e, id, from, to, amount, corr);
    attest(e, id, from, to, amount, corr);
    pull(e, from, to, amount);
    require_consumed(e, from, to);
    corr
}

// ---------------------------------------------------------------- contrato
#[contract]
pub struct Executor;

#[contractimpl]
impl Executor {
    pub fn __constructor(e: Env, gate: Address) {
        construct(&e, &gate);
    }
}

#[contractimpl]
impl ExecutorInterface for Executor {
    /// Retorna o nonce de correlação consumido (igual a `State.last_corr`).
    fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64 {
        run(&e, id, &from, &to, amount)
    }
}
