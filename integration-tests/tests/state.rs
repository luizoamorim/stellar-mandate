//! TASK-004-PLAN §12: ST-01–11. Native and Wasm (`<name>::native|wasm`).
//! ST-07 and ST-08 are labelled ARTIFICIAL: the public API cannot reach those
//! states, so they are prepared with `as_contract` storage writes on the Gate.
use integration_tests::{both, harness::*};
use mandate_gate::Key;
use mandate_interfaces::*;
use soroban_sdk::testutils::Ledger;

// ------------------------------------------------------------ ST-01–05
both!(st01_05_amount_cap_expiry_revocation, |k: Kind| {
    let d = Demo::new(k);
    for amt in [0i128, -5] {
        let a = d.agent(&d.nova, 1, 0, &d.payee, amt);
        row("ST-01", &d, &format!("valor não positivo ({amt})"), &d.exec(&[a], 1, &d.payee, amt), Out::Gate(GateError::InvalidAmount));
    }
    let a = d.agent(&d.nova, 1, 0, &d.payee, 201);
    row("ST-02", &d, "cap excedido (201 > 200)", &d.exec(&[a], 1, &d.payee, 201), Out::Gate(GateError::CapExceeded));
    let a = d.agent(&d.nova, 1, 0, &d.payee, CAP);
    row("ST-03", &d, "cap exato (200 = 200)", &d.exec(&[a], 1, &d.payee, CAP), Out::Ok);
    let a = d.agent(&d.nova, 1, 1, &d.payee, 1);
    row("ST-03", &d, "após o cap exato, +1", &d.exec(&[a], 1, &d.payee, 1), Out::Gate(GateError::CapExceeded));
    let seq = d.e.ledger().sequence();
    assert_eq!(d.issue(3, &d.nova, &d.payee, CAP, seq + 5), Out::Ok);
    let a = d.agent(&d.nova, 3, 0, &d.payee, 10);
    d.e.ledger().set_sequence_number(seq + 5);
    row("ST-04", &d, "no último ledger de validade (expires = L)", &d.exec(&[a], 3, &d.payee, 10), Out::Ok);
    let a = d.agent(&d.nova, 3, 1, &d.payee, 10);
    d.e.ledger().set_sequence_number(seq + 6);
    row("ST-04", &d, "mandato vencido (L = expires + 1)", &d.exec(&[a], 3, &d.payee, 10), Out::Gate(GateError::Expired));
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    assert_eq!(d.revoke(2, &d.holder), Out::Ok);
    row("ST-05", &d, "mandato revogado (entrada válida)", &d.exec(&[b], 2, &d.payee, 50), Out::Gate(GateError::Revoked));
    row("ST-05", &d, "revogação repetida (idempotente, terminal)", &d.revoke(2, &d.holder), Out::Ok);
    assert!(d.snap().st(2).revoked);
});

// ------------------------------------------------------------ ST-06–08
both!(st06_08_absent_records_and_overflow, |k: Kind| {
    let d = Demo::new(k);
    let a = d.agent(&d.nova, 99, 0, &d.payee, 50);
    row("ST-06", &d, "Grant ausente (id 99)", &d.exec(&[a], 99, &d.payee, 50), Out::Gate(GateError::UnknownMandate));
    row("ST-06", &d, "revoke de Grant ausente (id 99)", &d.revoke(99, &d.holder), Out::Gate(GateError::UnknownMandate));
    // ARTIFICIAL: State(1) removed directly from the Gate storage.
    d.e.as_contract(&d.gate, || d.e.storage().persistent().remove(&Key::State(1)));
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("ST-07", &d, "ARTIFICIAL: Grant presente, State ausente", &d.exec(&[a], 1, &d.payee, 50), Out::Gate(GateError::NoState));
    let m = d.mandate(&d.nova, &d.holder, &d.payee, CAP, EXPIRES);
    row("ST-07", &d, "ARTIFICIAL: reemissão sobre Grant presente e State ausente", &d.issue_by(1, &m, Some(&d.holder), Some(&d.issuer)), Out::Gate(GateError::AlreadyIssued));
    // ARTIFICIAL: extreme values written directly.
    d.e.as_contract(&d.gate, || {
        d.e.storage().persistent().set(&Key::State(2), &State { spent: i128::MAX - 10, seq: 0, revoked: false, last_corr: 0 })
    });
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    row("ST-08", &d, "ARTIFICIAL: spent + amount estoura i128", &d.exec(&[b], 2, &d.payee, 50), Out::Gate(GateError::Overflow));
    d.e.as_contract(&d.gate, || {
        d.e.storage().persistent().set(&Key::State(2), &State { spent: 0, seq: u32::MAX, revoked: false, last_corr: 0 })
    });
    let b = d.agent(&d.ember, 2, u32::MAX, &d.payee, 50);
    row("ST-08", &d, "ARTIFICIAL: seq + 1 estoura u32", &d.exec(&[b], 2, &d.payee, 50), Out::Gate(GateError::Overflow));
});

// ------------------------------------------------------------ ST-09–11
both!(st09_11_isolation_shared_allowance_restoration, |k: Kind| {
    let d = Demo::new(k);
    assert_eq!(d.revoke(2, &d.holder), Out::Ok);
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    row("ST-09", &d, "revogação individual: Ember rejeitada", &d.exec(&[b], 2, &d.payee, 50), Out::Gate(GateError::Revoked));
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("ST-09", &d, "revogação individual: Nova continua", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    let s = d.snap();
    assert_eq!((s.allow[0], s.st(1).spent, s.st(2).spent, s.st(2).revoked), (350, 50, 0, true), "allowance e State(1) preservados");
    // Shared economic limit: one allowance (holder, Executor) for both mandates.
    let d = Demo::new(k);
    let until = d.allow_until();
    assert_eq!(d.approve(&d.holder, &d.exec, 60, until), Out::Ok);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("ST-10", &d, "allowance 60: Nova consome 50", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    row("ST-10", &d, "allowance esgotada afeta o outro mandato (Ember, cap livre)", &d.exec(&[b], 2, &d.payee, 50), Out::Token(101));
    // Restoration (LOCAL: testutils auto-restores archived persistent entries).
    let d = Demo::new(k);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    assert_eq!(d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    assert_eq!(d.revoke(2, &d.holder), Out::Ok);
    let before = d.snap();
    let ttl = d.e.as_contract(&d.gate, || {
        use soroban_sdk::testutils::storage::Persistent as _;
        d.e.storage().persistent().get_ttl(&Key::State(1))
    });
    let seq = d.e.ledger().sequence();
    d.e.ledger().set_sequence_number(seq + ttl + 1);
    let after = d.snap();
    println!(
        "EVID | ST-11     | {:<14} | State ttl={ttl}; leitura em L={} (após o TTL): State(1)={:?} State(2).revoked={}",
        d.label(),
        seq + ttl + 1,
        after.st(1),
        after.st(2).revoked
    );
    assert_eq!((after.st(1), after.st(2), &after.grants), (before.st(1), before.st(2), &before.grants), "histórico preservado");
    row("ST-11", &d, "LOCAL: após o TTL, spent, seq e revoked preservados (restauração testutils)", &Out::Ok, Out::Ok);
});
