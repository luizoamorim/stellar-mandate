//! T04 — regressões do HIGH-01 contra baselines apropriadas.
//!
//! Cada caso roda a MESMA sequência na baseline e no A9-H. A baseline precisa
//! exibir a falha (asserção "vulnerável") e o A9-H precisa rejeitá-la ou
//! contê-la (asserção "corrigido"). Se o desenho regredir para a baseline, a
//! asserção do A9-H falha.
//! - A0 = Gate/Router de 97a9c6a (slot Pending global) + Router defeituoso;
//! - A3+A9/adv = mesmo Gate sem verificação da atestação + Executor defeituoso.
use super::a0lab::A0Lab;
use super::*;
use crate::phase2::adversary::{Caller, CallerClient};

fn regr(id: &str, variant: &str, case: &str, out: &str, verdict: &str) {
    println!("REGR | {id:<4} | {variant:<10} | {case:<58} | {out:<34} | {verdict}");
}

#[test]
fn r1_global_dos_by_residual_of_other_mandate() {
    // A0: um Pending residual de QUALQUER mandato bloqueia todos (P1 da Fase 1).
    let a = A0Lab::new();
    a.r().stage_only(&2);
    assert!(a.g().pending());
    let out = a.exec(&[a.agent(&a.nova, 1, 0, 50)], 1, 50);
    regr("R-1", "A0", "resíduo do id 2; execute válido do id 1", &out.to_string(), "vulnerável (bloqueado)");
    assert_ne!(out, Out::Ok);
    // A9-H: o resíduo é por par e sobrescrito pelo stage; não bloqueia.
    let f = Lab::new(A9H_ADV);
    f.residual();
    let out = f.exec(&[f.agent(&f.nova, 1, 0, &f.payee, 50)], 1, &f.payee, 50);
    regr("R-1", f.label(), "resíduo do id 2; execute válido do id 1", &out.to_string(), "corrigido");
    assert_eq!(out, Out::Ok);
}

#[test]
fn r2_swallowed_failure_leaves_state() {
    // A0: o Router engole a falha e confirma o Pending (P2).
    let a = A0Lab::new();
    a.e.set_auths(&[a.agent(&a.ember, 1, 0, 50)]); // agente errado
    let moved = a.r().execute_swallow(&1, &a.holder.id, &a.payee, &50);
    a.e.set_auths(&[]);
    regr("R-2", "A0", "Router engole falha do hook", &format!("Ok({moved}), pending={}", a.g().pending()), "vulnerável (Pending confirmado)");
    assert!(!moved && a.g().pending());
    // A9-H definitivo: um chamador externo que engole a falha não deixa resíduo (G2).
    let f = Lab::new(A9H);
    let c = f.e.register(Caller, ());
    f.name("caller1", &c);
    f.e.set_auths(&[f.agent(&f.ember, 1, 0, &f.payee, 50)]);
    let moved = CallerClient::new(&f.e, &c).swallow(&f.exec, &1, &f.holder.id, &f.payee, &50);
    f.e.set_auths(&[]);
    let ctx = f.snap().ctx[0].clone();
    regr("R-2", f.label(), "chamador externo engole falha do execute", &format!("Ok({moved}), ctx={}", ctx.is_some()), "corrigido (sem resíduo)");
    assert!(!moved && ctx.is_none());
}

#[test]
fn r3_stale_state_consumed_later_same_ledger() {
    // A0: Pending confirmado por falha engolida é consumido depois sem stage (P3).
    let a = A0Lab::new();
    a.e.set_auths(&[a.agent(&a.ember, 1, 0, 50)]);
    a.r().execute_swallow(&1, &a.holder.id, &a.payee, &50);
    a.e.set_auths(&[]);
    let out = a.with(&[a.agent(&a.nova, 1, 0, 50)], || a.r().try_move_unstaged(&a.holder.id, &a.payee, &50));
    regr("R-3", "A0", "consumir Pending residual sem stage", &out.to_string(), "vulnerável (aceito)");
    assert_eq!(out, Out::Ok);
    // A3+A9 sem atestação: o mesmo padrão sobre o contexto por par (SP-4a/SP-4g).
    for setup in [A3_ADV, A9H_ADV] {
        let f = Lab::new(setup);
        f.e.set_auths(&[f.agent(&f.ember, 1, 0, &f.payee, 50)]);
        assert!(!f.adv().x_swallow(&1, &f.holder.id, &f.payee, &50));
        f.e.set_auths(&[]);
        assert!(f.snap().ctx[0].is_some());
        let out = f.with(&[f.agent(&f.nova, 1, 0, &f.payee, 50)], || f.adv().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
        let vuln = setup.gate == GateKind::A3;
        regr("R-3", f.label(), "consumir contexto de falha engolida sem stage", &out.to_string(), if vuln { "vulnerável (aceito)" } else { "corrigido" });
        assert_eq!(out, if vuln { Out::Ok } else { auth("executor") });
    }
}

#[test]
fn r4_residual_consumed_by_defective_executor() {
    // SP-4a e SP-4b: resíduo de T1 consumido em T2 no mesmo ledger.
    for setup in [A3_ADV, A9H_ADV] {
        let vuln = setup.gate == GateKind::A3;
        let f = Lab::new(setup);
        let (p, _) = f.residual();
        let out = f.with(&[p], || f.adv().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
        regr("R-4a", f.label(), "T2: transfer sem stage e sem atestar", &out.to_string(), if vuln { "vulnerável (aceito)" } else { "corrigido" });
        assert_eq!(out, if vuln { Out::Ok } else { auth("executor") });
        let f = Lab::new(setup);
        let (p, _) = f.residual();
        let out = f.with(&[p], || f.adv().try_x_move_guess(&2, &f.holder.id, &f.payee, &50));
        regr("R-4b", f.label(), "T2: atesta com corr novo, sem stage", &out.to_string(), if vuln { "vulnerável (aceito)" } else { "corrigido" });
        assert_eq!(out, if vuln { Out::Ok } else { auth("executor") });
    }
}

#[test]
fn r5_limit_recognized_malicious_executor() {
    // G2 / N-01: o limite NÃO é corrigido por A9-H; fica registrado como premissa.
    for setup in [A3_ADV, A9H_ADV] {
        let f = Lab::new(setup);
        let (p, _) = f.residual();
        let out = f.with(&[p], || f.adv().try_x_move_peek(&f.holder.id, &f.payee, &50));
        regr("R-5", f.label(), "Executor MALICIOSO atesta o resíduo (SP-4c)", &out.to_string(), "limite reconhecido (premissa)");
        assert_eq!(out, Out::Ok);
    }
}
