//! MandateGate — TASK-004 (Wasm), extracted from the TASK-002 Phase 2 A9-H Gate
//! (`reference/task-002-native/src/gate.rs`, reviewed and remediated).
//! Mandate policy controlled by the issuer, installed as the compliance of the
//! RWA token (OpenZeppelin stellar-tokens 0.8.0).
//!
//! Guarantees (docs/TASK-002-PHASE2-REPORT.md §2, docs/TASK-004-IMPLEMENTATION.md):
//! - A staged context is consumed only inside a frame where the configured
//!   Executor attested exactly `(id, from, to, amount, corr)` before its next
//!   sub-call (the `transfer_from` that triggers this hook).
//! - The attestation does NOT prove that the context was staged in that same
//!   frame (N-01, SP-4c). The origin of the context is a trust assumption on
//!   the Executor's code, which is minimal, has no upgrade path and is bound by
//!   address in `Config`.
//! - The agent's authorization is independent and checked here, with the
//!   TASK-001 tuple: (move, token, spender, id, seq, from, to, amount).
//!
//! TASK-005: emits `mandate_issued`, `mandate_revoked` and `mandate_executed`
//! (schemas in `mandate-interfaces`), once per confirmed transition.
//!
//! Changes from the reference (TASK-004): shared types, errors and encodings
//! come from `mandate-interfaces`; the internal functions are `pub` in the rlib
//! (used by the test-only compositions in `integration-tests`) but are not
//! contract functions; the `created` hook is added (mint through `RWA::mint`).
#![no_std]

use mandate_interfaces::{
    agent_args, attest_args, AccountSnapshot, Config, Ctx, GateError, GateInterface, Mandate,
    MandateExecuted, MandateIssued, MandateRevoked, State, TransferKind, EVENT_SCHEMA_V,
};
use soroban_sdk::{contract, contractimpl, contracttype, panic_with_error, Address, Env};

/// Storage keys (layout private to the Gate; not part of the shared ABI).
#[contracttype]
#[derive(Clone)]
pub enum Key {
    Config,
    Grant(u32),
    State(u32),
    Ctx(Address, Address),
}

/// Margem de TTL além da expiração do mandato (~1 dia a 5 s por ledger).
pub const TTL_MARGIN: u32 = 17_280;

// ------------------------------------------------------------------ lógica
// Funções internas (não exportadas). O contrato `MandateGate` abaixo as compõe.

pub fn config(e: &Env) -> Config {
    e.storage().instance().get(&Key::Config).unwrap()
}

/// Grant ou State ausentes nunca viram estado padrão (G7, T11).
pub fn load(e: &Env, id: u32) -> (Mandate, State) {
    let p = e.storage().persistent();
    let m: Mandate = p
        .get(&Key::Grant(id))
        .unwrap_or_else(|| panic_with_error!(e, GateError::UnknownMandate));
    let st: State = p
        .get(&Key::State(id))
        .unwrap_or_else(|| panic_with_error!(e, GateError::NoState));
    (m, st)
}

/// TTL alvo: até a expiração mais a margem, limitado ao máximo da rede (N-06).
pub fn ttl_target(e: &Env, expires: u32) -> u32 {
    expires
        .saturating_sub(e.ledger().sequence())
        .saturating_add(TTL_MARGIN)
        .min(e.storage().max_ttl())
}

/// Os quatro papéis (emissor, token, Executor, este Gate) são endereços
/// distintos: as seis desigualdades são exigidas (F2-02). O emissor igual ao
/// próprio Gate tornaria `issue` dependente de uma autorização que o Gate só
/// concede como invoker, sem caminho de uso legítimo numa Config imutável.
pub fn construct(e: &Env, cfg: &Config) {
    let me = e.current_contract_address();
    let distinct = cfg.issuer != cfg.token
        && cfg.issuer != cfg.executor
        && cfg.issuer != me
        && cfg.token != cfg.executor
        && cfg.executor != me
        && cfg.token != me;
    if !distinct {
        panic_with_error!(e, GateError::InvalidConfig);
    }
    e.storage().instance().set(&Key::Config, cfg);
}

