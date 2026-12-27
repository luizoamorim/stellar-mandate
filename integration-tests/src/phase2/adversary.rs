//! SOMENTE TESTE. Executor defeituoso/malicioso (`ExecAdv`) e chamadores externos
//! (`Caller`). Não fazem parte do código definitivo (T18). Todas as variantes
//! compõem as MESMAS funções internas do Executor definitivo
//! (`crate::executor::{stage, attest, pull, require_consumed, run}`), de modo que
//! a única diferença é a ordem/omissão de passos.
use soroban_sdk::{contract, contracterror, contractimpl, panic_with_error, token::TokenClient, Address, Env};

use crate::executor::{self as ex, ExecutorClient};
use crate::gate::GateClient;

#[contract]
pub struct ExecAdv;

#[contractimpl]
impl ExecAdv {
    pub fn __constructor(e: Env, gate: Address) {
        ex::construct(&e, &gate);
    }
    /// Caminho honesto: exatamente `executor::run` (o mesmo do Executor definitivo).
    pub fn execute(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64 {
        ex::run(&e, id, &from, &to, amount)
    }
    /// SP-2: atesta uma tupla alterada.
    #[allow(clippy::too_many_arguments)]
    pub fn x_custom(
        e: Env,
        id: u32,
        from: Address,
        to: Address,
        amount: i128,
        att_id: u32,
        att_to: Address,
        att_amount: i128,
        att_delta: u64,
    ) -> u64 {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, n);
        ex::attest(&e, att_id, &from, &att_to, att_amount, n.wrapping_add(att_delta));
        ex::pull(&e, &from, &to, amount);
        ex::require_consumed(&e, &from, &to);
        n
    }
    /// SP-3a: atestação ANTES do stage (o stage é a "próxima sub-chamada").
    pub fn x_attest_before_stage(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        ex::attest(&e, id, &from, &to, amount, n);
        ex::stage(&e, id, &from, &to, amount, n);
        ex::pull(&e, &from, &to, amount);
        ex::require_consumed(&e, &from, &to);
    }
    /// SP-3b: stage, atestação, sub-chamada intermediária (view), transferência.
    pub fn x_attest_then_view(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, n);
        ex::attest(&e, id, &from, &to, amount, n);
        let _ = GateClient::new(&e, &ex::gate(&e)).ctx(&from, &to);
        ex::pull(&e, &from, &to, amount);
        ex::require_consumed(&e, &from, &to);
    }
    /// SP-7: stage e transferência sem atestação (o agente assinou).
    pub fn x_unattested(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, n);
        ex::pull(&e, &from, &to, amount);
        ex::require_consumed(&e, &from, &to);
    }
    /// Gera resíduo: stage e sai com sucesso (sem pós-condição).
    pub fn x_stage_only(e: Env, id: u32, from: Address, to: Address, amount: i128) -> u64 {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, n);
        n
    }
    /// SP-4a: transfere sem stage e sem atestação.
    pub fn x_move_unstaged(e: Env, from: Address, to: Address, amount: i128) {
        ex::pull(&e, &from, &to, amount);
    }
    /// SP-4b: defeituoso — atesta com nonce novo (não conhece o do resíduo), sem stage.
    pub fn x_move_guess(e: Env, id: u32, from: Address, to: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        ex::attest(&e, id, &from, &to, amount, n);
        ex::pull(&e, &from, &to, amount);
    }
    /// SP-4c / N-01: malicioso — lê o resíduo e emite atestação NOVA para ele.
    pub fn x_move_peek(e: Env, from: Address, to: Address, amount: i128) {
        let c = GateClient::new(&e, &ex::gate(&e)).ctx(&from, &to).unwrap();
        ex::attest(&e, c.id, &from, &to, c.amount, c.corr);
        ex::pull(&e, &from, &to, amount);
    }
    /// SP-5: duas transferências numa invocação; 2x2 {restage} x {reattest}.
    pub fn x_double(e: Env, id: u32, from: Address, to: Address, amount: i128, restage: bool, reattest: bool) {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, n);
        ex::attest(&e, id, &from, &to, amount, n);
        ex::pull(&e, &from, &to, amount);
        let mut n2 = n;
        if restage {
            n2 = e.prng().gen();
            ex::stage(&e, id, &from, &to, amount, n2);
        }
        if reattest {
            ex::attest(&e, id, &from, &to, amount, n2);
        }
        ex::pull(&e, &from, &to, amount);
        ex::require_consumed(&e, &from, &to);
    }
    /// T10: dois stagings consecutivos no mesmo par antes do consumo.
    /// Atesta o primeiro (`attest_first`) ou o segundo; move `moved`.
    #[allow(clippy::too_many_arguments)]
    pub fn x_stage_twice(
        e: Env,
        from: Address,
        to: Address,
        id_a: u32,
        amount_a: i128,
        id_b: u32,
        amount_b: i128,
        attest_first: bool,
        moved: i128,
    ) -> (u64, u64) {
        let na: u64 = e.prng().gen();
        let nb: u64 = e.prng().gen();
        ex::stage(&e, id_a, &from, &to, amount_a, na);
        ex::stage(&e, id_b, &from, &to, amount_b, nb);
        if attest_first {
            ex::attest(&e, id_a, &from, &to, amount_a, na);
        } else {
            ex::attest(&e, id_b, &from, &to, amount_b, nb);
        }
        ex::pull(&e, &from, &to, moved);
        ex::require_consumed(&e, &from, &to);
        (na, nb)
    }
    /// Valor movido diferente do preparado (atesta o valor movido).
    pub fn x_amount_swap(e: Env, id: u32, from: Address, to: Address, staged: i128, moved: i128) {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, staged, n);
        ex::attest(&e, id, &from, &to, moved, n);
        ex::pull(&e, &from, &to, moved);
        ex::require_consumed(&e, &from, &to);
    }
    /// HIGH-01/P2 sob o novo desenho: engole a falha do token e sai com sucesso.
    pub fn x_swallow(e: Env, id: u32, from: Address, to: Address, amount: i128) -> bool {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, n);
        ex::attest(&e, id, &from, &to, amount, n);
        let r = TokenClient::new(&e, &ex::token(&e)).try_transfer_from(
            &e.current_contract_address(),
            &from,
            &to,
            &amount,
        );
        matches!(r, Ok(Ok(())))
    }
    /// Par incompatível: prepara (from,to) e transfere para (from,to2).
    pub fn x_pair_swap(e: Env, id: u32, from: Address, to: Address, to2: Address, amount: i128) {
        let n: u64 = e.prng().gen();
        ex::stage(&e, id, &from, &to, amount, n);
        ex::attest(&e, id, &from, &to2, amount, n);
        ex::pull(&e, &from, &to2, amount);
        ex::require_consumed(&e, &from, &to);
    }
}

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum CallerError {
    AfterExecute = 777,
}

/// Chamador externo arbitrário do Executor definitivo (SP-8, regressão P2).
#[contract]
pub struct Caller;

#[contractimpl]
impl Caller {
    /// `execute` conclui (autorização do agente validada) e só depois falha.
    pub fn run_then_fail(e: Env, exec: Address, id: u32, from: Address, to: Address, amount: i128) {
        ExecutorClient::new(&e, &exec).execute(&id, &from, &to, &amount);
        panic_with_error!(&e, CallerError::AfterExecute);
    }
    /// Sub-chamada recuperável: `inner.run_then_fail` falha e é engolida aqui.
    pub fn nested(e: Env, inner: Address, exec: Address, id: u32, from: Address, to: Address, amount: i128) -> bool {
        CallerClient::new(&e, &inner)
            .try_run_then_fail(&exec, &id, &from, &to, &amount)
            .is_ok()
    }
    /// Engole a falha do Executor definitivo (`try_execute`) e retorna Ok.
    pub fn swallow(e: Env, exec: Address, id: u32, from: Address, to: Address, amount: i128) -> bool {
        matches!(ExecutorClient::new(&e, &exec).try_execute(&id, &from, &to, &amount), Ok(Ok(_)))
    }
}
