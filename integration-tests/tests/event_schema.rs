//! TASK-005 R1-03: the consumer accepts ONLY schema v = 1 from the expected
//! Gate, with exact topics, keys and types, and rejects inconsistent
//! histories. The base events are REAL ones (confirmed stream of a deployment,
//! native and Wasm); the incompatible ones are those real events with one
//! field changed. The history checks use `reconcile_history` directly.
use integration_tests::{both, harness::*};
use mandate_interfaces::*;
use soroban_sdk::{
    testutils::Address as _,
    xdr::{Int128Parts, ScMap, ScMapEntry, ScSymbol, ScVal},
    Address,
};

const V: u32 = EVENT_SCHEMA_V;

fn symbol(s: &str) -> ScVal {
    ScVal::Symbol(ScSymbol(s.try_into().unwrap()))
}
fn set_field(r: &mut RawEvent, key: &str, val: Option<ScVal>) {
    let ScVal::Map(Some(m)) = &r.data else { panic!() };
    let mut v: Vec<ScMapEntry> = m.to_vec();
    v.retain(|e| e.key != symbol(key));
    if let Some(val) = val {
        v.push(ScMapEntry { key: symbol(key), val });
        v.sort_by(|a, b| a.key.cmp(&b.key));
    }
    r.data = ScVal::Map(Some(ScMap(v.try_into().unwrap())));
}

