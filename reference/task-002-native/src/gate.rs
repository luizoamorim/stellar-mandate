//! Gate — TASK-002 Fase 2 (A9-H). Política de mandatos, controlada pelo emissor,
//! instalada como compliance do token RWA (OpenZeppelin stellar-tokens 0.8.0).
//!
//! Garantias (ver docs/TASK-002-PHASE2-REPORT.md §2):
//! - Um contexto preparado só é consumido dentro de um frame em que o Executor
//!   configurado atestou exatamente `(id, from, to, amount, corr)` antes da sua
//!   próxima sub-chamada (a `transfer_from` que dispara este hook).
//! - A atestação NÃO prova que o contexto foi preparado nesse mesmo frame
//!   (N-01). A origem do contexto é uma premissa de confiança sobre o código
//!   do Executor, que é mínimo, sem upgrade e ligado por endereço na `Config`.
//! - A autorização do agente é independente e verificada aqui, com a tupla
//!   da TASK-001: (move, token, spender, id, seq, from, to, amount).
use soroban_sdk::{
    contract, contracterror, contractimpl, contracttype, panic_with_error, symbol_short, Address,
    Env, IntoVal, Val, Vec,
};
use stellar_tokens::rwa::compliance::{AccountSnapshot, TransferKind};

/// Termos imutáveis do mandato (persistent, chave `Grant(id)`).
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Mandate {
    pub principal: Address,
    pub agent: Address,
    pub payee: Address,
    pub cap: i128,
    pub expires: u32,
}

/// Estado mutável por mandato (persistent, chave `State(id)`, criado só no `issue`).
///
/// Três identificadores separados (G6):
/// - `seq`: sequência do mandato, parte da tupla assinada pelo agente;
/// - o nonce de credencial do agente vive no host (AddressV2), nunca aqui;
/// - `last_corr`: nonce de correlação do último contexto consumido (gerado pelo
///   Executor, atestado por ele, não assinado pelo agente).
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct State {
    pub spent: i128,
    pub seq: u32,
    pub revoked: bool,
    pub last_corr: u64,
}

/// Contexto preparado (temporary, chave `Ctx(from, to)`, derivável dos argumentos do hook).
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Ctx {
    pub id: u32,
    pub amount: i128,
    pub corr: u64,
    pub ledger: u32,
}

/// Configuração imutável: gravada só no construtor, sem setter (G7).
#[contracttype]
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Config {
    pub issuer: Address,
    pub token: Address,
    pub executor: Address,
}

#[contracttype]
#[derive(Clone)]
pub enum Key {
    Config,
    Grant(u32),
    State(u32),
    Ctx(Address, Address),
}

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

/// Margem de TTL além da expiração do mandato (~1 dia a 5 s por ledger).
pub const TTL_MARGIN: u32 = 17_280;

/// Argumentos da atestação do Executor (escopo de invocação).
pub fn attest_args(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) -> Vec<Val> {
    (symbol_short!("exec"), id, from.clone(), to.clone(), amount, corr).into_val(e)
}

/// Argumentos assinados pelo agente: estrutura idêntica à da TASK-001 (G5).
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

// ------------------------------------------------------------------ lógica
// Funções internas (não exportadas). O contrato `Gate` abaixo as compõe.

pub(crate) fn config(e: &Env) -> Config {
    e.storage().instance().get(&Key::Config).unwrap()
}

/// Grant ou State ausentes nunca viram estado padrão (G7, T11).
pub(crate) fn load(e: &Env, id: u32) -> (Mandate, State) {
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
pub(crate) fn ttl_target(e: &Env, expires: u32) -> u32 {
    expires
        .saturating_sub(e.ledger().sequence())
        .saturating_add(TTL_MARGIN)
        .min(e.storage().max_ttl())
}

/// Os quatro papéis (emissor, token, Executor, este Gate) são endereços
/// distintos: as seis desigualdades são exigidas (F2-02). O emissor igual ao
/// próprio Gate tornaria `issue` dependente de uma autorização que o Gate só
/// concede como invoker, sem caminho de uso legítimo numa Config imutável.
pub(crate) fn construct(e: &Env, cfg: &Config) {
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

pub(crate) fn issue(e: &Env, id: u32, m: &Mandate) {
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
}

/// Revogação terminal: não existe caminho que volte `revoked` para `false`.
pub(crate) fn revoke(e: &Env, id: u32) {
    let (m, mut st) = load(e, id);
    m.principal.require_auth();
    if !st.revoked {
        st.revoked = true;
        e.storage().persistent().set(&Key::State(id), &st);
    }
}

/// Só o Executor configurado (invoker direto). Sempre sobrescreve `Ctx(from, to)`.
pub(crate) fn stage(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, corr: u64) {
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
pub(crate) fn take_context(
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
pub(crate) fn require_attestation(e: &Env, c: &Config, x: &Ctx, from: &Address, to: &Address, amount: i128) {
    c.executor
        .require_auth_for_args(attest_args(e, x.id, from, to, amount, x.corr));
}

/// Hook, parte 3: política do mandato e autorização independente do agente.
pub(crate) fn settle(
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
}

// ---------------------------------------------------------------- contrato
#[contract]
pub struct Gate;

#[contractimpl]
impl Gate {
    pub fn __constructor(e: Env, cfg: Config) {
        construct(&e, &cfg);
    }

    pub fn issue(e: Env, id: u32, m: Mandate) {
        issue(&e, id, &m);
    }

    pub fn revoke(e: Env, id: u32) {
        revoke(&e, id);
    }

    pub fn stage(e: Env, id: u32, from: Address, to: Address, amount: i128, corr: u64) {
        stage(&e, id, &from, &to, amount, corr);
    }

    pub fn transferred(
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

    pub fn config(e: Env) -> Config {
        config(&e)
    }

    pub fn grant(e: Env, id: u32) -> Option<Mandate> {
        e.storage().persistent().get(&Key::Grant(id))
    }

    pub fn state(e: Env, id: u32) -> Option<State> {
        e.storage().persistent().get(&Key::State(id))
    }

    pub fn ctx(e: Env, from: Address, to: Address) -> Option<Ctx> {
        e.storage().temporary().get(&Key::Ctx(from, to))
    }
}
