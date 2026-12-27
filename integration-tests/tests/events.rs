//! TASK-005: Gate events (`mandate_issued`, `mandate_revoked`,
//! `mandate_executed`), native and Wasm (`<name>::native|wasm`).
//! Acceptance (TASK-004 review §7): emitter, type, topics, serialization,
//! order relative to the token Transfer, exactly one event per confirmed
//! transition and none on negatives, repeated revocations, reverted attempts
//! or reverted sub-calls; a single confirmed event on retry; two agents;
//! filters by id; reconciliation with State; pagination and deduplication.
use integration_tests::{
    adversary::{Caller, CallerClient},
    both,
    harness::*,
};
use mandate_interfaces::*;
use soroban_sdk::{testutils::Address as _, xdr, IntoVal};

fn ev(id: &str, d: &Demo, case: &str, got: &[GateEvent], want: &[GateEvent]) {
    let shown: Vec<String> = got.iter().map(|e| format!("{e:?}")).collect();
    println!("EVENT | {id:<6} | {:<14} | {case:<60} | [{}]", d.label(), shown.join(", "));
    assert_eq!(got, want, "{id} {} {case}", d.label());
}
const V: u32 = EVENT_SCHEMA_V;

// ------------------------------------------------------------ EV-01 issue
both!(ev01_issue_emits_once, |k: Kind| {
    let d = Demo::new(k);
    let m = d.mandate(&d.nova, &d.holder, &d.payee, CAP, 2000);
    row("EV-01", &d, "issue sem emissor (negativa)", &d.issue_by(3, &m, Some(&d.holder), None), auth("issuer"));
    ev("EV-01", &d, "negativa: nenhum evento confirmado", &d.gate_events(), &[]);
    row("EV-01", &d, "issue válido do id 3", &d.issue_by(3, &m, Some(&d.holder), Some(&d.issuer)), Out::Ok);
    ev("EV-01", &d, "um mandate_issued {v, expires}", &d.gate_events(), &[GateEvent::Issued { id: 3, v: V, expires: 2000 }]);
    let raw: Vec<RawEvent> = d.raw_events().into_iter().filter(|r| r.emitter == "gate").collect();
    assert_eq!(raw.len(), 1);
    assert_eq!((raw[0].topics.len(), raw[0].keys()), (2, vec!["expires".to_string(), "v".to_string()]));
    assert!(!raw[0].has_address(), "sem endereços no evento");
    row("EV-01", &d, "reemissão do id 3 (AlreadyIssued)", &d.issue_by(3, &m, Some(&d.holder), Some(&d.issuer)), Out::Gate(GateError::AlreadyIssued));
    ev("EV-01", &d, "reemissão rejeitada: nenhum evento", &d.gate_events(), &[]);
});

// ------------------------------------------------------------ EV-02 revoke
both!(ev02_revoke_only_on_transition, |k: Kind| {
    let d = Demo::new(k);
    let a = d.agent(&d.ember, 2, 0, &d.payee, 50);
    assert_eq!(d.exec(&[a], 2, &d.payee, 50), Out::Ok);
    row("EV-02", &d, "terceiro (emissor) tenta revogar", &d.revoke(2, &d.issuer), auth("holder"));
    ev("EV-02", &d, "negativa: nenhum evento", &d.gate_events(), &[]);
    row("EV-02", &d, "titular revoga o id 2 (seq 1)", &d.revoke(2, &d.holder), Out::Ok);
    ev("EV-02", &d, "um mandate_revoked {v, seq}", &d.gate_events(), &[GateEvent::Revoked { id: 2, v: V, seq: 1 }]);
    row("EV-02", &d, "revogação repetida (idempotente)", &d.revoke(2, &d.holder), Out::Ok);
    ev("EV-02", &d, "revogação repetida: nenhum evento", &d.gate_events(), &[]);
    row("EV-02", &d, "revoke de id ausente", &d.revoke(99, &d.holder), Out::Gate(GateError::UnknownMandate));
    ev("EV-02", &d, "negativa: nenhum evento", &d.gate_events(), &[]);
});

