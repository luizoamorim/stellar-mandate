//! T03 (SP-1..SP-5), T05 (SP-7), T06 (SP-8), T07 (SP-9).
use super::*;
use crate::phase2::adversary::{Caller, CallerClient};
use soroban_sdk::testutils::AuthorizedFunction;

// =========================================================== SP-1 (T03)
#[test]
fn sp1_positive_flow_and_auth_tree() {
    let f = Lab::new(A9H);
    let before = f.snap();
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    f.e.set_auths(&[a]);
    let corr = f.x().execute(&1, &f.holder.id, &f.payee, &50);
    let calls = f.calls(false);
    let auths = f.e.auths();
    f.e.set_auths(&[]);
    let s = f.snap();
    row("SP-1", &f, "execute definitivo (Nova, id 1, 50)", &Out::Ok, Out::Ok);
    assert_eq!((s.bal[0], s.bal[2], s.allow[0]), (before.bal[0] - 50, 50, 350));
    assert_eq!(s.st(1), State { spent: 50, seq: 1, revoked: false, last_corr: corr });
    assert_eq!(s.ctx[0], None);
    assert_eq!(s.states[1], before.states[1], "mandato 2 intocado");
    println!("EVID | SP-1 | A9-H | corr retornado por execute = State(1).last_corr = {corr}");
    // (a) Evento de host OBSERVADO: sequência de chamadas efetivamente executada.
    for c in &calls {
        println!("CALL | SP-1 | {c}");
    }
    assert!(calls.iter().any(|c| c.contains("nova, __check_auth")));
    assert!(!calls.iter().any(|c| c.contains("executor, __check_auth")), "Executor não é conta");
    // (b) Autorização de CONTA OBSERVADA pelo host.
    for (addr, inv) in auths.iter() {
        if let AuthorizedFunction::Contract((c, func, args)) = &inv.function {
            println!(
                "AUTH | SP-1 | {} autorizou {}.{}({}) sub_invocations={}",
                f.name_of(addr),
                f.name_of(c),
                format!("{func:?}").trim_start_matches("Symbol(").trim_end_matches(')'),
                f.render_args(args),
                inv.sub_invocations.len()
            );
        }
    }
    assert_eq!(auths.len(), 1, "só o agente aparece como auth de conta");
    assert_eq!(auths[0].0, f.nova.id);
    // (c) Atestação ESPERADA por construção: o host não expõe trackers de invoker.
    println!(
        "EXPECT | SP-1 | executor (invoker, authorize_as_current_contract) -> gate.transferred({}) [não observável em Env::auths; ver DIFF]",
        f.render_args(&crate::gate::attest_args(&f.e, 1, &f.holder.id, &f.payee, 50, corr))
    );
    let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
    row("SP-1", &f, "controle: Ember, id 2, 50", &f.exec(&[b], 2, &f.payee, 50), Out::Ok);
}

// =========================================================== SP-2 (T03)
#[test]
fn sp2_attested_tuple_mismatch() {
    let cases: [(&str, u32, bool, i128, u64); 5] = [
        ("controle: atestação idêntica", 1, false, 50, 0),
        ("atestação com id=2 (outro mandato)", 2, false, 50, 0),
        ("atestação com amount=49", 1, false, 49, 0),
        ("atestação com corr+1", 1, false, 50, 1),
        ("atestação com to=other", 1, true, 50, 0),
    ];
    for (i, (label, att_id, other, att_amount, delta)) in cases.iter().enumerate() {
        let f = Lab::new(A9H_ADV);
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        let att_to = if *other { f.other.clone() } else { f.payee.clone() };
        let out = f.with(&[a], || {
            f.adv().try_x_custom(&1, &f.holder.id, &f.payee, &50, att_id, &att_to, att_amount, delta)
        });
        let expect = if i == 0 { Out::Ok } else { auth("executor") };
        row("SP-2", &f, label, &out, expect);
    }
    println!("DIFF | SP-2 | fixture equivalente por caso (novo Lab e novas chaves Ed25519 a cada cenário) e assinatura do agente sobre a mesma tupla: só a tupla atestada muda; controle Ok, variantes Auth(executor)");
}

