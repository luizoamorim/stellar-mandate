//! TASK-002 Fase 1C — spike experimental A9-H vs A3+A9.
//! Test-only. NÃO é a implementação da Fase 2. Os contratos e testes originais
//! em `../../src` não são usados nem alterados.
//!
//! Um único Gate com `Config.attest`:
//!   attest = true  -> A9-H  (A3 + A9 + atestação do Executor com escopo de frame)
//!   attest = false -> A3+A9 (mesmo código, sem a verificação de atestação)
#![cfg(test)]
use soroban_sdk::{
    auth::{ContractContext, InvokerContractAuthEntry, SubContractInvocation},
    contract, contracterror, contractimpl, contracttype, panic_with_error, symbol_short, vec,
    Address, Env, IntoVal, Symbol, Val, Vec,
};
use stellar_tokens::{
    fungible::Base,
    rwa::{
        compliance::{AccountSnapshot, TransferKind},
        RWA,
    },
};

#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Mandate {
    pub principal: Address,
    pub agent: Address,
    pub payee: Address,
    pub cap: i128,
    pub expires: u32,
}

/// Estado mutável por mandato (persistent, criado no `issue`).
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct State {
    pub spent: i128,
    pub seq: u32,
    pub revoked: bool,
    /// Nonce do último contexto consumido (trilha de associação contexto↔operação).
    pub last_nonce: u64,
}

/// Contexto preparado (temporary, chave derivável dos argumentos do hook).
#[contracttype]
#[derive(Clone, Debug, PartialEq)]
pub struct Ctx {
    pub id: u32,
    pub amount: i128,
    pub nonce: u64,
    pub ledger: u32,
}

#[contracttype]
#[derive(Clone)]
pub struct Config {
    pub issuer: Address,
    pub token: Address,
    pub executor: Address,
    pub attest: bool,
}

#[contracttype]
#[derive(Clone)]
pub enum Key {
    Config,
    Grant(u32),
    State(u32),
    Ctx(Address, Address),
    Eligible(Address),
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
}

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum ExecError {
    NotConsumed = 901,
}

/// Margem de TTL além da expiração do mandato (política do spike).
pub const TTL_MARGIN: u32 = 100;

fn cfg(e: &Env) -> Config {
    e.storage().instance().get(&Key::Config).unwrap()
}

/// Comportamento seguro: Grant ou State ausentes nunca viram estado padrão.
fn load(e: &Env, id: u32) -> (Mandate, State) {
    let p = e.storage().persistent();
    let m: Mandate = p
        .get(&Key::Grant(id))
        .unwrap_or_else(|| panic_with_error!(e, GateError::UnknownMandate));
    let st: State = p
        .get(&Key::State(id))
        .unwrap_or_else(|| panic_with_error!(e, GateError::NoState));
    (m, st)
}

pub fn attest_args(
    e: &Env,
    id: u32,
    from: &Address,
    to: &Address,
    amount: i128,
    nonce: u64,
) -> Vec<Val> {
    (symbol_short!("exec"), id, from.clone(), to.clone(), amount, nonce).into_val(e)
}

#[contract]
pub struct Gate;
#[contractimpl]
impl Gate {
    pub fn __constructor(e: Env, cfg: Config) {
        e.storage().instance().set(&Key::Config, &cfg);
    }

    pub fn issue(e: Env, id: u32, m: Mandate) {
        m.principal.require_auth();
        cfg(&e).issuer.require_auth();
        let now = e.ledger().sequence();
        if m.cap <= 0 || m.expires < now {
            panic_with_error!(&e, GateError::InvalidMandate);
        }
        let p = e.storage().persistent();
        if p.has(&Key::Grant(id)) {
            panic_with_error!(&e, GateError::AlreadyIssued);
        }
        p.set(&Key::Grant(id), &m);
        p.set(
            &Key::State(id),
            &State { spent: 0, seq: 0, revoked: false, last_nonce: 0 },
        );
        // Política: Grant e State vivem pelo menos até a expiração + margem.
        let want = (m.expires - now)
            .saturating_add(TTL_MARGIN)
            .min(e.storage().max_ttl());
        p.extend_ttl(&Key::Grant(id), want, want);
        p.extend_ttl(&Key::State(id), want, want);
    }

