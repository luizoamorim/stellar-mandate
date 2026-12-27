//! T08–T17, G6 (separação de nonces), N-03/N-04 (inicialização) e as condições
//! C-* do spike portadas para o código definitivo.
use super::*;
use crate::gate::{Key, TTL_MARGIN};
use soroban_sdk::testutils::storage::{Persistent as _, Temporary as _};

fn ttl(f: &Lab, k: &Key) -> u32 {
    f.e.as_contract(&f.gate, || f.e.storage().persistent().get_ttl(k))
}
/// Manutenção externa de TTL (modela ExtendFootprintTTLOp, que é permissionless).
fn maintain(f: &Lab, id: u32, to: u32) {
    f.e.as_contract(&f.gate, || {
        let p = f.e.storage().persistent();
        p.extend_ttl(&Key::Grant(id), to, to);
        p.extend_ttl(&Key::State(id), to, to);
    });
}

// =========================================================== T08
#[test]
fn t08_two_equivalent_mandates_same_agent() {
    let f = Lab::new(A9H);
    assert_eq!(f.issue(3, &f.nova, &f.payee, 200, 1000), Out::Ok); // termos idênticos ao id 1
    assert_eq!(f.snap().grants[0], f.snap().grants[2]);
    let a1 = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("T08", &f, "entrada do id 1 apresentada para o id 3 (termos iguais)", &f.exec(std::slice::from_ref(&a1), 3, &f.payee, 50), auth("nova"));
    row("T08", &f, "id 1 com a sua entrada", &f.exec(&[a1], 1, &f.payee, 50), Out::Ok);
    let a3 = f.agent(&f.nova, 3, 0, &f.payee, 50);
    row("T08", &f, "id 3 com a sua entrada (seq próprio = 0)", &f.exec(std::slice::from_ref(&a3), 3, &f.payee, 50), Out::Ok);
    row("T08", &f, "replay da entrada do id 3", &f.exec(&[a3], 3, &f.payee, 50), auth("nova"));
    let (s1, s3) = (f.snap().st(1), f.snap().st(3));
    assert_eq!((s1.spent, s1.seq, s3.spent, s3.seq), (50, 1, 50, 1));
    assert_ne!(s1.last_corr, s3.last_corr);
    let x1 = f.agent(&f.nova, 1, 1, &f.payee, 150);
    row("T08", &f, "id 1 esgota o seu cap (200)", &f.exec(&[x1], 1, &f.payee, 150), Out::Ok);
    let x3 = f.agent(&f.nova, 3, 1, &f.payee, 150);
    row("T08", &f, "id 3 tem cap independente (200)", &f.exec(&[x3], 3, &f.payee, 150), Out::Ok);
    // A allowance compartilhada (400) acabou; o token rejeitaria antes do Gate (T15).
    f.e.as_contract(&f.token, || Base::set_allowance(&f.e, &f.holder.id, &f.exec, 400, 50_000));
    let y1 = f.agent(&f.nova, 1, 2, &f.payee, 1);
    row("T08", &f, "id 1 acima do cap", &f.exec(&[y1], 1, &f.payee, 1), Out::Gate("CapExceeded"));
}

// =========================================================== T09
#[test]
fn t09_two_distinct_holders() {
    for setup in [A9H, A9H_ADV] {
        let f = Lab::new(setup);
        let m4 = f.mandate(&f.nova, &f.holder2, &f.payee, 200, 1000);
        assert_eq!(f.issue_m(4, &m4, &f.holder2), Out::Ok);
        if setup.exec == ExecKind::Adv {
            f.residual(); // resíduo em (holder, payee) não afeta (holder2, payee)
        }
        let a1 = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("T09", &f, "entrada do id 1 (holder) usada com from=holder2", &f.exec_from(&[a1], 1, &f.holder2.id, &f.payee, 50), Out::Gate("PairMismatch"));
        let wrong_from = f.agent_full(&f.nova, 4, 0, &f.holder.id, &f.payee, 50, 400, None);
        row("T09", &f, "Nova assina id 4 com from=holder (é do holder2)", &f.exec_from(&[wrong_from], 4, &f.holder2.id, &f.payee, 50), auth("nova"));
        let ok4 = f.agent_full(&f.nova, 4, 0, &f.holder2.id, &f.payee, 50, 400, None);
        row("T09", &f, "id 4 do holder2 com a sua entrada", &f.exec_from(&[ok4], 4, &f.holder2.id, &f.payee, 50), Out::Ok);
        let s = f.snap();
        assert_eq!((s.bal[0], s.bal[1], s.allow[0], s.allow[1]), (1000, 450, 400, 250), "fundos e allowance do holder intocados");
        assert_eq!(s.ctx[2], None);
        let ok1 = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("T09", &f, "controle: id 1 do holder", &f.exec(&[ok1], 1, &f.payee, 50), Out::Ok);
        assert_eq!((f.snap().st(1).seq, f.snap().st(4).seq), (1, 1));
    }
}

