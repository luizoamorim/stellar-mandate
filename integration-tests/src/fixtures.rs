//! Fixtures de teste compartilhadas (não fazem parte do código definitivo).
use soroban_sdk::{contract, contracterror, contractimpl, contracttype, panic_with_error, Address, BytesN, Env};
use stellar_tokens::{fungible::Base, rwa::RWA};

use crate::{gate::Config, Executor, Gate};

#[contracttype]
#[derive(Clone)]
pub enum IdKey {
    Eligible(Address),
}

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum IdentityError {
    NotEligible = 1,
}

// Separate identity fixture. Positive eligibility has to be seeded in tests.
// Fase 2: erro tipado em vez de assert!, para identificar a causa (T15).
#[contract]
pub struct Identity;
#[contractimpl]
impl Identity {
    pub fn verify_identity(e: Env, account: Address) {
        if !e.storage().instance().has(&IdKey::Eligible(account)) {
            panic_with_error!(&e, IdentityError::NotEligible);
        }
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

/// Endereço determinístico de um contrato criado por `deployer` com `salt`
/// (o mesmo cálculo que o host faz num deploy real via deployer).
pub fn predict(e: &Env, deployer: &Address, salt: u8) -> Address {
    e.deployer()
        .with_address(deployer.clone(), BytesN::from_array(e, &[salt; 32]))
        .deployed_address()
}

/// N-04: inicialização sem janela aberta. O endereço do Executor é calculado
/// antes; o Gate nasce apontando para ele; o Executor nasce nesse endereço e
/// confere a `Config` do Gate no construtor.
pub fn deploy_pair(e: &Env, deployer: &Address, issuer: &Address, token: &Address) -> (Address, Address) {
    let exec = predict(e, deployer, 0x9e);
    let gate = e.register(
        Gate,
        (Config { issuer: issuer.clone(), token: token.clone(), executor: exec.clone() },),
    );
    e.register_at(&exec, Executor, (&gate,));
    (gate, exec)
}
