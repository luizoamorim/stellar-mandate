//! Executor — TASK-002 Fase 2 (A9-H). Spender único, controlado pelo emissor.
//!
//! Superfície exportada: `__constructor(gate)` e `execute`. Sem upgrade, sem
//! setter, sem inicialização aberta (N-04) e sem chamadas `try_` (falhas da
//! transferência sempre propagam, revertendo a invocação inteira).
//!
//! Ligação Gate/Executor sem dependência circular aberta:
//! 1. o endereço do Executor é calculado antes (deployer + salt, determinístico);
//! 2. o Gate é criado com esse endereço na `Config` (construtor);
//! 3. o Executor é criado nesse endereço com o endereço do Gate (construtor) e
//!    verifica que a `Config` do Gate aponta para ele mesmo. Senão, falha.
use soroban_sdk::{
    auth::{ContractContext, InvokerContractAuthEntry, SubContractInvocation},
    contract, contracterror, contractimpl, contracttype, panic_with_error, token::TokenClient,
    vec, Address, Env, Symbol,
};

use crate::gate::{attest_args, GateClient};

#[contracttype]
#[derive(Clone)]
pub enum ExKey {
    Gate,
    Token,
}

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum ExecError {
    /// Pós-condição: o hook do Gate não consumiu o contexto (callback ausente).
    NotConsumed = 901,
    /// A `Config` do Gate não aponta para este Executor.
    WrongWiring = 902,
}

// ------------------------------------------------------------------ lógica
// Funções internas (não exportadas). `Executor::execute` usa exatamente `run`.

pub(crate) fn construct(e: &Env, gate: &Address) {
    let c = GateClient::new(e, gate).config();
    if c.executor != e.current_contract_address() || &c.token == gate {
        panic_with_error!(e, ExecError::WrongWiring);
    }
    let s = e.storage().instance();
    s.set(&ExKey::Gate, gate);
    s.set(&ExKey::Token, &c.token);
}

pub(crate) fn gate(e: &Env) -> Address {
    e.storage().instance().get(&ExKey::Gate).unwrap()
}

pub(crate) fn token(e: &Env) -> Address {
    e.storage().instance().get(&ExKey::Token).unwrap()
}

pub(crate) fn stage(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) {
    GateClient::new(e, &gate(e)).stage(&id, from, to, &amount, &corr);
}

/// Atestação de invoker: vale só para a PRÓXIMA sub-chamada deste frame.
pub(crate) fn attest(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) {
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

pub(crate) fn pull(e: &Env, from: &Address, to: &Address, amount: i128) {
    TokenClient::new(e, &token(e)).transfer_from(&e.current_contract_address(), from, to, &amount);
}

pub(crate) fn require_consumed(e: &Env, from: &Address, to: &Address) {
    if GateClient::new(e, &gate(e)).ctx(from, to).is_some() {
        panic_with_error!(e, ExecError::NotConsumed);
    }
}

/// Caminho operacional único: stage -> attest -> transfer_from -> pós-condição.
pub(crate) fn run(e: &Env, id: u32, from: &Address, to: &Address, amount: i128) -> u64 {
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

    /// Retorna o nonce de correlação consumido (igual a `State.last_corr`).
    pub fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64 {
        run(&e, id, &from, &to, amount)
    }
}
