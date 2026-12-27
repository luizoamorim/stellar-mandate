//! RWA token — TASK-004 (Wasm). Thin contract over the OpenZeppelin
//! stellar-tokens 0.8.0 `RWA` and `Base` implementations.
//!
//! Supported surface (TASK-004-PLAN §5.3): mint by the issuer, approve by the
//! owner, delegated `transfer_from`, and read-only queries. Deliberately absent
//! for the first demonstration: `transfer` (direct), forced transfer,
//! recovery, burn, freeze, pause, compliance or identity change and upgrade.
//! With no direct transfer, every movement goes through `transfer_from` and
//! reaches the Gate as `TransferKind::Delegated`.
//!
//! This contract does not implement the `RWAToken` trait and makes no claim
//! of full SEP-41 / SEP-57 / T-REX conformance.
#![no_std]

use mandate_interfaces::{RwaTokenInterface, TokenError};
use soroban_sdk::{contract, contractimpl, contracttype, panic_with_error, Address, Env, String};
use stellar_tokens::{
    fungible::{total_supply, Base},
    rwa::RWA,
};

#[contracttype]
#[derive(Clone)]
pub enum TokenKey {
    Issuer,
}

#[contract]
pub struct RwaToken;

#[contractimpl]
impl RwaToken {
    /// Metadata, issuer, compliance (the Gate) and identity verifier are fixed
    /// here and have no setter. Only stores: it calls neither the Gate nor the
    /// identity verifier, so it can run last in the deployment order.
    pub fn __constructor(
        e: Env,
        issuer: Address,
        compliance: Address,
        identity: Address,
        decimals: u32,
        name: String,
        symbol: String,
    ) {
        let me = e.current_contract_address();
        let distinct = issuer != compliance
            && issuer != identity
            && compliance != identity
            && issuer != me
            && compliance != me
            && identity != me;
        if !distinct {
            panic_with_error!(&e, TokenError::InvalidConfig);
        }
        Base::set_metadata(&e, decimals, name, symbol);
        RWA::set_compliance(&e, &compliance);
        RWA::set_identity_verifier(&e, &identity);
        e.storage().instance().set(&TokenKey::Issuer, &issuer);
    }
}

#[contractimpl]
impl RwaTokenInterface for RwaToken {
    fn mint(e: Env, to: Address, amount: i128) {
        Self::issuer(e.clone()).require_auth();
        if amount <= 0 {
            panic_with_error!(&e, TokenError::InvalidAmount);
        }
        RWA::mint(&e, &to, amount);
    }

    fn approve(e: Env, owner: Address, spender: Address, amount: i128, live_until_ledger: u32) {
        Base::approve(&e, &owner, &spender, amount, live_until_ledger);
    }

    fn transfer_from(e: Env, spender: Address, from: Address, to: Address, amount: i128) {
        RWA::transfer_from(&e, &spender, &from, &to, amount);
    }

    fn balance(e: Env, owner: Address) -> i128 {
        Base::balance(&e, &owner)
    }

    fn allowance(e: Env, owner: Address, spender: Address) -> i128 {
        Base::allowance(&e, &owner, &spender)
    }

    fn total_supply(e: Env) -> i128 {
        total_supply::total_supply(&e)
    }

    fn decimals(e: Env) -> u32 {
        Base::decimals(&e)
    }

    fn name(e: Env) -> String {
        Base::name(&e)
    }

    fn symbol(e: Env) -> String {
        Base::symbol(&e)
    }

    fn compliance(e: Env) -> Address {
        RWA::compliance(&e)
    }

    fn identity_verifier(e: Env) -> Address {
        RWA::identity_verifier(&e)
    }

    fn issuer(e: Env) -> Address {
        e.storage().instance().get(&TokenKey::Issuer).unwrap()
    }
}
