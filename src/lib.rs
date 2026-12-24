//! Test-only host experiment. No deployable token or production keys.
#![cfg(test)]
use soroban_sdk::{contract, contractimpl, contracttype, symbol_short, Address, Env, IntoVal};
use stellar_tokens::{
    fungible::Base,
    rwa::{
        compliance::{AccountSnapshot, TransferKind},
        RWA,
    },
};

#[contracttype]
#[derive(Clone)]
pub struct Mandate {
    pub principal: Address,
    pub agent: Address,
    pub payee: Address,
    pub cap: i128,
    pub expires: u32,
}

#[contracttype]
#[derive(Clone)]
pub struct Config {
    pub issuer: Address,
    pub token: Address,
    pub router: Address,
}

#[contracttype]
#[derive(Clone)]
enum Key {
    Config,
    Grant(u32),
    Spent(u32),
    Seq(u32),
    Revoked(u32),
    Pending,
    Seen(u32),
    Eligible(Address),
}

fn config(e: &Env) -> Config {
    e.storage().instance().get(&Key::Config).unwrap()
}
fn grant(e: &Env, id: u32) -> Mandate {
    e.storage().instance().get(&Key::Grant(id)).unwrap()
}

// A separate issuer-controlled component. The router only indicates which
// mandate to try. Its assertion alone cannot satisfy agent authorization.
#[contract]
pub struct Gate;
#[contractimpl]
impl Gate {
    pub fn __constructor(e: Env, cfg: Config) {
        e.storage().instance().set(&Key::Config, &cfg);
    }
    pub fn issue(e: Env, id: u32, m: Mandate) {
        m.principal.require_auth();
        config(&e).issuer.require_auth();
        let s = e.storage().instance();
        assert!(!s.has(&Key::Grant(id)) && m.cap > 0 && m.expires >= e.ledger().sequence());
        s.set(&Key::Grant(id), &m);
    }
    pub fn revoke(e: Env, id: u32) {
        grant(&e, id).principal.require_auth();
        e.storage().instance().set(&Key::Revoked(id), &true);
    }
    pub fn stage(e: Env, id: u32) {
        config(&e).router.require_auth();
        let s = e.storage().instance();
        assert!(!s.has(&Key::Pending));
        s.set(&Key::Pending, &id);
    }
    pub fn pending(e: Env) -> bool {
        e.storage().instance().has(&Key::Pending)
    }
    pub fn spent(e: Env, id: u32) -> i128 {
        e.storage().instance().get(&Key::Spent(id)).unwrap_or(0)
    }
    pub fn seq(e: Env, id: u32) -> u32 {
        e.storage().instance().get(&Key::Seq(id)).unwrap_or(0)
    }
    pub fn seen(e: Env, id: u32) -> Option<Address> {
        e.storage().instance().get(&Key::Seen(id))
    }
    pub fn transferred(
        e: Env,
        from: AccountSnapshot,
        to: AccountSnapshot,
        amount: i128,
        kind: TransferKind,
        token: Address,
    ) {
        let cfg = config(&e);
        assert!(token == cfg.token);
        token.require_auth();
        let TransferKind::Delegated(spender) = kind else {
            panic!("delegation-only fixture")
        };
        assert!(spender == cfg.router);
        let s = e.storage().instance();
        let id: u32 = s.get(&Key::Pending).unwrap();
        let m = grant(&e, id);
        assert!(!s.has(&Key::Revoked(id)) && e.ledger().sequence() <= m.expires);
        assert!(m.principal == from.address && m.payee == to.address && amount > 0);
        let spent = Self::spent(e.clone(), id).checked_add(amount).unwrap();
        assert!(spent <= m.cap);
        let seq = Self::seq(e.clone(), id);
        // Bind approval to the actual token hook, rather than a declaration
        // from the router. The host also scopes this to this contract/function.
        m.agent.require_auth_for_args(
            (
                symbol_short!("move"),
                token,
                spender.clone(),
                id,
                seq,
                from.address,
                to.address,
                amount,
            )
                .into_val(&e),
        );
        s.remove(&Key::Pending);
        s.set(&Key::Spent(id), &spent);
        s.set(&Key::Seq(id), &seq.checked_add(1).unwrap());
        s.set(&Key::Seen(id), &spender);
    }
}

// Separate identity fixture. Positive eligibility has to be seeded in tests.
#[contract]
pub struct Identity;
#[contractimpl]
impl Identity {
    pub fn verify_identity(e: Env, account: Address) {
        assert!(e.storage().instance().has(&Key::Eligible(account)));
    }
}

// Thin test facade over the actual OpenZeppelin RWA implementation.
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

// Fixed single route. No exposed staging-only method, upgrade path, or
// exception handler. Failure must propagate to roll back the whole invocation.
#[contract]
pub struct Router;
#[contractimpl]
impl Router {
    pub fn __constructor(e: Env, token: Address) {
        e.storage().instance().set(&symbol_short!("token"), &token);
    }
    pub fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let token: Address = e.storage().instance().get(&symbol_short!("token")).unwrap();
        let gate: Address = e.storage().instance().get(&symbol_short!("gate")).unwrap();
        let check = GateClient::new(&e, &gate);
        check.stage(&id);
        SharesClient::new(&e, &token).transfer_from(
            &e.current_contract_address(),
            &from,
            &to,
            &amount,
        );
        assert!(!check.pending());
    }
}
mod signed;
mod tests;