// =========================================================== T10
#[test]
fn t10_two_consecutive_stagings_before_consumption() {
    let f = Lab::new(A9H_ADV);
    let (h, p) = (f.holder.id.clone(), f.payee.clone());
    // (a) stage id1, stage id2 (sobrescreve), atesta o 2º, move 50 com Ember.
    let b = f.agent(&f.ember, 2, 0, &p, 50);
    f.e.set_auths(&[b]);
    let (na, nb) = f.adv().x_stage_twice(&h, &p, &1, &50, &2, &50, &false, &50);
    f.e.set_auths(&[]);
    let s = f.snap();
    println!("ROW | T10       | A9-H/adv   | {:<62} | Ok", "stage(1), stage(2), atesta o 2º: consome o 2º");
    assert_eq!((s.st(2).last_corr, s.st(2).seq, s.st(1).seq, s.ctx[0].clone()), (nb, 1, 0, None));
    assert_ne!(na, nb);
    // (b) atestar o 1º (sobrescrito) é rejeitado; tudo revertido, sem contexto.
    let a = f.agent(&f.nova, 1, 0, &p, 50);
    let out = f.with(&[a], || f.adv().try_x_stage_twice(&h, &p, &1, &50, &2, &50, &true, &50));
    row("T10", &f, "stage(1), stage(2), atesta o 1º (sobrescrito)", &out, auth("executor"));
    // (c) mesmo id, valores diferentes: o 2º stage vale.
    let a = f.agent(&f.nova, 1, 0, &p, 50);
    f.e.set_auths(&[a]);
    let (_, nb) = f.adv().x_stage_twice(&h, &p, &1, &30, &1, &50, &false, &50);
    f.e.set_auths(&[]);
    println!("ROW | T10       | A9-H/adv   | {:<62} | Ok", "stage(1,30), stage(1,50), atesta e move 50");
    assert_eq!((f.snap().st(1).spent, f.snap().st(1).last_corr), (50, nb));
    // (d) atestar e mover o valor sobrescrito (30) falha no contexto (50).
    let a = f.agent(&f.nova, 1, 1, &p, 30);
    let out = f.with(&[a], || f.adv().try_x_stage_twice(&h, &p, &1, &30, &1, &50, &true, &30));
    row("T10", &f, "stage(1,30), stage(1,50), atesta e move 30", &out, Out::Gate("ContextMismatch"));
}

