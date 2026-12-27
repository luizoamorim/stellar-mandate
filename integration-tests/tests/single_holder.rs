//! TASK-005, scenario S5: ONE holder, total_supply = 1000 MDA, allowance 400
//! to the Executor, cap 200 per mandate (Nova id 1, Ember id 2). Native and
//! Wasm (`<name>::native|wasm`).
//!
//! R1-01: every event comes from the CONFIRMED stream recorded since the
//! deployment (`Demo::feed`, bootstrap included), with one unique monotonic
//! order; nothing is synthesized. The test requires 3 issued, 4 executed and
//! 1 revoked in that stream, no event in each negative, and reconciles Grant,
//! State, expires, sequence, revocation, balances, supply and allowance. The
//! summary line is derived from the values read.
use integration_tests::{both, harness::*};
use mandate_interfaces::*;

const V: u32 = EVENT_SCHEMA_V;

/// Runs one call and returns the Gate events it confirmed (from the feed).
fn step(d: &Demo, id: &str, case: &str, out: Out, expect: Out) -> Vec<GateEvent> {
    row(id, d, case, &out, expect);
    d.gate_events()
}

both!(s5_single_holder_1000_mda_allowance_400_cap_200, |k: Kind| {
    let d = Demo::deploy(k, Opts { single_holder: true, ..Opts::default() });
    // ---- bootstrap, from the real stream
    let s = d.snap();
    assert_eq!((s.supply, s.bal, s.allow[0], s.allow[1]), (1000, [1000, 0, 0, 0], 400, 0), "um único titular com todo o supply");
    assert!(!s.eligible[1], "holder2 não participa");
    let (g1, g2) = (d.g().grant(&1).unwrap(), d.g().grant(&2).unwrap());
    assert_eq!((g1.cap, g2.cap, g1.principal == g2.principal, g1.agent != g2.agent), (200, 200, true, true));
    let t = d.t();
    assert_eq!((t.symbol(), t.decimals()), (soroban_sdk::String::from_str(&d.e, "MDA"), 0));
    let boot: Vec<GateEvent> = d.feed.borrow().iter().filter(|r| r.contract == sc_address(&d.gate)).map(|r| r.gate().unwrap()).collect();
    assert_eq!(
        boot,
        vec![GateEvent::Issued { id: 1, v: V, expires: g1.expires }, GateEvent::Issued { id: 2, v: V, expires: g2.expires }],
        "as duas emissões reais do bootstrap"
    );
    row("S5-01", &d, "titular único: supply 1000 MDA, allowance 400, cap 200 por mandato; 2 emissões reais", &Out::Ok, Out::Ok);

    // ---- executions and the two limits
    for (who, id, seq, amt) in [(&d.nova, 1u32, 0u32, 120i128), (&d.ember, 2, 0, 150), (&d.nova, 1, 1, 80)] {
        let a = d.agent(who, id, seq, &d.payee, amt);
        let ev = step(&d, "S5-02", &format!("id {id} seq {seq}: move {amt}"), d.exec(&[a], id, &d.payee, amt), Out::Ok);
        assert_eq!(ev, vec![GateEvent::Executed { id, v: V, seq_after: seq + 1, amount: amt }]);
    }
    assert_eq!((d.snap().st(1).spent, d.snap().allow[0]), (200, 50));
    let n = d.feed_len();
    let over = d.agent(&d.nova, 1, 2, &d.payee, 1);
    let ev = step(&d, "S5-03", "Nova +1 acima do cap acumulado (allowance restante 50)", d.exec(&[over], 1, &d.payee, 1), Out::Gate(GateError::CapExceeded));
    assert!(ev.is_empty() && d.feed_len() == n, "negativa do cap: nenhum evento confirmado");
    let a = d.agent(&d.ember, 2, 1, &d.payee, 50);
    let ev = step(&d, "S5-02", "id 2 seq 1: move 50 (esgota cap e allowance)", d.exec(&[a], 2, &d.payee, 50), Out::Ok);
    assert_eq!(ev, vec![GateEvent::Executed { id: 2, v: V, seq_after: 2, amount: 50 }]);
    let ev = step(&d, "S5-01", "id 3 (Nova, cap 200) emitido", d.issue(3, &d.nova, &d.payee, CAP, EXPIRES), Out::Ok);
    assert_eq!(ev, vec![GateEvent::Issued { id: 3, v: V, expires: EXPIRES }]);
    let n = d.feed_len();
    let third = d.agent(&d.nova, 3, 0, &d.payee, 10);
    let ev = step(&d, "S5-03", "terceiro mandato com cap livre: allowance 400 esgotada", d.exec(&[third], 3, &d.payee, 10), Out::Token(101));
    assert!(ev.is_empty() && d.feed_len() == n, "negativa da allowance: nenhum evento confirmado");

    // ---- revocation, distinguished from lack of capacity
    let ev = step(&d, "S5-04", "titular revoga o id 2", d.revoke(2, &d.holder), Out::Ok);
    assert_eq!(ev, vec![GateEvent::Revoked { id: 2, v: V, seq: 2 }]);
    let ev = step(&d, "S5-04", "titular repõe allowance de 30 ao Executor", d.approve(&d.holder, &d.exec, 30, d.allow_until()), Out::Ok);
    assert!(ev.is_empty());
    let n = d.feed_len();
    let e1 = d.agent(&d.ember, 2, 2, &d.payee, 10);
    let ev = step(&d, "S5-06", "com allowance: id 2 revogado -> Revoked (não falta de capacidade)", d.exec(&[e1], 2, &d.payee, 10), Out::Gate(GateError::Revoked));
    assert!(ev.is_empty() && d.feed_len() == n);
    let n1 = d.agent(&d.nova, 1, 2, &d.payee, 10);
    let ev = step(&d, "S5-06", "com allowance: id 1 no cap -> CapExceeded", d.exec(&[n1], 1, &d.payee, 10), Out::Gate(GateError::CapExceeded));
    assert!(ev.is_empty() && d.feed_len() == n);

    // ---- reconciliation from the real stream, read values only
    let feed = d.feed.borrow().clone();
    let mut idx = Indexer::new(d.network_id(), &d.gate);
    idx.sync(&feed, 2).unwrap();
    let orders: Vec<Cursor> = feed.iter().map(|r| r.cursor).collect();
    assert!(orders.windows(2).all(|w| w[0] < w[1]), "ordem monotônica única no fluxo");
    let (issued, executed, revoked) = (idx.count("mandate_issued"), idx.count("mandate_executed"), idx.count("mandate_revoked"));
    assert_eq!((issued, executed, revoked, idx.rejected.len()), (3, 4, 1, 0), "3 emissões, 4 execuções, 1 revogação, todas reais");
    let s = d.snap();
    for id in [1, 2, 3] {
        idx.reconcile(id, &d.g().grant(&id).unwrap(), &s.st(id)).unwrap_or_else(|e| panic!("{e}"));
    }
    let moved: i128 = idx.rows.iter().filter_map(|r| if let GateEvent::Executed { amount, .. } = r.event { Some(amount) } else { None }).sum();
    let supply0 = 1000;
    assert_eq!((moved, s.bal[2], supply0 - s.bal[0], s.supply), (400, 400, 400, supply0), "executado = crédito = débito; supply constante");
    assert_eq!(s.allow[0], 30, "allowance reposta, intocada pelas duas negativas");
    println!(
        "JOURNEY | S5 | {:<14} | titular={} destinatário={} allowance={} supply={} spent={}/{}/{} seq={}/{}/{} revogado={:?} expires={}/{}/{} eventos: issued={issued} executed={executed} revoked={revoked} (soma executada {moved})",
        d.label(),
        s.bal[0],
        s.bal[2],
        s.allow[0],
        s.supply,
        s.st(1).spent,
        s.st(2).spent,
        s.st(3).spent,
        s.st(1).seq,
        s.st(2).seq,
        s.st(3).seq,
        [1, 2, 3].iter().filter(|i| s.st(**i).revoked).collect::<Vec<_>>(),
        d.g().grant(&1).unwrap().expires,
        d.g().grant(&2).unwrap().expires,
        d.g().grant(&3).unwrap().expires
    );
    row("S5-05", &d, "reconciliação do fluxo real: Grant, State, saldos, supply e allowance", &Out::Ok, Out::Ok);
});
