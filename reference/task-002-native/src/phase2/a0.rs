//! SOMENTE TESTE. Baseline A0: Gate e Router de `97a9c6a` (src/lib.rs, linhas
//! 12–181), copiados com renomeações apenas (`Gate`→`GateA0`, `Router`→`RouterA0`,
//! `Config`→`ConfigA0`, `Key`→`KeyA0` sem a variante `Eligible`, `Mandate`
//! reutilizado por ter campos idênticos). A comparação textual com o commit
//! fica em evidence/task-002-phase2/a0-vs-97a9c6a.diff.
//!
//! Acréscimos marcados `DEFEITUOSO`: modelam um Router que prepara e sai, ou
//! que engole a falha (HIGH-01). O Router original não os tem.
use soroban_sdk::{contract, contractimpl, contracttype, symbol_short, Address, Env, IntoVal};
use stellar_tokens::rwa::compliance::{AccountSnapshot, TransferKind};

use crate::fixtures::SharesClient;
use crate::gate::Mandate;

#[contracttype]
#[derive(Clone)]
pub struct ConfigA0 {
    pub issuer: Address,
    pub token: Address,
    pub router: Address,
}

#[contracttype]
#[derive(Clone)]
enum KeyA0 {
    Config,
    Grant(u32),
    Spent(u32),
    Seq(u32),
    Revoked(u32),
    Pending,
    Seen(u32),
}

fn config(e: &Env) -> ConfigA0 {
    e.storage().instance().get(&KeyA0::Config).unwrap()
}
fn grant(e: &Env, id: u32) -> Mandate {
    e.storage().instance().get(&KeyA0::Grant(id)).unwrap()
}

#[contract]
pub struct GateA0;
#[contractimpl]
impl GateA0 {
    pub fn __constructor(e: Env, cfg: ConfigA0) {
        e.storage().instance().set(&KeyA0::Config, &cfg);
    }
    pub fn issue(e: Env, id: u32, m: Mandate) {
        m.principal.require_auth();
        config(&e).issuer.require_auth();
        let s = e.storage().instance();
        assert!(!s.has(&KeyA0::Grant(id)) && m.cap > 0 && m.expires >= e.ledger().sequence());
        s.set(&KeyA0::Grant(id), &m);
    }
    pub fn revoke(e: Env, id: u32) {
        grant(&e, id).principal.require_auth();
        e.storage().instance().set(&KeyA0::Revoked(id), &true);
    }
    pub fn stage(e: Env, id: u32) {
        config(&e).router.require_auth();
        let s = e.storage().instance();
        assert!(!s.has(&KeyA0::Pending));
        s.set(&KeyA0::Pending, &id);
    }
    pub fn pending(e: Env) -> bool {
        e.storage().instance().has(&KeyA0::Pending)
    }
    pub fn spent(e: Env, id: u32) -> i128 {
        e.storage().instance().get(&KeyA0::Spent(id)).unwrap_or(0)
    }
    pub fn seq(e: Env, id: u32) -> u32 {
        e.storage().instance().get(&KeyA0::Seq(id)).unwrap_or(0)
    }
    pub fn seen(e: Env, id: u32) -> Option<Address> {
        e.storage().instance().get(&KeyA0::Seen(id))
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
        let id: u32 = s.get(&KeyA0::Pending).unwrap();
        let m = grant(&e, id);
        assert!(!s.has(&KeyA0::Revoked(id)) && e.ledger().sequence() <= m.expires);
        assert!(m.principal == from.address && m.payee == to.address && amount > 0);
        let spent = Self::spent(e.clone(), id).checked_add(amount).unwrap();
        assert!(spent <= m.cap);
        let seq = Self::seq(e.clone(), id);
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
        s.remove(&KeyA0::Pending);
        s.set(&KeyA0::Spent(id), &spent);
        s.set(&KeyA0::Seq(id), &seq.checked_add(1).unwrap());
        s.set(&KeyA0::Seen(id), &spender);
    }
}

#[contract]
pub struct RouterA0;
#[contractimpl]
impl RouterA0 {
    pub fn __constructor(e: Env, token: Address) {
        e.storage().instance().set(&symbol_short!("token"), &token);
    }
    pub fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let token: Address = e.storage().instance().get(&symbol_short!("token")).unwrap();
        let gate: Address = e.storage().instance().get(&symbol_short!("gate")).unwrap();
        let check = GateA0Client::new(&e, &gate);
        check.stage(&id);
        SharesClient::new(&e, &token).transfer_from(&e.current_contract_address(), &from, &to, &amount);
        assert!(!check.pending());
    }

    // ---------------- DEFEITUOSO (só teste; modela HIGH-01) ----------------
    pub fn stage_only(e: Env, id: u32) {
        let gate: Address = e.storage().instance().get(&symbol_short!("gate")).unwrap();
        GateA0Client::new(&e, &gate).stage(&id);
    }
    pub fn execute_swallow(e: Env, id: u32, from: Address, to: Address, amount: i128) -> bool {
        let token: Address = e.storage().instance().get(&symbol_short!("token")).unwrap();
        let gate: Address = e.storage().instance().get(&symbol_short!("gate")).unwrap();
        GateA0Client::new(&e, &gate).stage(&id);
        let r = SharesClient::new(&e, &token).try_transfer_from(&e.current_contract_address(), &from, &to, &amount);
        matches!(r, Ok(Ok(())))
    }
    pub fn move_unstaged(e: Env, from: Address, to: Address, amount: i128) {
        let token: Address = e.storage().instance().get(&symbol_short!("token")).unwrap();
        SharesClient::new(&e, &token).transfer_from(&e.current_contract_address(), &from, &to, &amount);
    }
}