// =========================================================== T11
#[test]
fn t11_asymmetric_absence_of_grant_and_state() {
    let f = Lab::new(A9H);
    f.e.as_contract(&f.gate, || f.e.storage().persistent().remove(&Key::State(1)));
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("T11", &f, "Grant(1) presente, State(1) ausente: execute", &f.exec(&[a], 1, &f.payee, 50), Out::Gate("NoState"));
    row("T11", &f, "Grant(1) presente, State(1) ausente: revoke", &f.revoke(1), Out::Gate("NoState"));
    row("T11", &f, "Grant(1) presente, State(1) ausente: issue", &f.issue(1, &f.nova, &f.payee, 200, 1000), Out::Gate("AlreadyIssued"));
    f.e.as_contract(&f.gate, || f.e.storage().persistent().remove(&Key::Grant(2)));
    let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
    row("T11", &f, "State(2) presente, Grant(2) ausente: execute", &f.exec(&[b], 2, &f.payee, 50), Out::Gate("UnknownMandate"));
    row("T11", &f, "State(2) presente, Grant(2) ausente: revoke", &f.revoke(2), Out::Gate("UnknownMandate"));
    row("T11", &f, "State(2) presente, Grant(2) ausente: issue", &f.issue(2, &f.ember, &f.payee, 200, 1000), Out::Gate("StateExists"));
    assert_eq!(f.snap().st(2), State { spent: 0, seq: 0, revoked: false, last_corr: 0 });
    let a = f.agent(&f.nova, 99, 0, &f.payee, 50);
    row("T11", &f, "Grant e State ausentes (id 99)", &f.exec(&[a], 99, &f.payee, 50), Out::Gate("UnknownMandate"));
    assert_eq!(f.issue(3, &f.nova, &f.payee, 200, 1000), Out::Ok);
    let c = f.agent(&f.nova, 3, 0, &f.payee, 50);
    row("T11", &f, "controle: id 3 íntegro", &f.exec(&[c], 3, &f.payee, 50), Out::Ok);
}

// =========================================================== T12
#[test]
fn t12_no_reinitialization_of_existing_state() {
    let f = Lab::new(A9H);
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    assert_eq!(f.exec(&[a], 1, &f.payee, 50), Out::Ok);
    let used = f.snap().st(1);
    row("T12", &f, "reemitir id 1 em uso (mesmos termos)", &f.issue(1, &f.nova, &f.payee, 200, 1000), Out::Gate("AlreadyIssued"));
    row("T12", &f, "reemitir id 1 com termos novos (cap 999)", &f.issue(1, &f.nova, &f.payee, 999, 1000), Out::Gate("AlreadyIssued"));
    assert_eq!(f.revoke(2), Out::Ok);
    row("T12", &f, "reemitir id 2 revogado (revogação terminal)", &f.issue(2, &f.ember, &f.payee, 200, 1000), Out::Gate("AlreadyIssued"));
    assert!(f.snap().st(2).revoked);
    f.e.as_contract(&f.gate, || f.e.storage().persistent().remove(&Key::Grant(1)));
    row("T12", &f, "Grant(1) ausente, State(1) preexistente: issue", &f.issue(1, &f.nova, &f.payee, 200, 1000), Out::Gate("StateExists"));
    assert_eq!(f.snap().st(1), used, "State(1) preservado (spent 50, seq 1)");
    // Arquivamento não é ausência: após o TTL, o id continua ocupado.
    let t = ttl(&f, &Key::State(2));
    f.e.ledger().set_sequence_number(10 + t + 10);
    let m = f.mandate(&f.ember, &f.holder, &f.payee, 200, 10 + t + 5000);
    row("T12", &f, "após o TTL de State(2) (arquivado): issue id 2", &f.issue_m(2, &m, &f.holder), Out::Gate("AlreadyIssued"));
    println!("EVID | T12 | A9-H | State(2) ttl={t}; leitura em L={} -> {:?}", 10 + t + 10, f.g().state(&2));
    assert!(f.g().state(&2).unwrap().revoked);
}

// =========================================================== T13
#[test]
fn t13_revocation_preserved_after_maintenance_or_restoration() {
    let f = Lab::new(A9H);
    assert_eq!(f.revoke(2), Out::Ok);
    row("T13", &f, "revogar de novo (idempotente, terminal)", &f.revoke(2), Out::Ok);
    maintain(&f, 2, 60_000);
    println!("EVID | T13 | A9-H | manutenção: Grant(2) ttl={} State(2) ttl={}", ttl(&f, &Key::Grant(2)), ttl(&f, &Key::State(2)));
    let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
    row("T13", &f, "após manutenção de TTL: execute id 2", &f.exec(&[b], 2, &f.payee, 50), Out::Gate("Revoked"));
    assert!(f.snap().st(2).revoked);
    // Restauração: id 3 revogado sem manutenção, lido depois do TTL.
    assert_eq!(f.issue(3, &f.ember, &f.payee, 200, 1000), Out::Ok);
    assert_eq!(f.revoke(3), Out::Ok);
    let t = ttl(&f, &Key::State(3));
    f.e.ledger().set_sequence_number(10 + t + 10);
    let st = f.g().state(&3);
    println!("EVID | T13 | A9-H | State(3) ttl={t}; leitura em L={} (após o TTL) -> {st:?}", 10 + t + 10);
    assert_eq!(st.map(|s| s.revoked), Some(true), "restauração devolve o valor persistido");
    let b = f.agent(&f.ember, 3, 0, &f.payee, 50);
    row("T13", &f, "após o TTL (restaurado pelo testutils): execute id 3", &f.exec(&[b], 3, &f.payee, 50), Out::Gate("Revoked"));
}