both!(sch01_real_events_strict_schema, |k: Kind| {
    let d = Demo::new(k);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    assert_eq!(d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    assert_eq!(d.revoke(2, &d.holder), Out::Ok);
    let gate = sc_address(&d.gate);
    let real: Vec<RawEvent> = d.feed.borrow().iter().filter(|r| r.contract == gate).cloned().collect();
    let by = |n: &str| real.iter().find(|r| r.name == n).cloned().unwrap();
    // The real events decode, with v = 1, from the exact Gate, as Contract events.
    for r in &real {
        assert!(r.gate().is_ok(), "{r:?}");
        assert_eq!(r.type_, soroban_sdk::xdr::ContractEventType::Contract);
    }
    assert_eq!(real.len(), 4, "2 issued (bootstrap) + 1 executed + 1 revoked");
    let base = by("mandate_executed");
    let mut cases: Vec<(&str, RawEvent)> = Vec::new();
    let mut r = base.clone();
    set_field(&mut r, "v", Some(ScVal::U32(2)));
    cases.push(("v = 2 (versão não suportada)", r));
    let mut r = base.clone();
    set_field(&mut r, "v", Some(ScVal::U64(1)));
    cases.push(("v com tipo U64", r));
    let mut r = base.clone();
    set_field(&mut r, "amount", None);
    cases.push(("campo amount ausente", r));
    let mut r = base.clone();
    set_field(&mut r, "corr", Some(ScVal::U64(7)));
    cases.push(("campo extra (corr)", r));
    let mut r = base.clone();
    set_field(&mut r, "amount", Some(ScVal::U32(50)));
    cases.push(("amount com tipo U32", r));
    let mut r = base.clone();
    set_field(&mut r, "seq_after", Some(ScVal::I128(Int128Parts { hi: 0, lo: 1 })));
    cases.push(("seq_after com tipo I128", r));
    let mut r = base.clone();
    r.topics.push(ScVal::U32(0));
    cases.push(("três tópicos", r));
    let mut r = base.clone();
    r.topics[1] = ScVal::U64(1);
    cases.push(("id com tipo U64", r));
    let mut r = base.clone();
    r.topics[0] = symbol("mandate_moved");
    cases.push(("nome de evento desconhecido", r));
    let mut r = by("mandate_issued");
    r.data = ScVal::U32(1000);
    cases.push(("dados que não são map", r));
    let mut r = by("mandate_revoked");
    set_field(&mut r, "seq", None);
    set_field(&mut r, "expires", Some(ScVal::U32(1000)));
    cases.push(("revoked com as chaves de issued", r));
    for (label, ev) in &cases {
        let err = ev.gate().expect_err(label);
        let mut idx = Indexer::new(d.network_id(), &d.gate);
        idx.ingest(std::slice::from_ref(ev)).unwrap();
        assert_eq!((idx.rows.len(), idx.rejected.len()), (0, 1), "{label}");
        println!("EVID | SCH-01    | {:<14} | {label}: rejeitado ({err})", d.label());
    }
    row("SCH-01", &d, &format!("{} variantes incompatíveis de eventos reais: todas rejeitadas", cases.len()), &Out::Ok, Out::Ok);
    // Emitter: the same real bytes from another contract or network are not indexed.
    let mut foreign = base.clone();
    foreign.contract = sc_address(&Address::generate(&d.e));
    let mut other_net = base.clone();
    other_net.network = [7u8; 32];
    let mut idx = Indexer::new(d.network_id(), &d.gate);
    idx.ingest(&[foreign, other_net]).unwrap();
    assert_eq!((idx.rows.len(), idx.rejected.len(), idx.ignored), (0, 0, 2));
    row("SCH-02", &d, "mesmo evento vindo de outro contrato ou de outra rede: ignorado", &Out::Ok, Out::Ok);
});

fn grant(e: &soroban_sdk::Env, expires: u32) -> Mandate {
    let a = Address::generate(e);
    Mandate { principal: a.clone(), agent: a.clone(), payee: a, cap: 200, expires }
}

#[test]
fn sch03_inconsistent_histories_rejected() {
    let e = soroban_sdk::Env::default();
    let g = grant(&e, 1000);
    let st = |seq, spent, revoked| State { spent, seq, revoked, last_corr: 0 };
    let iss = GateEvent::Issued { id: 1, v: V, expires: 1000 };
    let ex = |s, a| GateEvent::Executed { id: 1, v: V, seq_after: s, amount: a };
    let rv = |s| GateEvent::Revoked { id: 1, v: V, seq: s };
    // Control: a consistent history passes.
    reconcile_history(&[iss.clone(), ex(1, 50), ex(2, 30), rv(2)], 1, &g, &st(2, 80, true)).unwrap();
    let bad: Vec<(&str, Vec<GateEvent>, State, Mandate)> = vec![
        ("sem mandate_issued", vec![ex(1, 50)], st(1, 50, false), g.clone()),
        ("expires diferente do Grant", vec![GateEvent::Issued { id: 1, v: V, expires: 999 }], st(0, 0, false), g.clone()),
        ("dois mandate_issued", vec![iss.clone(), iss.clone()], st(0, 0, false), g.clone()),
        ("lacuna na sequência (1, 3)", vec![iss.clone(), ex(1, 50), ex(3, 50)], st(3, 100, false), g.clone()),
        ("sequência repetida (duplicata)", vec![iss.clone(), ex(1, 50), ex(1, 50)], st(1, 50, false), g.clone()),
        ("sequência incompleta (State.seq = 3)", vec![iss.clone(), ex(1, 50), ex(2, 50)], st(3, 150, false), g.clone()),
        ("soma diferente de spent", vec![iss.clone(), ex(1, 50)], st(1, 60, false), g.clone()),
        ("execução após revogação terminal", vec![iss.clone(), ex(1, 50), rv(1), ex(2, 50)], st(2, 100, true), g.clone()),
        ("revogação com seq errada", vec![iss.clone(), ex(1, 50), rv(0)], st(1, 50, true), g.clone()),
        ("revogação ausente com State.revoked", vec![iss.clone(), ex(1, 50)], st(1, 50, true), g.clone()),
        ("revogação sem State.revoked", vec![iss.clone(), rv(0)], st(0, 0, false), g.clone()),
        ("duas revogações", vec![iss.clone(), rv(0), rv(0)], st(0, 0, true), g.clone()),
    ];
    for (label, h, s, gr) in &bad {
        let err = reconcile_history(h, 1, gr, s).expect_err(label);
        println!("EVID | SCH-03    | -              | {label}: rejeitado ({err})");
    }
    println!("ROW | SCH-03    | -              | {:<66} | Ok", format!("{} históricos inconsistentes rejeitados; controle consistente aceito", bad.len()));
}