pub fn issue(e: &Env, id: u32, m: &Mandate) {
    m.principal.require_auth();
    let c = config(e);
    c.issuer.require_auth();
    let now = e.ledger().sequence();
    // O agente não pode ser um endereço que o host autoriza implicitamente
    // como invoker dentro deste fluxo (token, Executor ou o próprio Gate).
    let reserved =
        m.agent == c.token || m.agent == c.executor || m.agent == e.current_contract_address();
    if m.cap <= 0 || m.expires < now || m.principal == m.payee || reserved {
        panic_with_error!(e, GateError::InvalidMandate);
    }
    let p = e.storage().persistent();
    // N-03 / T12: nenhum registro preexistente é sobrescrito.
    if p.has(&Key::Grant(id)) {
        panic_with_error!(e, GateError::AlreadyIssued);
    }
    if p.has(&Key::State(id)) {
        panic_with_error!(e, GateError::StateExists);
    }
    p.set(&Key::Grant(id), m);
    p.set(
        &Key::State(id),
        &State { spent: 0, seq: 0, revoked: false, last_corr: 0 },
    );
    // N-06: Grant e State nascem com o mesmo TTL; a instância não fica aquém.
    let want = ttl_target(e, m.expires);
    p.extend_ttl(&Key::Grant(id), want, want);
    p.extend_ttl(&Key::State(id), want, want);
    e.storage().instance().extend_ttl(want, want);
    // TASK-005: after Grant, State and the extensions.
    MandateIssued { id, v: EVENT_SCHEMA_V, expires: m.expires }.publish(e);
}

/// Revogação terminal: não existe caminho que volte `revoked` para `false`.
pub fn revoke(e: &Env, id: u32) {
    let (m, mut st) = load(e, id);
    m.principal.require_auth();
    if !st.revoked {
        st.revoked = true;
        e.storage().persistent().set(&Key::State(id), &st);
        // TASK-005: only on the false -> true transition.
        MandateRevoked { id, v: EVENT_SCHEMA_V, seq: st.seq }.publish(e);
    }
}

/// Só o Executor configurado (invoker direto). Sempre sobrescreve `Ctx(from, to)`.
pub fn stage(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) {
    config(e).executor.require_auth();
    if amount <= 0 {
        panic_with_error!(e, GateError::InvalidAmount);
    }
    let (m, _) = load(e, id);
    if &m.principal != from || &m.payee != to {
        panic_with_error!(e, GateError::PairMismatch);
    }
    let ledger = e.ledger().sequence();
    e.storage()
        .temporary()
        .set(&Key::Ctx(from.clone(), to.clone()), &Ctx { id, amount, corr, ledger });
}

/// Hook, parte 1: origem da chamada e validade do contexto (dado, não escopo).
pub fn take_context(
    e: &Env,
    from: &AccountSnapshot,
    to: &AccountSnapshot,
    amount: i128,
    kind: &TransferKind,
    token: &Address,
) -> (Config, Ctx, Address) {
    let c = config(e);
    if token != &c.token {
        panic_with_error!(e, GateError::WrongToken);
    }
    token.require_auth();
    let TransferKind::Delegated(spender) = kind else {
        panic_with_error!(e, GateError::UnsupportedKind)
    };
    if spender != &c.executor {
        panic_with_error!(e, GateError::WrongSpender);
    }
    let key = Key::Ctx(from.address.clone(), to.address.clone());
    let t = e.storage().temporary();
    let x: Ctx = t
        .get(&key)
        .unwrap_or_else(|| panic_with_error!(e, GateError::NoContext));
    if x.ledger != e.ledger().sequence() {
        panic_with_error!(e, GateError::StaleContext);
    }
    if amount <= 0 || x.amount != amount {
        panic_with_error!(e, GateError::ContextMismatch);
    }
    t.remove(&key);
    (c, x, spender.clone())
}