// =========================================================== T14
#[test]
fn t14_mandate_beyond_ttl_horizon() {
    let f = Lab::with_max_ttl(A9H, 10_000);
    let now = f.e.ledger().sequence();
    let max = f.e.as_contract(&f.gate, || f.e.storage().max_ttl());
    let expires = now + 50_000;
    assert_eq!(f.issue(5, &f.nova, &f.other, 300, expires), Out::Ok);
    let (tg, ts) = (ttl(&f, &Key::Grant(5)), ttl(&f, &Key::State(5)));
    println!("EVID | T14 | A9-H | max_ttl={max} expires-now={} TTL_MARGIN={TTL_MARGIN} -> Grant(5) ttl={tg} State(5) ttl={ts} (limitado ao máximo)", expires - now);
    assert_eq!((tg, ts), (max, max));
    assert!(tg < expires - now, "mandato acima do horizonte de TTL");
    // Manutenção antes do fim do TTL (operador/qualquer conta via ExtendFootprintTTLOp).
    let l1 = now + tg - 100;
    f.e.ledger().set_sequence_number(l1);
    let want = f.e.as_contract(&f.gate, || crate::gate::ttl_target(&f.e, expires));
    maintain(&f, 5, want);
    // A allowance do OZ é temporária e limitada a max_ttl: o holder a renova.
    f.e.as_contract(&f.token, || Base::set_allowance(&f.e, &f.holder.id, &f.exec, 400, l1 + 9_000));
    f.e.ledger().set_sequence_number(now + tg + 500); // além do TTL inicial
    let a = f.agent(&f.nova, 5, 0, &f.other, 50);
    row("T14", &f, "após manutenção, além do TTL inicial: execute id 5", &f.exec(&[a], 5, &f.other, 50), Out::Ok);
    // Sem manutenção: entradas arquivadas voltam com o valor persistido (testutils).
    let t2 = ttl(&f, &Key::State(5));
    let l2 = now + tg + 500 + t2 + 10;
    f.e.ledger().set_sequence_number(l2);
    let st = f.g().state(&5);
    println!("EVID | T14 | A9-H | sem manutenção: State(5) ttl={t2}; leitura em L={l2} -> {st:?}");
    assert_eq!(st.map(|s| (s.spent, s.seq)), Some((50, 1)));
    assert!(l2 < expires);
    f.e.as_contract(&f.token, || Base::set_allowance(&f.e, &f.holder.id, &f.exec, 400, l2 + 9_000));
    assert_eq!(f.revoke(5), Out::Ok);
    let a = f.agent(&f.nova, 5, 1, &f.other, 50);
    row("T14", &f, "arquivado e restaurado, revogado: execute id 5", &f.exec(&[a], 5, &f.other, 50), Out::Gate("Revoked"));
}

