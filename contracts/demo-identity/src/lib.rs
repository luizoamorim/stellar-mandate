//! Demo identity verifier — TASK-004 (Wasm). DEMONSTRATION ONLY: eligibility
//! set by an administrator. It performs no KYC and checks no claims or
//! documents, and it does not implement the full OpenZeppelin
//! `IdentityVerifier` trait (`recovery_target` and the claim registry are
//! absent, because the token has no recovery path).
//!
//! The RWA token calls `verify_identity` for the receiver on mint and for both
//! parties on `transfer_from`. A missing record means ineligible.
#![no_std]

use mandate_interfaces::{IdentityError, IdentityInterface};
use soroban_sdk::{contract, contractevent, contractimpl, contracttype, panic_with_error, Address, Env};

/// TTL of an eligibility record: about 31 days at 5 s per ledger, capped by the
/// network maximum. Longer use needs external TTL maintenance
/// (ExtendFootprintTTLOp). An archived record must be restored before use: it
/// is not "absent".
pub const ELIGIBILITY_TTL: u32 = 535_680;

#[contracttype]
#[derive(Clone)]
pub enum IdKey {
    Admin,
    Eligible(Address),
}

/// Emitted on every eligibility change.
#[contractevent(topics = ["eligibility_changed"])]
pub struct EligibilityChanged {
    #[topic]
    pub account: Address,
    pub eligible: bool,
}

#[contract]
pub struct DemoIdentity;

#[contractimpl]
impl DemoIdentity {
    /// The administrator is fixed here and has no setter.
    pub fn __constructor(e: Env, admin: Address) {
        e.storage().instance().set(&IdKey::Admin, &admin);
    }
}

#[contractimpl]
impl IdentityInterface for DemoIdentity {
    fn set_eligible(e: Env, account: Address, eligible: bool) {
        Self::admin(e.clone()).require_auth();
        let p = e.storage().persistent();
        let key = IdKey::Eligible(account.clone());
        if eligible {
            p.set(&key, &true);
            let t = ELIGIBILITY_TTL.min(e.storage().max_ttl());
            p.extend_ttl(&key, t, t);
        } else {
            p.remove(&key);
        }
        EligibilityChanged { account, eligible }.publish(&e);
    }

    fn verify_identity(e: Env, account: Address) {
        if !e.storage().persistent().has(&IdKey::Eligible(account)) {
            panic_with_error!(&e, IdentityError::NotEligible);
        }
    }

    fn is_eligible(e: Env, account: Address) -> bool {
        e.storage().persistent().has(&IdKey::Eligible(account))
    }

    fn admin(e: Env) -> Address {
        e.storage().instance().get(&IdKey::Admin).unwrap()
    }
}