    pub fn revoke(e: Env, id: u32) {
        let (m, mut st) = load(&e, id);
        m.principal.require_auth();
        st.revoked = true;
        e.storage().persistent().set(&Key::State(id), &st);
    }

    /// Só o Executor (invoker direto). Sempre sobrescreve o escopo (from, to).
    pub fn stage(e: Env, id: u32, from: Address, to: Address, amount: i128, nonce: u64) {
        cfg(&e).executor.require_auth();
        if amount <= 0 {
            panic_with_error!(&e, GateError::InvalidAmount);
        }
        let (m, _) = load(&e, id);
        if m.principal != from || m.payee != to {
            panic_with_error!(&e, GateError::PairMismatch);
        }
        let ledger = e.ledger().sequence();
        e.storage()
            .temporary()
            .set(&Key::Ctx(from, to), &Ctx { id, amount, nonce, ledger });
    }

    pub fn ctx(e: Env, from: Address, to: Address) -> Option<Ctx> {
        e.storage().temporary().get(&Key::Ctx(from, to))
    }

    pub fn state(e: Env, id: u32) -> Option<State> {
        e.storage().persistent().get(&Key::State(id))
    }

    pub fn transferred(
        e: Env,
        from: AccountSnapshot,
        to: AccountSnapshot,
        amount: i128,
        kind: TransferKind,
        token: Address,
    ) {
        let c = cfg(&e);
        if token != c.token {
            panic_with_error!(&e, GateError::WrongToken);
        }
        token.require_auth();
        let TransferKind::Delegated(spender) = kind else {
            panic_with_error!(&e, GateError::UnsupportedKind)
        };
        if spender != c.executor {
            panic_with_error!(&e, GateError::WrongSpender);
        }
        // (1) Validade do contexto preparado: existência, ledger, operação.
        let key = Key::Ctx(from.address.clone(), to.address.clone());
        let t = e.storage().temporary();
        let x: Ctx = t
            .get(&key)
            .unwrap_or_else(|| panic_with_error!(&e, GateError::NoContext));
        if x.ledger != e.ledger().sequence() {
            panic_with_error!(&e, GateError::StaleContext);
        }
        if amount <= 0 || x.amount != amount {
            panic_with_error!(&e, GateError::ContextMismatch);
        }
        t.remove(&key);
        // (2) Escopo de invocação: atestação do Executor válida só neste frame.
        if c.attest {
            c.executor
                .require_auth_for_args(attest_args(&e, x.id, &from.address, &to.address, amount, x.nonce));
        }
        // (3) Política do mandato.
        let (m, st) = load(&e, x.id);
        if m.principal != from.address || m.payee != to.address {
            panic_with_error!(&e, GateError::PairMismatch);
        }
        if st.revoked {
            panic_with_error!(&e, GateError::Revoked);
        }
        if e.ledger().sequence() > m.expires {
            panic_with_error!(&e, GateError::Expired);
        }
        let spent = st
            .spent
            .checked_add(amount)
            .unwrap_or_else(|| panic_with_error!(&e, GateError::Overflow));
        if spent > m.cap {
            panic_with_error!(&e, GateError::CapExceeded);
        }
        let next = st
            .seq
            .checked_add(1)
            .unwrap_or_else(|| panic_with_error!(&e, GateError::Overflow));
        // (4) Autorização independente do agente — tupla idêntica à TASK-001.
        m.agent.require_auth_for_args(
            (
                symbol_short!("move"),
                token,
                spender,
                x.id,
                st.seq,
                from.address,
                to.address,
                amount,
            )
                .into_val(&e),
        );
        e.storage().persistent().set(
            &Key::State(x.id),
            &State { spent, seq: next, revoked: false, last_nonce: x.nonce },
        );
    }
}

