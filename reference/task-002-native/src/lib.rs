//! Mandate — TASK-002 Fase 2 (A9-H).
//!
//! Código definitivo (compila fora de cfg(test), `no_std`):
//! - [`gate`]: política de mandatos instalada como compliance do token RWA;
//! - [`executor`]: spender único com superfície `execute`.
//!
//! Tudo o mais é só de teste: fixtures (token OZ RWA, identidade), os 16
//! cenários da TASK-001 portados (`tests`, `signed`) e a Fase 2 (`phase2`), que
//! contém as baselines A0 e A3+A9 e os Executors adversariais usados como
//! evidência. Sem deploy, sem chaves de produção.
#![cfg_attr(not(test), no_std)]

pub mod executor;
pub mod gate;

pub use executor::{ExecError, Executor, ExecutorClient};
pub use gate::{Config, Ctx, Gate, GateClient, GateError, Mandate, State};

#[cfg(test)]
mod fixtures;
#[cfg(test)]
use {
    fixtures::*,
    soroban_sdk::{contract, contractimpl, symbol_short, Address, Env, IntoVal},
    stellar_tokens::{fungible::Base, rwa::RWA},
};

#[cfg(test)]
mod phase2;
#[cfg(test)]
mod signed;
#[cfg(test)]
mod tests;