// ------------------------------------------------------------ EV-03 execute, order, negatives
both!(ev03_execute_emits_once_before_transfer, |k: Kind| {
    let d = Demo::new(k);
    let wrong = d.agent(&d.ember, 1, 0, &d.payee, 50);
    for (case, out, entries, amount) in [
        ("agente incorreto", auth("nova"), vec![wrong], 50i128),
        ("sem autorização do agente", auth("nova"), vec![], 50),
    ] {
        row("EV-03", &d, case, &d.exec(&entries, 1, &d.payee, amount), out);
        ev("EV-03", &d, &format!("{case}: nenhum evento confirmado"), &d.gate_events(), &[]);
    }
    let over = d.agent(&d.nova, 1, 0, &d.payee, 201);
    row("EV-03", &d, "acima do cap", &d.exec(&[over], 1, &d.payee, 201), Out::Gate(GateError::CapExceeded));
    ev("EV-03", &d, "acima do cap: nenhum evento", &d.gate_events(), &[]);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("EV-03", &d, "execute válido (Nova, id 1, 50)", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    ev("EV-03", &d, "um mandate_executed {v, seq_after, amount}", &d.gate_events(), &[GateEvent::Executed { id: 1, v: V, seq_after: 1, amount: 50 }]);
    let order: Vec<(String, String)> = d.raw_events().into_iter().map(|r| (r.emitter, r.name)).collect();
    println!("EVID | EV-03     | {:<14} | ordem confirmada: {order:?}", d.label());
    let gi = order.iter().position(|(e, n)| e == "gate" && n == "mandate_executed").unwrap();
    let ti = order.iter().position(|(e, n)| e == "token" && n == "transfer").expect("Transfer do token");
    assert!(gi < ti, "mandate_executed antes de Transfer (hook roda antes do evento do token)");
    assert_eq!(order.iter().filter(|(e, _)| e == "gate").count(), 1);
    // R1-03: type and emitter checked on the Gate event itself (exact address).
    let raw: Vec<RawEvent> = d.raw_events().into_iter().filter(|r| r.contract == sc_address(&d.gate)).collect();
    assert_eq!(raw.len(), 1);
    assert_eq!(raw[0].type_, xdr::ContractEventType::Contract);
    assert!(!raw[0].has_address());
});

// ------------------------------------------------------------ EV-04/05 reverted invocation and sub-call
both!(ev04_05_reverted_attempts_confirm_nothing, |k: Kind| {
    let d = Demo::new(k);
    let c1 = d.e.register(Caller, ());
    let c2 = d.e.register(Caller, ());
    d.name("caller1", &c1);
    d.name("caller2", &c2);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let cl = CallerClient::new(&d.e, &c1);
    let out = d.with(std::slice::from_ref(&a), || cl.try_run_then_fail(&d.exec, &1, &d.holder.id, &d.payee, &50));
    row("EV-04", &d, "SP-8a: execute conclui, raiz falha depois", &out, Out::Caller(777));
    ev("EV-04", &d, "SP-8a: nenhum evento confirmado", &d.gate_events(), &[]);
    assert!(d.failed_events.get() >= 1, "o evento existiu na chamada falha e não foi confirmado");
    println!("EVID | EV-04     | {:<14} | eventos de contrato em chamadas falhas (não confirmados): {}", d.label(), d.failed_events.get());
    row("EV-04", &d, "retry com a MESMA entrada", &d.exec(std::slice::from_ref(&a), 1, &d.payee, 50), Out::Ok);
    ev("EV-04", &d, "retry: exatamente um evento", &d.gate_events(), &[GateEvent::Executed { id: 1, v: V, seq_after: 1, amount: 50 }]);
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    // R1-03 note: the root returns a value; it must be exactly `false`.
    let returned = std::cell::Cell::new(None);
    let out = d.with(std::slice::from_ref(&b), || {
        let r = CallerClient::new(&d.e, &c1).try_nested(&c2, &d.exec, &2, &d.holder.id, &d.payee, &50);
        if let Ok(Ok(v)) = &r {
            returned.set(Some(*v));
        }
        r
    });
    assert_eq!(returned.get(), Some(false), "a raiz confirma explicitamente Ok(false)");
    row("EV-05", &d, "SP-8b: sub-chamada falha, raiz confirma Ok(false)", &out, Out::Ok);
    ev("EV-05", &d, "SP-8b: nenhum evento do Gate confirmado", &d.gate_events(), &[]);
    assert!(d.failed_events.get() >= 1);
    assert_eq!(d.snap().st(2).seq, 0, "a sub-chamada revertida não consumiu a sequência");
    row("EV-05", &d, "retry com a MESMA entrada", &d.exec(&[b], 2, &d.payee, 50), Out::Ok);
    ev("EV-05", &d, "retry: exatamente um evento", &d.gate_events(), &[GateEvent::Executed { id: 2, v: V, seq_after: 1, amount: 50 }]);
});

// ------------------------------------------------------------ EV-06 two agents, real stream, reconciliation
both!(ev06_two_agents_index_reconcile, |k: Kind| {
    let d = Demo::deploy(k, Opts { bootstrap: false, ..Opts::default() });
    for a in [&d.holder.id, &d.payee] {
        assert_eq!(d.set_eligible(&d.issuer, a, true), Out::Ok);
    }
    assert_eq!(d.mint(&d.issuer, &d.holder.id, SUPPLY), Out::Ok);
    assert_eq!(d.approve(&d.holder, &d.exec, ALLOWANCE, d.allow_until()), Out::Ok);
    assert_eq!(d.issue(1, &d.nova, &d.payee, CAP, EXPIRES), Out::Ok);
    assert_eq!(d.issue(2, &d.ember, &d.payee, CAP, EXPIRES), Out::Ok);
    for (who, id, seq, amt) in [(&d.nova, 1u32, 0u32, 50i128), (&d.ember, 2, 0, 30), (&d.nova, 1, 1, 20), (&d.ember, 2, 1, 70)] {
        let a = d.agent(who, id, seq, &d.payee, amt);
        assert_eq!(d.exec(&[a], id, &d.payee, amt), Out::Ok);
    }
    assert_eq!(d.revoke(2, &d.holder), Out::Ok);
    // Everything comes from the confirmed stream (all contracts), paged.
    let feed = d.feed.borrow().clone();
    let mut idx = Indexer::new(d.network_id(), &d.gate);
    idx.sync(&feed, 4).unwrap();
    assert_eq!((idx.count("mandate_issued"), idx.count("mandate_executed"), idx.count("mandate_revoked"), idx.rejected.len()), (2, 4, 1, 0));
    assert!(idx.ignored > 0, "eventos do token e da identidade ignorados pelo filtro de contrato");
    let s = d.snap();
    for id in [1, 2] {
        idx.reconcile(id, &d.g().grant(&id).unwrap(), &s.st(id)).unwrap_or_else(|e| panic!("{e}"));
    }
    let total: i128 = idx.rows.iter().filter_map(|r| if let GateEvent::Executed { amount, .. } = r.event { Some(amount) } else { None }).sum();
    assert_eq!((total, s.bal[2], ALLOWANCE - s.allow[0], SUPPLY - s.bal[0]), (170, 170, 170, 170));
    println!(
        "EVID | EV-06     | {:<14} | fluxo confirmado: {} eventos de todos os contratos, {} do Gate indexados, {} ignorados; id1 {:?}; id2 {:?}",
        d.label(),
        feed.len(),
        idx.rows.len(),
        idx.ignored,
        idx.by_id(1),
        idx.by_id(2)
    );
    row("EV-06", &d, "duas ordens de agentes distintos: filtro por id, reconciliação com Grant e State", &Out::Ok, Out::Ok);
});

// ------------------------------------------------------------ EV-07 several Gate events in one transaction, page splits
both!(ev07_multiple_events_per_tx_and_page_splits, |k: Kind| {
    // Adversarial Executor (test-only) performing two transfers in ONE invocation
    // (SP-5 control): one transaction with two mandate_executed and two transfers.
    let d = Demo::deploy(k, Opts { exec: Exec::Adversarial, ..Opts::default() });
    let a0 = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let a1 = d.agent(&d.nova, 1, 1, &d.payee, 50);
    let out = d.with(&[a0, a1], || d.adv().try_x_double(&1, &d.holder.id, &d.payee, &50, &true, &true));
    row("EV-07", &d, "uma transação com dois mandate_executed (x_double)", &out, Out::Ok);
    let tx: Vec<(u32, String, String)> = d.raw_events().iter().map(|r| (r.cursor.index, r.emitter.clone(), r.name.clone())).collect();
    println!("EVID | EV-07     | {:<14} | eventos da transação (índice original): {tx:?}", d.label());
    assert_eq!(d.gate_events(), vec![GateEvent::Executed { id: 1, v: V, seq_after: 1, amount: 50 }, GateEvent::Executed { id: 1, v: V, seq_after: 2, amount: 50 }]);
    let idxs: Vec<u32> = d.raw_events().iter().filter(|r| r.contract == sc_address(&d.gate)).map(|r| r.cursor.index).collect();
    assert_eq!(idxs.len(), 2);
    assert!(idxs[0] < idxs[1] && idxs[1] - idxs[0] > 1, "índices originais contam também os eventos do token");
    let b = d.agent(&d.ember, 2, 0, &d.payee, 30);
    assert_eq!(d.exec(&[b], 2, &d.payee, 30), Out::Ok);
    let feed = d.feed.borrow().clone();
    let mut reference = Indexer::new(d.network_id(), &d.gate);
    reference.ingest(&feed).unwrap();
    // Every page size, including sizes that split the double transaction.
    for size in 1..=feed.len() {
        let mut idx = Indexer::new(d.network_id(), &d.gate);
        let pages = idx.sync(&feed, size).unwrap();
        assert_eq!(idx.rows, reference.rows, "páginas de {size}: mesmas linhas");
        assert!(pages >= 1);
    }
    let s = d.snap();
    for id in [1, 2] {
        reference.reconcile(id, &d.g().grant(&id).unwrap(), &s.st(id)).unwrap_or_else(|e| panic!("{e}"));
    }
    row("EV-07", &d, &format!("páginas de 1 a {} eventos (dividindo a transação): mesmas linhas", feed.len()), &Out::Ok, Out::Ok);
});

// ------------------------------------------------------------ EV-10 overlap, resume, duplicates, other contracts and networks
both!(ev10_overlap_resume_duplicates_contracts_networks, |k: Kind| {
    let d = Demo::new(k);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    assert_eq!(d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    // A second Gate instance (same artifact, same network) emitting its own events.
    let cfg = Config { issuer: d.issuer.id.clone(), token: soroban_sdk::Address::generate(&d.e), executor: soroban_sdk::Address::generate(&d.e) };
    let g2 = d.create(Code::Gate, "mandate:test:v1:gate-2", (cfg,).into_val(&d.e)).unwrap();
    let m = d.mandate(&d.nova, &d.holder, &d.payee, CAP, EXPIRES);
    let args: soroban_sdk::Vec<soroban_sdk::Val> = (7u32, m.clone()).into_val(&d.e);
    let en = [d.holder.sign(&d.e, &g2, "issue", args.clone(), d.n(), d.exp()), d.issuer.sign(&d.e, &g2, "issue", args, d.n(), d.exp())];
    assert_eq!(d.with(&en, || GateClient::new(&d.e, &g2).try_issue(&7, &m)), Out::Ok);
    assert_eq!(d.revoke(2, &d.holder), Out::Ok);
    let b = d.agent(&d.nova, 1, 1, &d.payee, 20);
    assert_eq!(d.exec(&[b], 1, &d.payee, 20), Out::Ok);
    // Another network: an independent deployment with another passphrase.
    let other = Demo::deploy(k, Opts { network: "Mandate TASK-005 other local network", ..Opts::default() });
    assert_ne!(other.network_id(), d.network_id());
    let mut feed = d.feed.borrow().clone();
    feed.extend(other.feed.borrow().iter().cloned());
    let mut reference = Indexer::new(d.network_id(), &d.gate);
    reference.ingest(&d.feed.borrow()).unwrap();
    // Overlap: pages re-sending already ingested events add nothing.
    let mut idx = Indexer::new(d.network_id(), &d.gate);
    let mut dups = 0;
    let mut start = 0;
    while start < feed.len() {
        let end = (start + 4).min(feed.len());
        let (_, dup) = idx.ingest(&feed[start.saturating_sub(2)..end]).unwrap();
        dups += dup;
        start = end;
    }
    assert_eq!(idx.rows, reference.rows, "sobreposição de páginas sem duplicatas");
    assert!(dups > 0, "a sobreposição reenviou eventos já indexados");
    assert!(idx.rows.iter().all(|r| r.key.network == d.network_id()), "outra rede ignorada");
    assert!(!idx.rows.iter().any(|r| r.event.id() == 7), "outro Gate ignorado");
    // Resume: stop after 3 pages, persist (clone) the state, continue from the checkpoint.
    let mut first = Indexer::new(d.network_id(), &d.gate);
    for _ in 0..3 {
        let batch = source_page(&feed, first.checkpoint, 3);
        first.ingest(&batch).unwrap();
    }
    let mut resumed = first.clone();
    resumed.sync(&feed, 3).unwrap();
    assert_eq!(resumed.rows, reference.rows, "retomada pelo checkpoint");
    // Full re-ingestion (replay of the whole source): only duplicates.
    let (added, dup) = resumed.ingest(&feed).unwrap();
    assert_eq!(added, 0);
    assert_eq!(dup, reference.rows.len());
    // Same key, different content: inconsistency.
    let mut forged = d.feed.borrow().iter().find(|r| r.contract == sc_address(&d.gate)).cloned().unwrap();
    if let soroban_sdk::xdr::ScVal::Map(Some(m)) = &mut forged.data {
        let mut v = m.to_vec();
        v[0].val = soroban_sdk::xdr::ScVal::U32(1001);
        *m = v.try_into().unwrap();
    }
    assert!(resumed.ingest(&[forged]).is_err(), "duplicata inconsistente rejeitada");
    let s = d.snap();
    for id in [1, 2] {
        resumed.reconcile(id, &d.g().grant(&id).unwrap(), &s.st(id)).unwrap_or_else(|e| panic!("{e}"));
    }
    println!(
        "EVID | EV-10     | {:<14} | fonte com {} eventos (2 Gates, 2 redes): {} indexados; {} ignorados (outros contratos e redes, contando os reenvios da sobreposição); {} duplicatas na sobreposição",
        d.label(),
        feed.len(),
        reference.rows.len(),
        idx.ignored,
        dups
    );
    row("EV-10", &d, "sobreposição, retomada, reingestão, duplicata inconsistente, outro Gate e outra rede", &Out::Ok, Out::Ok);
});

// ------------------------------------------------------------ EV-08/09 minimal data, other events kept
both!(ev08_09_minimal_payload_and_other_events, |k: Kind| {
    let d = Demo::deploy(k, Opts { bootstrap: false, ..Opts::default() });
    assert_eq!(d.set_eligible(&d.issuer, &d.holder.id, true), Out::Ok);
    let names: Vec<(String, String)> = d.raw_events().into_iter().map(|r| (r.emitter, r.name)).collect();
    assert_eq!(names, vec![("identity".to_string(), "eligibility_changed".to_string())]);
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    assert_eq!(d.mint(&d.issuer, &d.holder.id, SUPPLY), Out::Ok);
    let names: Vec<String> = d.raw_events().into_iter().map(|r| format!("{}:{}", r.emitter, r.name)).collect();
    assert_eq!(names, vec!["token:mint".to_string()], "created não emite evento do Gate");
    assert_eq!(d.approve(&d.holder, &d.exec, ALLOWANCE, d.allow_until()), Out::Ok);
    let names: Vec<String> = d.raw_events().into_iter().map(|r| format!("{}:{}", r.emitter, r.name)).collect();
    assert_eq!(names, vec!["token:approve".to_string()]);
    row("EV-09", &d, "eventos do token e eligibility_changed preservados; created sem evento", &Out::Ok, Out::Ok);
    assert_eq!(d.issue(1, &d.nova, &d.payee, CAP, EXPIRES), Out::Ok);
    let mut all = d.raw_events();
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    assert_eq!(d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    all.extend(d.raw_events());
    assert_eq!(d.revoke(1, &d.holder), Out::Ok);
    all.extend(d.raw_events());
    let gate: Vec<&RawEvent> = all.iter().filter(|r| r.emitter == "gate").collect();
    assert_eq!(gate.len(), 3);
    for r in &gate {
        assert!(!r.has_address(), "{}: endereço no evento", r.name);
        assert_eq!(r.topics.len(), 2, "{}: tópicos = [nome, id]", r.name);
        assert!(r.keys().contains(&"v".to_string()), "{}: versão do esquema", r.name);
        println!("EVID | EV-08     | {:<14} | {} tópicos=[{}, id] dados={:?}", d.label(), r.name, r.name, r.keys());
    }
    row("EV-08", &d, "dados mínimos: sem endereços; tópicos [nome, id]; campo v", &Out::Ok, Out::Ok);
});