#[contract]
pub struct Identity;
#[contractimpl]
impl Identity {
    pub fn verify_identity(e: Env, account: Address) {
        assert!(e.storage().instance().has(&Key::Eligible(account)));
    }
}

#[contract]
pub struct Shares;
#[contractimpl]
impl Shares {
    pub fn transfer_from(e: Env, spender: Address, from: Address, to: Address, amount: i128) {
        RWA::transfer_from(&e, &spender, &from, &to, amount);
    }
    pub fn balance(e: Env, owner: Address) -> i128 {
        Base::balance(&e, &owner)
    }
    pub fn allowance(e: Env, owner: Address, spender: Address) -> i128 {
        Base::allowance(&e, &owner, &spender)
    }
}

// ---------------------------------------------------------------- Executor
#[contract]
pub struct Executor;

fn ex_token(e: &Env) -> Address {
    e.storage().instance().get(&symbol_short!("token")).unwrap()
}
fn ex_gate(e: &Env) -> GateClient<'_> {
    let g: Address = e.storage().instance().get(&symbol_short!("gate")).unwrap();
    GateClient::new(e, &g)
}
fn attest(e: &Env, id: u32, from: &Address, to: &Address, amount: i128, nonce: u64) {
    let g: Address = e.storage().instance().get(&symbol_short!("gate")).unwrap();
    e.authorize_as_current_contract(vec![
        e,
        InvokerContractAuthEntry::Contract(SubContractInvocation {
            context: ContractContext {
                contract: g,
                fn_name: Symbol::new(e, "transferred"),
                args: attest_args(e, id, from, to, amount, nonce),
            },
            sub_invocations: vec![e],
        }),
    ]);
}
fn pull(e: &Env, from: &Address, to: &Address, amount: i128) {
    SharesClient::new(e, &ex_token(e)).transfer_from(&e.current_contract_address(), from, to, &amount);
}
fn require_consumed(e: &Env, from: &Address, to: &Address) {
    if ex_gate(e).ctx(from, to).is_some() {
        panic_with_error!(e, ExecError::NotConsumed);
    }
}

#[contractimpl]
impl Executor {
    pub fn __constructor(e: Env, token: Address) {
        e.storage().instance().set(&symbol_short!("token"), &token);
    }
    pub fn set_gate(e: Env, gate: Address) {
        // Ligação única feita no setup do teste (sem upgrade).
        assert!(!e.storage().instance().has(&symbol_short!("gate")));
        e.storage().instance().set(&symbol_short!("gate"), &gate);
    }

    /// Caminho honesto (único que existiria na Fase 2).
    /// Ordem obrigatória: stage -> attest -> transfer_from -> pós-condição.
    pub fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64 {
        let n: u64 = e.prng().gen();
        ex_gate(&e).stage(&id, &from, &to, &amount, &n);
        attest(&e, id, &from, &to, amount, n);
        pull(&e, &from, &to, amount);
        require_consumed(&e, &from, &to);
        n
    }

    // ======== Caminhos SOMENTE do spike: modelam Executor defeituoso/malicioso ========