/// Hook, parte 2: escopo de invocação. A atestação do Executor só existe dentro
/// do frame do Executor e até a sua próxima sub-chamada.
pub fn require_attestation(e: &Env, c: &Config, x: &Ctx, from: &Address, to: &Address, amount: i128) {
    c.executor
        .require_auth_for_args(attest_args(e, x.id, from, to, amount, x.corr));
}

/// Hook, parte 3: política do mandato e autorização independente do agente.
pub fn settle(
    e: &Env,
    x: &Ctx,
    from: &Address,
    to: &Address,
    amount: i128,
    token: &Address,
    spender: &Address,
) {
    let (m, st) = load(e, x.id);
    if &m.principal != from || &m.payee != to {
        panic_with_error!(e, GateError::PairMismatch);
    }
    if st.revoked {
        panic_with_error!(e, GateError::Revoked);
    }
    if e.ledger().sequence() > m.expires {
        panic_with_error!(e, GateError::Expired);
    }
    let spent = st
        .spent
        .checked_add(amount)
        .unwrap_or_else(|| panic_with_error!(e, GateError::Overflow));
    if spent > m.cap {
        panic_with_error!(e, GateError::CapExceeded);
    }
    let seq = st
        .seq
        .checked_add(1)
        .unwrap_or_else(|| panic_with_error!(e, GateError::Overflow));
    m.agent
        .require_auth_for_args(agent_args(e, token, spender, x.id, st.seq, from, to, amount));
    e.storage().persistent().set(
        &Key::State(x.id),
        &State { spent, seq, last_corr: x.corr, ..st },
    );
    // TASK-005: after State is written (the agent was already authorized).
    MandateExecuted { id: x.id, v: EVENT_SCHEMA_V, seq_after: seq, amount }.publish(e);
}

/// Hook `created` (TASK-004): only the configured token may report a mint, and
/// only of a positive amount. It reads no mandate and writes nothing: contexts,
/// mandates, sequences and allowances are preserved. The mint needs no agent
/// signature.
pub fn on_created(e: &Env, amount: i128, token: &Address) {
    let c = config(e);
    if token != &c.token {
        panic_with_error!(e, GateError::WrongToken);
    }
    token.require_auth();
    if amount <= 0 {
        panic_with_error!(e, GateError::InvalidAmount);
    }
}

// ---------------------------------------------------------------- contrato
#[contract]
pub struct MandateGate;

#[contractimpl]
impl MandateGate {
    pub fn __constructor(e: Env, cfg: Config) {
        construct(&e, &cfg);
    }
}

#[contractimpl]
impl GateInterface for MandateGate {
    fn issue(e: Env, id: u32, m: Mandate) {
        issue(&e, id, &m);
    }

    fn revoke(e: Env, id: u32) {
        revoke(&e, id);
    }

    fn stage(e: Env, id: u32, from: Address, to: Address, amount: i128, corr: u64) {
        stage(&e, id, &from, &to, amount, corr);
    }

    fn transferred(
        e: Env,
        from: AccountSnapshot,
        to: AccountSnapshot,
        amount: i128,
        kind: TransferKind,
        token: Address,
    ) {
        let (c, x, spender) = take_context(&e, &from, &to, amount, &kind, &token);
        require_attestation(&e, &c, &x, &from.address, &to.address, amount);
        settle(&e, &x, &from.address, &to.address, amount, &token, &spender);
    }

    fn created(e: Env, _to: AccountSnapshot, amount: i128, token: Address) {
        on_created(&e, amount, &token);
    }

    fn config(e: Env) -> Config {
        config(&e)
    }

    fn grant(e: Env, id: u32) -> Option<Mandate> {
        e.storage().persistent().get(&Key::Grant(id))
    }

    fn state(e: Env, id: u32) -> Option<State> {
        e.storage().persistent().get(&Key::State(id))
    }

    fn ctx(e: Env, from: Address, to: Address) -> Option<Ctx> {
        e.storage().temporary().get(&Key::Ctx(from, to))
    }
}