// =========================================================== T15
#[test]
fn t15_pause_freeze_identity_balance_allowance() {
    let f = Lab::new(A9H);
    let go = |f: &Lab, seq: u32| f.exec(&[f.agent(&f.nova, 1, seq, &f.payee, 50)], 1, &f.payee, 50);
    f.e.as_contract(&f.token, || f.e.storage().instance().set(&PausableStorageKey::Paused, &true));
    row("T15", &f, "token pausado", &go(&f, 0), Out::Token(1000));
    f.e.as_contract(&f.token, || f.e.storage().instance().remove(&PausableStorageKey::Paused));
    f.e.as_contract(&f.token, || RWA::set_address_frozen(&f.e, &f.holder.id, true));
    row("T15", &f, "holder congelado", &go(&f, 0), Out::Token(302));
    f.e.as_contract(&f.token, || RWA::set_address_frozen(&f.e, &f.holder.id, false));
    f.e.as_contract(&f.token, || RWA::set_address_frozen(&f.e, &f.payee, true));
    row("T15", &f, "payee congelado", &go(&f, 0), Out::Token(302));
    f.e.as_contract(&f.token, || RWA::set_address_frozen(&f.e, &f.payee, false));
    f.e.as_contract(&f.token, || RWA::freeze_partial_tokens(&f.e, &f.holder.id, 980));
    row("T15", &f, "congelamento parcial (980 de 1000; livre 20 < 50)", &go(&f, 0), Out::Token(303));
    f.e.as_contract(&f.token, || RWA::unfreeze_partial_tokens(&f.e, &f.holder.id, 980));
    f.e.as_contract(&f.identity, || f.e.storage().instance().remove(&IdKey::Eligible(f.payee.clone())));
    row("T15", &f, "payee sem identidade elegível", &go(&f, 0), Out::Identity(1));
    f.e.as_contract(&f.identity, || f.e.storage().instance().set(&IdKey::Eligible(f.payee.clone()), &true));
    f.e.as_contract(&f.token, || Base::update(&f.e, Some(&f.holder.id), Some(&f.other), 990));
    row("T15", &f, "saldo insuficiente (10 < 50)", &go(&f, 0), Out::Token(303));
    f.e.as_contract(&f.token, || Base::update(&f.e, Some(&f.other), Some(&f.holder.id), 990));
    f.e.as_contract(&f.token, || Base::set_allowance(&f.e, &f.holder.id, &f.exec, 30, 50_000));
    row("T15", &f, "allowance insuficiente (30 < 50)", &go(&f, 0), Out::Token(101));
    f.e.as_contract(&f.token, || Base::set_allowance(&f.e, &f.holder.id, &f.exec, 60, 50_000));
    row("T15", &f, "controle após restaurar: id 1 consome 50 de 60", &go(&f, 0), Out::Ok);
    let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
    row("T15", &f, "allowance compartilhada: id 2 com cap livre, restam 10", &f.exec(&[b], 2, &f.payee, 50), Out::Token(101));
    assert_eq!(f.snap().st(1), State { spent: 50, seq: 1, revoked: false, last_corr: f.snap().st(1).last_corr });
}

// =========================================================== T16
#[test]
fn t16_rollback_with_and_without_prior_context() {
    let f = Lab::new(A9H);
    let wrong = f.agent(&f.ember, 1, 0, &f.payee, 50);
    row("T16", &f, "sem contexto anterior: falha (agente errado)", &f.exec(&[wrong], 1, &f.payee, 50), auth("nova"));
    assert_eq!(f.snap().ctx[0], None);
    // Contexto anterior semeado diretamente (o Executor definitivo não deixa resíduo).
    let seeded = Ctx { id: 2, amount: 50, corr: 42, ledger: f.e.ledger().sequence() };
    f.e.as_contract(&f.gate, || {
        f.e.storage().temporary().set(&Key::Ctx(f.holder.id.clone(), f.payee.clone()), &seeded)
    });
    let wrong = f.agent(&f.ember, 1, 0, &f.payee, 50);
    row("T16", &f, "com contexto anterior (semeado): falha", &f.exec(&[wrong], 1, &f.payee, 50), auth("nova"));
    assert_eq!(f.snap().ctx[0], Some(seeded), "rollback restaura o contexto anterior");
    let ok = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("T16", &f, "controle: execução válida sobrescreve e consome", &f.exec(&[ok], 1, &f.payee, 50), Out::Ok);
    assert_eq!(f.snap().ctx[0], None);
    // Contexto anterior produzido por Executor defeituoso.
    let f = Lab::new(A9H_ADV);
    let (_, n1) = f.residual();
    let wrong = f.agent(&f.ember, 1, 0, &f.payee, 50);
    row("T16", &f, "com resíduo de Executor defeituoso: falha", &f.exec(&[wrong], 1, &f.payee, 50), auth("nova"));
    assert_eq!(f.snap().ctx[0].clone().unwrap().corr, n1);
}