    /// SP-2: atesta uma tupla alterada.
    pub fn x_custom(
        e: Env,
        id: u32,
        from: Address,
        to: Address,
        amount: i128,
        att_id: u32,
        att_to: Address,
        att_amount: i128,
        att_nonce_delta: u64,
    ) -> u64 {
        let n: u64 = e.prng().gen();
        ex_gate(&e).stage(&id, &from, &to, &amount, &n);
        attest(&e, att_id, &from, &att_to, att_amount, n.wrapping_add(att_nonce_delta));
        pull(&e, &from, &to, amount);
        require_consumed(&e, &from, &to);
        n
    }
    /// SP-3a: atestação ANTES do stage (o stage é a "próxima sub-chamada").
    pub fn x_attest_before_stage(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        attest(&e, id, &from, &to, amount, n);
        ex_gate(&e).stage(&id, &from, &to, &amount, &n);
        pull(&e, &from, &to, amount);
        require_consumed(&e, &from, &to);
    }
    /// SP-3b: stage, atestação, sub-chamada intermediária (view), transferência.
    pub fn x_attest_then_view(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        ex_gate(&e).stage(&id, &from, &to, &amount, &n);
        attest(&e, id, &from, &to, amount, n);
        let _ = ex_gate(&e).ctx(&from, &to);
        pull(&e, &from, &to, amount);
        require_consumed(&e, &from, &to);
    }
    /// Gera resíduo: stage e sai com sucesso (sem pós-condição).
    pub fn x_stage_only(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64 {
        let n: u64 = e.prng().gen();
        ex_gate(&e).stage(&id, &from, &to, &amount, &n);
        n
    }
    /// SP-4a: transfere sem stage e sem atestação.
    pub fn x_move_unstaged(e: Env, from: Address, to: Address, amount: i128) {
        pull(&e, &from, &to, amount);
    }
    /// SP-4b: defeituoso — atesta com nonce novo (não conhece o do resíduo), sem stage.
    pub fn x_move_guess(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        attest(&e, id, &from, &to, amount, n);
        pull(&e, &from, &to, amount);
    }
    /// SP-4c: malicioso — lê o resíduo e atesta exatamente ele.
    pub fn x_move_peek(e: Env, from: Address, to: Address, amount: i128) {
        let c = ex_gate(&e).ctx(&from, &to).unwrap();
        attest(&e, c.id, &from, &to, c.amount, c.nonce);
        pull(&e, &from, &to, amount);
    }
    /// SP-5: duas transferências numa invocação; 2x2 {restage} x {reattest}.
    pub fn x_double(
        e: Env,
        id: u32,
        from: Address,
        to: Address,
        amount: i128,
        restage: bool,
        reattest: bool,
    ) {
        let g = ex_gate(&e);
        let n: u64 = e.prng().gen();
        g.stage(&id, &from, &to, &amount, &n);
        attest(&e, id, &from, &to, amount, n);
        pull(&e, &from, &to, amount);
        let mut n2 = n;
        if restage {
            n2 = e.prng().gen();
            g.stage(&id, &from, &to, &amount, &n2);
        }
        if reattest {
            attest(&e, id, &from, &to, amount, n2);
        }
        pull(&e, &from, &to, amount);
        require_consumed(&e, &from, &to);
    }
    /// Valor movido diferente do preparado (atesta o valor movido).
    pub fn x_amount_swap(e: Env, id: u32, from: Address, to: Address, staged: i128, moved: i128) {
        let n: u64 = e.prng().gen();
        ex_gate(&e).stage(&id, &from, &to, &staged, &n);
        attest(&e, id, &from, &to, moved, n);
        pull(&e, &from, &to, moved);
        require_consumed(&e, &from, &to);
    }
    /// HIGH-01/P2 sob o novo desenho: engole a falha do token e sai com sucesso.
    pub fn x_swallow(e: Env, id: u32, from: Address, to: Address, amount: i128) -> bool {
        let n: u64 = e.prng().gen();
        ex_gate(&e).stage(&id, &from, &to, &amount, &n);
        attest(&e, id, &from, &to, amount, n);
        let r = SharesClient::new(&e, &ex_token(&e))
            .try_transfer_from(&e.current_contract_address(), &from, &to, &amount);
        matches!(r, Ok(Ok(())))
    }
    /// Par incompatível: prepara (from,to) e transfere para (from,to2).
    pub fn x_pair_swap(e: Env, id: u32, from: Address, to: Address, to2: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        ex_gate(&e).stage(&id, &from, &to, &amount, &n);
        attest(&e, id, &from, &to2, amount, n);
        pull(&e, &from, &to2, amount);
        require_consumed(&e, &from, &to);
    }
}

mod spike;
