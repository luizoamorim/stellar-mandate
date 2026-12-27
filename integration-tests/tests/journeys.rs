//! The two TASK-001 financial journeys and the essential TASK-002 scenarios
//! (SP-3, SP-8, SP-9, T10, T16) on the four deployed contracts.
//! SP-1 is AT-01, SP-7 is AUTH-05/06 + AT-04/05 and T17 is AT-10
//! (`tests/atomicity.rs`, `tests/authorization.rs`).
use integration_tests::{
    adversary::{Caller, CallerClient},
    both,
    harness::*,
};
use mandate_interfaces::*;
use soroban_sdk::testutils::Ledger;

/// [holder balance, payee balance, allowance(holder, Executor), spent 1, spent 2, seq 1, seq 2]
fn ledger7(d: &Demo) -> [i128; 7] {
    let s = d.snap();
    assert_eq!(s.ctx, [None, None, None], "nenhum contexto pode restar");
    [s.bal[0], s.bal[2], s.allow[0], s.st(1).spent, s.st(2).spent, s.st(1).seq as i128, s.st(2).seq as i128]
}

// ------------------------------------------------------------ journeys
both!(journeys_control_and_selective_revocation, |k: Kind| {
    for revoked in [false, true] {
        let d = Demo::new(k);
        let j = if revoked { "J-2" } else { "J-1" };
        let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
        row(j, &d, "Nova move 50 (seq 0)", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
        let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
        row(j, &d, "Ember move 50 (seq 0)", &d.exec(&[b], 2, &d.payee, 50), Out::Ok);
        let presigned = d.agent(&d.ember, 2, 1, &d.payee, 50);
        if revoked {
            row(j, &d, "titular revoga o mandato de Ember", &d.revoke(2, &d.holder), Out::Ok);
        }
        let expect = if revoked { Out::Gate(GateError::Revoked) } else { Out::Ok };
        row(j, &d, "ordem pré-assinada de Ember (seq 1)", &d.exec(&[presigned], 2, &d.payee, 50), expect);
        let c = d.agent(&d.nova, 1, 1, &d.payee, 50);
        row(j, &d, "nova ordem de Nova (seq 1)", &d.exec(&[c], 1, &d.payee, 50), Out::Ok);
        let got = ledger7(&d);
        let want = if revoked { [850, 150, 250, 100, 50, 2, 1] } else { [800, 200, 200, 100, 100, 2, 2] };
        println!(
            "JOURNEY | {j} | {:<14} | revogada={revoked} titular={} destinatário={} allowance={} consumo Nova/Ember={}/{} seq={}/{} supply={}",
            d.label(), got[0], got[1], got[2], got[3], got[4], got[5], got[6], d.snap().supply
        );
        assert_eq!(got, want);
        assert_eq!(d.snap().supply, SUPPLY + SUPPLY2, "a jornada não cria nem destrói unidades");
    }
});

// ------------------------------------------------------------ SP-3
both!(sp3_attestation_scope_next_subcall, |k: Kind| {
    let d = Demo::deploy(k, Opts { exec: Exec::Adversarial, ..Opts::default() });
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let out = d.with(std::slice::from_ref(&a), || d.adv().try_x_attest_before_stage(&1, &d.holder.id, &d.payee, &50));
    row("SP-3a", &d, "atestação ANTES do stage", &out, auth("executor"));
    let out = d.with(std::slice::from_ref(&a), || d.adv().try_x_attest_then_view(&1, &d.holder.id, &d.payee, &50));
    row("SP-3b", &d, "stage, atestação, view intermediária, transfer", &out, auth("executor"));
    row("SP-3c", &d, "controle: ordem correta (executor::run)", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ SP-8
both!(sp8_authorization_validated_then_rollback_and_retry, |k: Kind| {
    let d = Demo::new(k);
    let c1 = d.e.register(Caller, ());
    let c2 = d.e.register(Caller, ());
    d.name("caller1", &c1);
    d.name("caller2", &c2);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let cl = CallerClient::new(&d.e, &c1);
    let out = d.with(std::slice::from_ref(&a), || cl.try_run_then_fail(&d.exec, &1, &d.holder.id, &d.payee, &50));
    row("SP-8a", &d, "execute conclui, chamador falha depois (raiz)", &out, Out::Caller(777));
    let t = d.trace.borrow().clone();
    let pos = |needle: &str| t.iter().position(|c| c.contains(needle)).unwrap_or_else(|| panic!("{needle} ausente"));
    let check = pos("-> nova, __check_auth");
    assert!(pos("<- __check_auth") > check, "a assinatura do agente foi verificada");
    assert!(t.iter().rposition(|c| c.contains("<- execute")).unwrap() > check, "execute retornou antes da falha");
    println!("EVID | SP-8a     | {:<14} | __check_auth de Nova chamado e retornado, execute retornou; depois Caller(#777); estado integral restaurado", d.label());
    row("SP-8a", &d, "nova tentativa com a MESMA entrada", &d.exec(std::slice::from_ref(&a), 1, &d.payee, 50), Out::Ok);
    row("SP-8a", &d, "replay da mesma entrada após sucesso", &d.exec(&[a], 1, &d.payee, 50), auth("nova"));
    let d2 = Demo::new(k);
    let e1 = d2.e.register(Caller, ());
    let e2 = d2.e.register(Caller, ());
    d2.name("caller1", &e1);
    d2.name("caller2", &e2);
    let b = d2.agent(&d2.nova, 1, 0, &d2.payee, 50);
    let before = d2.snap();
    let before_ledger = ledger_entries(&d2.e);
    d2.e.set_auths(std::slice::from_ref(&b));
    let ok = CallerClient::new(&d2.e, &e1).nested(&e2, &d2.exec, &1, &d2.holder.id, &d2.payee, &50);
    let t = d2.calls(true);
    d2.e.set_auths(&[]);
    assert!(!ok, "a raiz confirma com Ok(false)");
    // W-03: the agent was authenticated and execute returned inside the
    // failed sub-call; the whole ledger is back to its previous state.
    let pos = |needle: &str| t.iter().position(|c| c.contains(needle)).unwrap_or_else(|| panic!("{needle} ausente"));
    let check = pos("-> nova, __check_auth");
    assert!(pos("<- __check_auth") > check && t.iter().rposition(|c| c.contains("<- execute")).unwrap() > check);
    assert_eq!(before, d2.snap(), "rollback da sub-chamada (snapshot tipado)");
    assert!(ledger_entries(&d2.e) == before_ledger, "rollback da sub-chamada (ledger integral)");
    println!("EVID | SP-8b     | {:<14} | __check_auth de Nova chamado e retornado e execute retornado dentro da sub-chamada; raiz Ok(false); ledger integral igual", d2.label());
    row("SP-8b", &d2, "sub-chamada valida o agente e falha; raiz confirma Ok(false)", &Out::Ok, Out::Ok);
    row("SP-8b", &d2, "nova tentativa com a MESMA entrada", &d2.exec(&[b], 1, &d2.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ SP-9
both!(sp9_ledger_change_and_cross_authorizations, |k: Kind| {
    let d = Demo::new(k);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    d.e.ledger().set_sequence_number(15);
    row("SP-9", &d, "entrada assinada em L, execute em L+5", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    let nova1 = d.agent(&d.nova, 1, 1, &d.payee, 50);
    let ember2 = d.agent(&d.ember, 2, 0, &d.payee, 50);
    row("SP-9", &d, "entrada de Nova (id 1) apresentada para o id 2", &d.exec(std::slice::from_ref(&nova1), 2, &d.payee, 50), auth("ember"));
    row("SP-9", &d, "as duas entradas juntas: id 1 consome só a de Nova", &d.exec(&[nova1.clone(), ember2.clone()], 1, &d.payee, 50), Out::Ok);
    row("SP-9", &d, "a entrada de Ember continua válida para o id 2", &d.exec(&[ember2], 2, &d.payee, 50), Out::Ok);
    row("SP-9", &d, "a de Nova já foi consumida (replay)", &d.exec(&[nova1], 1, &d.payee, 50), auth("nova"));
    let d = Demo::deploy(k, Opts { exec: Exec::Adversarial, ..Opts::default() });
    let (p, _) = d.residual();
    d.e.ledger().set_sequence_number(11);
    let out = d.with(std::slice::from_ref(&p), || d.adv().try_x_move_peek(&d.holder.id, &d.payee, &50));
    row("SP-9", &d, "L+1: Executor malicioso atesta o resíduo de L", &out, Out::Gate(GateError::StaleContext));
    row("SP-9", &d, "L+1: execute honesto sobrescreve o resíduo vencido", &d.exec(&[p], 2, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ T10
both!(t10_two_consecutive_stagings, |k: Kind| {
    let d = Demo::deploy(k, Opts { exec: Exec::Adversarial, ..Opts::default() });
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    let out = d.with(std::slice::from_ref(&b), || d.adv().try_x_stage_twice(&d.holder.id, &d.payee, &1, &50, &2, &50, &false, &50));
    row("T10", &d, "stage(1), stage(2), atesta o 2º: consome o 2º", &out, Out::Ok);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let out = d.with(&[a], || d.adv().try_x_stage_twice(&d.holder.id, &d.payee, &1, &50, &2, &50, &true, &50));
    row("T10", &d, "stage(1), stage(2), atesta o 1º (sobrescrito)", &out, auth("executor"));
    let a = d.agent(&d.nova, 1, 0, &d.payee, 30);
    let out = d.with(&[a], || d.adv().try_x_stage_twice(&d.holder.id, &d.payee, &1, &30, &1, &50, &true, &30));
    row("T10", &d, "stage(1,30), stage(1,50), atesta e move 30", &out, Out::Gate(GateError::ContextMismatch));
});

// ------------------------------------------------------------ T16
both!(t16_rollback_restores_prior_context, |k: Kind| {
    let d = Demo::deploy(k, Opts { exec: Exec::Adversarial, ..Opts::default() });
    let (_, residual_corr) = d.residual();
    let residue = d.snap().ctx[0].clone();
    let wrong = d.agent(&d.ember, 1, 0, &d.payee, 50);
    row("T16", &d, "com contexto anterior (resíduo): execute falha (agente errado)", &d.exec(&[wrong], 1, &d.payee, 50), auth("nova"));
    assert_eq!(d.snap().ctx[0], residue, "rollback restaura o resíduo (corr {residual_corr})");
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("T16", &d, "controle: execução válida sobrescreve e consome", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    assert_eq!(d.snap().ctx[0], None);
    let d = Demo::new(k);
    let wrong = d.agent(&d.ember, 1, 0, &d.payee, 50);
    row("T16", &d, "sem contexto anterior: falha mantém o par vazio", &d.exec(&[wrong], 1, &d.payee, 50), auth("nova"));
    assert_eq!(d.snap().ctx[0], None);
});