// =========================================================== T17
#[test]
fn t17_fail_closed_without_callback() {
    let f = Lab::new(A9H);
    let noop = f.e.register(NoopCompliance, ());
    f.e.as_contract(&f.token, || RWA::set_compliance(&f.e, &noop));
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("T17", &f, "token sem o Gate como compliance", &f.exec(std::slice::from_ref(&a), 1, &f.payee, 50), Out::Exec("NotConsumed"));
    assert_eq!(f.snap().ctx[0], None, "o stage também foi revertido");
    f.e.as_contract(&f.token, || RWA::set_compliance(&f.e, &f.gate));
    row("T17", &f, "controle: compliance restaurado", &f.exec(&[a], 1, &f.payee, 50), Out::Ok);
}

// =========================================================== G6
#[test]
fn g6_correlation_credential_and_sequence_are_separate() {
    let f = Lab::new(A9H);
    let args = |seq: u32| agent_args(&f.e, &f.token, &f.exec, 1, seq, &f.holder.id, &f.payee, 50);
    let exp = f.e.ledger().sequence() + 400;
    // Nonce de credencial: escolhido pelo agente, consumido pelo host por endereço.
    let e1 = f.nova.sign(&f.e, &f.gate, "transferred", args(0), 7_001, exp);
    let e2 = f.nova.sign(&f.e, &f.gate, "transferred", args(0), 7_002, exp);
    row("G6", &f, "seq 0, nonce de credencial 7001", &f.exec(&[e1], 1, &f.payee, 50), Out::Ok);
    row("G6", &f, "seq 0 de novo, nonce de credencial novo (7002)", &f.exec(&[e2], 1, &f.payee, 50), auth("nova"));
    let reuse = f.nova.sign(&f.e, &f.gate, "transferred", args(1), 7_001, exp);
    row("G6", &f, "seq 1 correto, nonce de credencial já usado (7001)", &f.exec(&[reuse], 1, &f.payee, 50), auth("nova"));
    let c1 = f.snap().st(1).last_corr;
    let e3 = f.nova.sign(&f.e, &f.gate, "transferred", args(1), 7_003, exp);
    row("G6", &f, "seq 1, nonce de credencial novo (7003)", &f.exec(&[e3], 1, &f.payee, 50), Out::Ok);
    let c2 = f.snap().st(1).last_corr;
    assert_ne!(c1, c2);
    println!("EVID | G6 | A9-H | seq: 0->1->2 (mandato); credencial: 7001 e 7003 consumidos, 7002 não; corr: {c1} -> {c2} (Executor, fora da assinatura)");
}

// =========================================================== N-03 / N-04 / G7
fn registers(f: impl FnOnce(&Env)) -> (bool, String) {
    let e = Env::default();
    let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| f(&e)));
    let ev = e.host().get_diagnostic_events().unwrap().0;
    let err = ev
        .iter()
        .map(|x| format!("{x}"))
        .find(|t| t.contains("Error(Contract, #"))
        .map(|t| t[t.find("Error(Contract, #").unwrap()..].split(')').next().unwrap().to_string() + ")")
        .unwrap_or_default();
    (r.is_ok(), err)
}