// =========================================================== SP-3 (T03)
#[test]
fn sp3_attestation_scope_is_next_subcall() {
    let f = Lab::new(A9H_ADV);
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    let out = f.with(&[a], || f.adv().try_x_attest_before_stage(&1, &f.holder.id, &f.payee, &50));
    row("SP-3a", &f, "atestação ANTES do stage", &out, auth("executor"));
    let f = Lab::new(A9H_ADV);
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    let out = f.with(&[a], || f.adv().try_x_attest_then_view(&1, &f.holder.id, &f.payee, &50));
    row("SP-3b", &f, "stage, atestação, view intermediária, transfer", &out, auth("executor"));
    let f = Lab::new(A9H_ADV);
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("SP-3c", &f, "controle: ordem correta (executor::run)", &f.exec(&[a], 1, &f.payee, 50), Out::Ok);
    println!("DIFF | SP-3 | mesma tupla atestada; só a posição muda; a atestação vale apenas para a próxima sub-chamada");
}

// =========================================================== SP-4 (T03)
#[test]
fn sp4_residual_context_same_ledger() {
    let f = Lab::new(A9H_ADV);
    let (p, _) = f.residual();
    let out = f.with(&[p], || f.adv().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
    row("SP-4a", &f, "T2 mesmo ledger: transfer sem stage e sem atestar", &out, auth("executor"));

    let f = Lab::new(A9H_ADV);
    let (p, n1) = f.residual();
    let out = f.with(&[p], || f.adv().try_x_move_guess(&2, &f.holder.id, &f.payee, &50));
    row("SP-4b", &f, "T2: atesta (id 2, 50) com corr novo, sem stage", &out, auth("executor"));
    println!("EVID | SP-4b | A9-H/adv | corr residual={n1}; o Executor defeituoso atestou outro");

    let f = Lab::new(A9H_ADV);
    let (p, _) = f.residual();
    let out = f.with(&[p], || f.adv().try_x_move_peek(&f.holder.id, &f.payee, &50));
    row("SP-4c", &f, "T2: MALICIOSO lê o resíduo e emite atestação nova (N-01)", &out, Out::Ok);

    let f = Lab::new(A9H_ADV);
    let (p, n1) = f.residual();
    row("SP-4d", &f, "controle: execute honesto c/ assinatura anterior", &f.exec(&[p], 2, &f.payee, 50), Out::Ok);
    assert_ne!(f.snap().st(2).last_corr, n1, "consumiu o contexto novo, não o residual");
    assert_eq!(f.snap().ctx[0], None);

    let f = Lab::new(A9H_ADV);
    let (p, _) = f.residual();
    f.e.ledger().set_sequence_number(11);
    let out = f.with(&[p], || f.adv().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
    row("SP-4e", &f, "L+1: transfer sem stage (validade de ledger)", &out, Out::Gate("StaleContext"));

    let f = Lab::new(A9H_ADV);
    f.residual();
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("SP-4f", &f, "resíduo do id 2 não bloqueia o id 1 no mesmo par", &f.exec(&[a], 1, &f.payee, 50), Out::Ok);
}

#[test]
fn sp4g_swallowed_failure_residual() {
    let f = Lab::new(A9H_ADV);
    let wrong = f.agent(&f.ember, 1, 0, &f.payee, 50);
    f.e.set_auths(&[wrong]);
    let moved = f.adv().x_swallow(&1, &f.holder.id, &f.payee, &50);
    f.e.set_auths(&[]);
    assert!(!moved);
    let c = f.snap().ctx[0].clone().expect("falha engolida confirma o contexto");
    assert_eq!((c.id, c.amount, f.snap().bal[0]), (1, 50, 1000));
    println!("EVID | SP-4g | A9-H/adv | x_swallow -> Ok(false); resíduo id={} amount={} confirmado; saldo 1000", c.id, c.amount);
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    let out = f.with(&[a], || f.adv().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
    row("SP-4g", &f, "consumir resíduo de falha engolida, sem stage", &out, auth("executor"));
    let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
    row("SP-4g", &f, "controle: outro mandato no mesmo par executa", &f.exec(&[b], 2, &f.payee, 50), Out::Ok);
}

// =========================================================== SP-5 (T03)
#[test]
fn sp5_two_transfers_one_invocation() {
    let cases = [
        (false, false, "1 stage, 1 atestação, 2 transfers", Out::Gate("NoContext")),
        (true, false, "re-stage sem re-atestar", auth("executor")),
        (false, true, "re-atestar sem re-stage", Out::Gate("NoContext")),
        (true, true, "controle: re-stage e re-atestar", Out::Ok),
    ];
    for (restage, reattest, label, expect) in cases {
        let f = Lab::new(A9H_ADV);
        let a0 = f.agent(&f.nova, 1, 0, &f.payee, 50);
        let a1 = f.agent(&f.nova, 1, 1, &f.payee, 50);
        let out = f.with(&[a0, a1], || f.adv().try_x_double(&1, &f.holder.id, &f.payee, &50, &restage, &reattest));
        row("SP-5", &f, label, &out, expect);
        if out == Out::Ok {
            assert_eq!(f.snap().st(1).seq, 2);
        }
    }
    println!("DIFF | SP-5 | sem contexto -> NoContext (independe da atestação); com contexto e sem atestação do frame -> Auth(executor)");
}

// =========================================================== SP-7 (T05)
#[test]
fn sp7_agent_authorization_independent() {
    let f = Lab::new(A9H);
    let wrong = f.agent(&f.ember, 1, 0, &f.payee, 50);
    row("SP-7", &f, "agente incorreto: Ember assina o id 1 (de Nova)", &f.exec(&[wrong], 1, &f.payee, 50), auth("nova"));
    println!("RAW | SP-7 agente incorreto | {}", f.raw.borrow());
    row("SP-7", &f, "ausência de qualquer autorização do agente", &f.exec(&[], 1, &f.payee, 50), auth("nova"));
    println!("RAW | SP-7 sem autorização | {}", f.raw.borrow());
    let other_spender = Address::generate(&f.e);
    let e1 = f.agent_full(&f.nova, 1, 0, &f.holder.id, &f.payee, 50, 400, Some((&f.gate, &f.token, &other_spender)));
    row("SP-7", &f, "Nova assina spender diferente do Executor", &f.exec(&[e1], 1, &f.payee, 50), auth("nova"));
    let e2 = f.agent(&f.nova, 1, 0, &f.other, 50);
    row("SP-7", &f, "Nova assina destino diferente (other)", &f.exec(&[e2], 1, &f.payee, 50), auth("nova"));
    let e3 = f.agent(&f.holder, 1, 0, &f.payee, 50);
    row("SP-7", &f, "holder (não o agente) assina a tupla", &f.exec(&[e3], 1, &f.payee, 50), auth("nova"));
    // Conferência de estado: `with` já exige snapshot integral idêntico em cada falha.
    let s = f.snap();
    assert_eq!((s.bal, s.allow, s.st(1).seq, s.st(1).spent, s.ctx.clone()), ([1000, 500, 0, 0], [400, 300], 0, 0, [None, None, None]));
    println!("EVID | SP-7 | A9-H | após 5 rejeições: saldos, allowance, State(1), State(2) e contextos inalterados");
    let ok = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("SP-7", &f, "controle: Nova assina a tupla correta", &f.exec(&[ok], 1, &f.payee, 50), Out::Ok);

    // A atestação do Executor sozinha não basta, e a do agente sozinha também não.
    let f = Lab::new(A9H_ADV);
    let ok = f.agent(&f.nova, 1, 0, &f.payee, 50);
    let out = f.with(&[ok], || f.adv().try_x_unattested(&1, &f.holder.id, &f.payee, &50));
    row("SP-7", &f, "assinatura válida do agente, sem atestação do Executor", &out, auth("executor"));
    println!("RAW | SP-7 sem atestação | {}", f.raw.borrow());
    let out = f.with(&[], || f.adv().try_x_custom(&1, &f.holder.id, &f.payee, &50, &1, &f.payee, &50, &0));
    row("SP-7", &f, "atestação válida do Executor, sem assinatura do agente", &out, auth("nova"));
}

// ====================================================== T05 × SP-4c (F2-01)
/// Mesmo cenário residual de SP-4c: resíduo de Ember (id 2) em (holder, payee)
/// e Executor de laboratório que lê o resíduo e o reatesta no mesmo ledger
/// (`x_move_peek`). A reatestação do Executor não substitui o agente: sem
/// credencial e com agente incorreto a transferência é rejeitada, com estado e
/// resíduo preservados; com a entrada válida de Ember passa, e a contabilidade
/// é a do mandato 2 com `last_corr` igual ao corr RESIDUAL.
#[test]
fn t05_sp4c_combined_residual_path() {
    let f = Lab::new(A9H_ADV);
    let (presigned, residual_corr) = f.residual();
    let residual = f.snap().ctx[0].clone().unwrap();
    let peek = |entries: &[Entry]| f.with(entries, || f.adv().try_x_move_peek(&f.holder.id, &f.payee, &50));
    let raw = |id: &str| println!("RAW | {id} | {}", f.raw.borrow());

    let out = peek(&[]);
    row("T05/SP-4c", &f, "reatesta o resíduo, sem credencial do agente", &out, auth("ember"));
    raw("T05/SP-4c sem credencial");
    assert_eq!(f.snap().ctx[0].as_ref(), Some(&residual), "resíduo preservado");

    let wrong = f.agent(&f.nova, 2, 0, &f.payee, 50);
    let out = peek(&[wrong]);
    row("T05/SP-4c", &f, "reatesta o resíduo, agente incorreto (Nova assina o id 2)", &out, auth("ember"));
    raw("T05/SP-4c agente incorreto");
    assert_eq!(f.snap().ctx[0].as_ref(), Some(&residual), "resíduo preservado");

    let holder_signs = f.agent(&f.holder, 2, 0, &f.payee, 50);
    let out = peek(&[holder_signs]);
    row("T05/SP-4c", &f, "reatesta o resíduo, titular (não o agente) assina", &out, auth("ember"));
    assert_eq!(f.snap().ctx[0].as_ref(), Some(&residual), "resíduo preservado");

    let before = f.snap();
    let out = peek(&[presigned]);
    row("T05/SP-4c", &f, "reatesta o resíduo, entrada válida de Ember (sucesso residual)", &out, Out::Ok);
    let s = f.snap();
    assert_eq!(s.bal[0], before.bal[0] - 50, "débito do titular");
    assert_eq!(s.bal[2], before.bal[2] + 50, "crédito do destinatário");
    assert_eq!(s.allow[0], before.allow[0] - 50, "allowance (holder, Executor)");
    assert_eq!(s.st(2), State { spent: 50, seq: 1, revoked: false, last_corr: residual_corr }, "State(2) com corr residual");
    assert_eq!(s.ctx[0], None, "Ctx(holder, payee) removido");
    assert_eq!((s.st(1), &s.grants), (before.st(1), &before.grants), "mandato 1 e Grants intocados");
    assert_eq!((s.bal[1], s.bal[3], s.allow[1]), (before.bal[1], before.bal[3], before.allow[1]));
    println!(
        "EVID | T05/SP-4c | A9-H/adv | sucesso residual: holder {}->{} payee {}->{} allowance {}->{}; State(2)={{spent 50, seq 1, last_corr {residual_corr} = corr residual}}; Ctx removido; State(1) intocado",
        before.bal[0], s.bal[0], before.bal[2], s.bal[2], before.allow[0], s.allow[0]
    );

    // Controle em L+1: a mesma reatestação, com a entrada válida, é recusada.
    let f = Lab::new(A9H_ADV);
    let (presigned, _) = f.residual();
    let residual = f.snap().ctx[0].clone().unwrap();
    f.e.ledger().set_sequence_number(11);
    let out = f.with(&[presigned], || f.adv().try_x_move_peek(&f.holder.id, &f.payee, &50));
    row("T05/SP-4c", &f, "controle L+1: reatesta o resíduo com entrada válida", &out, Out::Gate("StaleContext"));
    assert_eq!(f.snap().ctx[0], Some(residual), "resíduo preservado após a rejeição");
}

// =========================================================== SP-8 (T06)
#[test]
fn sp8_validated_authorization_then_rollback_and_retry() {
    let f = Lab::new(A9H);
    let c1 = f.e.register(Caller, ());
    let c2 = f.e.register(Caller, ());
    f.name("caller1", &c1);
    f.name("caller2", &c2);
    let cl = CallerClient::new(&f.e, &c1);
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);

    // (a) Falha da invocação raiz DEPOIS de execute concluir.
    let out = f.with(std::slice::from_ref(&a), || cl.try_run_then_fail(&f.exec, &1, &f.holder.id, &f.payee, &50));
    row("SP-8a", &f, "execute conclui, chamador falha depois (raiz)", &out, Out::Caller(777));
    let t = f.trace.borrow().clone();
    for c in &t {
        println!("CALL | SP-8a | {c}");
    }
    let pos = |needle: &str| t.iter().position(|c| c.contains(needle)).unwrap_or_else(|| panic!("{needle} ausente"));
    let check = pos("-> nova, __check_auth");
    assert!(pos("<- __check_auth") > check, "a assinatura do agente foi verificada");
    assert!(t.iter().rposition(|c| c.contains("<- execute")).unwrap() > check, "execute retornou antes da falha");
    println!("EVID | SP-8a | A9-H | __check_auth de Nova chamado e retornado, execute retornou; depois Caller(#777); estado integral restaurado");
    row("SP-8a", &f, "nova tentativa com a MESMA entrada (nonce não consumido)", &f.exec(std::slice::from_ref(&a), 1, &f.payee, 50), Out::Ok);
    row("SP-8a", &f, "replay da mesma entrada após sucesso", &f.exec(std::slice::from_ref(&a), 1, &f.payee, 50), auth("nova"));

    // (b) Falha recuperável numa sub-chamada (try_call): o resto da transação confirma.
    let f2 = Lab::new(A9H);
    let d1 = f2.e.register(Caller, ());
    let d2 = f2.e.register(Caller, ());
    f2.name("caller1", &d1);
    f2.name("caller2", &d2);
    let b = f2.agent(&f2.nova, 1, 0, &f2.payee, 50);
    let before = f2.snap();
    f2.e.set_auths(std::slice::from_ref(&b));
    let ok = CallerClient::new(&f2.e, &d1).nested(&d2, &f2.exec, &1, &f2.holder.id, &f2.payee, &50);
    let t = f2.calls(true);
    f2.e.set_auths(&[]);
    assert!(!ok, "a sub-chamada falhou e foi engolida");
    assert!(t.iter().any(|c| c.contains("-> nova, __check_auth")), "o agente foi verificado na sub-chamada");
    assert_eq!(before, f2.snap(), "rollback da sub-chamada: saldos, State, contexto e allowance intactos");
    println!("ROW | SP-8b     | A9-H       | {:<62} | Ok(false) e estado inalterado", "sub-chamada valida o agente e falha; raiz confirma");
    row("SP-8b", &f2, "nova tentativa com a MESMA entrada", &f2.exec(std::slice::from_ref(&b), 1, &f2.payee, 50), Out::Ok);
    assert_eq!(f2.snap().st(1).seq, 1);
}

// =========================================================== SP-9 (T07)
#[test]
fn sp9_ledger_change_and_cross_authorizations() {
    // Mudança de ledger: a credencial do agente atravessa ledgers; o contexto não.
    let f = Lab::new(A9H);
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50); // assinada em L=10, expira em 410
    f.e.ledger().set_sequence_number(15);
    row("SP-9", &f, "entrada assinada em L, execute em L+5", &f.exec(&[a], 1, &f.payee, 50), Out::Ok);
    let late = f.agent_full(&f.nova, 1, 1, &f.holder.id, &f.payee, 50, 20, None);
    f.e.ledger().set_sequence_number(21);
    row("SP-9", &f, "entrada expirada (signature_expiration_ledger=20, L=21)", &f.exec(&[late], 1, &f.payee, 50), auth("nova"));

    let f = Lab::new(A9H_ADV);
    let (p, _) = f.residual();
    f.e.ledger().set_sequence_number(11);
    let out = f.with(std::slice::from_ref(&p), || f.adv().try_x_move_peek(&f.holder.id, &f.payee, &50));
    row("SP-9", &f, "L+1: MALICIOSO atesta o resíduo de L", &out, Out::Gate("StaleContext"));
    row("SP-9", &f, "L+1: execute honesto sobrescreve o resíduo vencido", &f.exec(&[p], 2, &f.payee, 50), Out::Ok);

    // Autorizações cruzadas.
    let f = Lab::new(A9H);
    let nova1 = f.agent(&f.nova, 1, 0, &f.payee, 50);
    let ember2 = f.agent(&f.ember, 2, 0, &f.payee, 50);
    row("SP-9", &f, "entrada de Nova (id 1) apresentada para o id 2", &f.exec(std::slice::from_ref(&nova1), 2, &f.payee, 50), auth("ember"));
    row("SP-9", &f, "entrada de Ember (id 2) apresentada para o id 1", &f.exec(std::slice::from_ref(&ember2), 1, &f.payee, 50), auth("nova"));
    let wrong_seq = f.agent(&f.nova, 1, 1, &f.payee, 50);
    row("SP-9", &f, "Nova assina seq 1 com State(1).seq=0", &f.exec(&[wrong_seq], 1, &f.payee, 50), auth("nova"));
    let gate2 = Address::generate(&f.e);
    f.name("gate2", &gate2);
    let foreign = f.agent_full(&f.nova, 1, 0, &f.holder.id, &f.payee, 50, 400, Some((&gate2, &f.token, &f.exec)));
    row("SP-9", &f, "entrada de Nova assinada para outro Gate", &f.exec(&[foreign], 1, &f.payee, 50), auth("nova"));
    row(
        "SP-9",
        &f,
        "as duas entradas juntas: id 1 consome só a de Nova",
        &f.exec(&[nova1.clone(), ember2.clone()], 1, &f.payee, 50),
        Out::Ok,
    );
    row("SP-9", &f, "a entrada de Ember continua válida para o id 2", &f.exec(&[ember2], 2, &f.payee, 50), Out::Ok);
    row("SP-9", &f, "a de Nova já foi consumida (replay)", &f.exec(&[nova1], 1, &f.payee, 50), auth("nova"));
}