#[test]
fn n04_authenticated_deterministic_initialization() {
    // Positivo: endereço previsto + construtores; o Executor guarda gate e token.
    let (ok, _) = registers(|e| {
        let issuer = Address::generate(e);
        let token = e.register(Shares, ());
        let (gate, exec) = crate::fixtures::deploy_pair(e, &issuer, &issuer, &token);
        let (g, t): (Address, Address) = e.as_contract(&exec, || {
            let s = e.storage().instance();
            (s.get(&crate::executor::ExKey::Gate).unwrap(), s.get(&crate::executor::ExKey::Token).unwrap())
        });
        assert_eq!((g, t), (gate, token));
    });
    println!("ROW | N-04      | A9-H       | {:<62} | {}", "deploy determinístico: Gate(cfg) -> Executor(gate)", if ok { "Ok" } else { "falhou" });
    assert!(ok);
    // Executor criado num endereço que o Gate não nomeia.
    let (ok, err) = registers(|e| {
        let issuer = Address::generate(e);
        let token = e.register(Shares, ());
        let named = crate::fixtures::predict(e, &issuer, 1);
        let gate = e.register(Gate, (Config { issuer: issuer.clone(), token, executor: named },));
        e.register_at(&crate::fixtures::predict(e, &issuer, 2), Executor, (&gate,));
    });
    println!("ROW | N-04      | A9-H       | {:<62} | rejeitado {err} (WrongWiring)", "Executor fora do endereço da Config");
    assert!(!ok && err == "Error(Contract, #902)");
    // Config inválida no construtor do Gate: as seis coincidências de papéis
    // (F2-02). O endereço do Gate é previsto para poder aparecer na própria Config.
    for (label, pick) in [
        ("Gate com issuer == token", [0u8, 0, 2]),
        ("Gate com issuer == executor", [0, 1, 0]),
        ("Gate com issuer == Gate (F2-02)", [3, 1, 2]),
        ("Gate com token == executor", [0, 1, 1]),
        ("Gate com executor == Gate", [0, 1, 3]),
        ("Gate com token == Gate", [0, 3, 2]),
    ] {
        let (ok, err) = registers(|e| {
            let deployer = Address::generate(e);
            let gate = crate::fixtures::predict(e, &deployer, 0x6a);
            let pool = [Address::generate(e), Address::generate(e), Address::generate(e), gate.clone()];
            let [i, t, x] = pick.map(|k| pool[k as usize].clone());
            e.register_at(&gate, Gate, (Config { issuer: i, token: t, executor: x },));
        });
        println!("ROW | N-04      | A9-H       | {label:<62} | rejeitado {err} (InvalidConfig)");
        assert!(!ok && err == "Error(Contract, #18)", "{label}");
    }
    // Controle: quatro papéis distintos, Gate no endereço previsto, emissão possível.
    let (ok, _) = registers(|e| {
        let deployer = Address::generate(e);
        let gate = crate::fixtures::predict(e, &deployer, 0x6a);
        let (issuer, principal) = (Actor::new(e), Actor::new(e));
        let (token, exec) = (Address::generate(e), Address::generate(e));
        e.register_at(&gate, Gate, (Config { issuer: issuer.id.clone(), token, executor: exec },));
        let m = Mandate { principal: principal.id.clone(), agent: Address::generate(e), payee: Address::generate(e), cap: 1, expires: 100 };
        let g = GateClient::new(e, &gate);
        let args: Vec<Val> = (1u32, m.clone()).into_val(e);
        let exp = e.ledger().sequence() + 100;
        e.set_auths(&[principal.sign(e, &gate, "issue", args.clone(), 1, exp), issuer.sign(e, &gate, "issue", args, 2, exp)]);
        g.issue(&1, &m);
        let who: std::vec::Vec<Address> = e.auths().iter().map(|(a, _)| a.clone()).collect();
        e.set_auths(&[]);
        assert_eq!(g.grant(&1), Some(m));
        assert_eq!(who, [principal.id.clone(), issuer.id.clone()], "issue exigiu titular e emissor");
    });
    println!("ROW | N-04      | A9-H       | {:<62} | {}", "controle: papéis distintos, Gate previsto, issue autorizado", if ok { "Ok" } else { "falhou" });
    assert!(ok);
}

#[test]
fn n03_issue_validation() {
    let f = Lab::new(A9H);
    for (label, m) in [
        ("agente = token (autorizado implicitamente como invoker)", Mandate { agent: f.token.clone(), ..f.mandate(&f.nova, &f.holder, &f.payee, 200, 1000) }),
        ("agente = Executor", Mandate { agent: f.exec.clone(), ..f.mandate(&f.nova, &f.holder, &f.payee, 200, 1000) }),
        ("agente = Gate", Mandate { agent: f.gate.clone(), ..f.mandate(&f.nova, &f.holder, &f.payee, 200, 1000) }),
        ("principal = payee", Mandate { payee: f.holder.id.clone(), ..f.mandate(&f.nova, &f.holder, &f.payee, 200, 1000) }),
        ("cap = 0", f.mandate(&f.nova, &f.holder, &f.payee, 0, 1000)),
        ("expires < agora", f.mandate(&f.nova, &f.holder, &f.payee, 200, 5)),
    ] {
        row("N-03", &f, label, &f.issue_m(7, &m, &f.holder), Out::Gate("InvalidMandate"));
    }
    row("N-03", &f, "controle: mandato válido id 7", &f.issue(7, &f.nova, &f.payee, 200, 1000), Out::Ok);
}

// =========================================================== C-* portadas
#[test]
fn c_positive_values_and_checked_arithmetic() {
    let f = Lab::new(A9H);
    for amt in [0i128, -5] {
        let a = f.agent(&f.nova, 1, 0, &f.payee, amt);
        row("C-POS", &f, &format!("amount={amt}"), &f.exec(&[a], 1, &f.payee, amt), Out::Gate("InvalidAmount"));
    }
    let x = f.agent(&f.nova, 1, 0, &f.payee, 250);
    row("C-POS", &f, "amount acima do cap (cap 200, 250)", &f.exec(&[x], 1, &f.payee, 250), Out::Gate("CapExceeded"));
    f.e.as_contract(&f.gate, || {
        f.e.storage().persistent().set(&Key::State(1), &State { spent: i128::MAX - 10, seq: 0, revoked: false, last_corr: 0 })
    });
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    row("C-POS", &f, "spent+amount estoura i128", &f.exec(&[a], 1, &f.payee, 50), Out::Gate("Overflow"));
    f.e.as_contract(&f.gate, || {
        f.e.storage().persistent().set(&Key::State(2), &State { spent: 0, seq: u32::MAX, revoked: false, last_corr: 0 })
    });
    let b = f.agent(&f.ember, 2, u32::MAX, &f.payee, 50);
    row("C-POS", &f, "seq+1 estoura u32", &f.exec(&[b], 2, &f.payee, 50), Out::Gate("Overflow"));
}

#[test]
fn c_incompatible_pairs_and_amounts() {
    let f = Lab::new(A9H);
    let a = f.agent(&f.nova, 1, 0, &f.other, 50);
    row("C-PAIR", &f, "stage com par != Grant (payee=other)", &f.exec(&[a], 1, &f.other, 50), Out::Gate("PairMismatch"));
    let f = Lab::new(A9H_ADV);
    let a = f.agent(&f.nova, 1, 0, &f.other, 50);
    let out = f.with(&[a], || f.adv().try_x_pair_swap(&1, &f.holder.id, &f.payee, &f.other, &50));
    row("C-PAIR", &f, "prepara (holder,payee), transfere (holder,other)", &out, Out::Gate("NoContext"));
    let a = f.agent(&f.nova, 1, 0, &f.payee, 51);
    let out = f.with(&[a], || f.adv().try_x_amount_swap(&1, &f.holder.id, &f.payee, &50, &51));
    row("C-AMT", &f, "prepara 50, move 51 (agente assinou 51)", &out, Out::Gate("ContextMismatch"));
}

#[test]
fn c_direct_calls_and_temporary_context_ttl() {
    let f = Lab::new(A9H);
    let out = f.with(&[], || f.g().try_stage(&1, &f.holder.id, &f.payee, &50, &7));
    row("C-DIRECT", &f, "terceiro chama Gate.stage", &out, auth("executor"));
    let snap = |a: &Address| AccountSnapshot { address: a.clone(), balance: 0, frozen: 0 };
    let out = f.with(&[], || {
        f.g().try_transferred(&snap(&f.holder.id), &snap(&f.payee), &1, &TransferKind::Delegated(f.exec.clone()), &f.token)
    });
    row("C-DIRECT", &f, "terceiro chama Gate.transferred", &out, auth("token"));
    let f = Lab::new(A9H_ADV);
    f.residual();
    let ct = f.e.as_contract(&f.gate, || {
        f.e.storage().temporary().get_ttl(&Key::Ctx(f.holder.id.clone(), f.payee.clone()))
    });
    f.e.ledger().set_sequence_number(10 + ct + 1);
    println!("EVID | C-TTL | A9-H/adv | Ctx ttl={ct} (mínimo temporário do testutils); após o TTL -> {:?}", f.snap().ctx[0]);
    assert_eq!(f.snap().ctx[0], None);
}
