//! TASK-005: independence between the issuer-administered ELIGIBILITY
//! (Demo Identity, checked by the token on mint and transfer_from) and the
//! DELEGATED AUTHORIZATION (mandate in the Gate + agent signature + Executor
//! attestation + holder allowance). Native and Wasm (`<name>::native|wasm`).
//!
//! Dimensions: authorization, eligibility, revocation, expiry, cumulative
//! cap, sequence, TTL, privileged operations, and the policy for direct and
//! delegated transfers. Every negative also requires zero confirmed Gate
//! events and the full rollback checked by `with`.
use integration_tests::{both, harness::*};
use mandate_gate::Key;
use mandate_interfaces::*;
use soroban_sdk::{testutils::Address as _, testutils::Ledger, xdr, Address, IntoVal};

const V: u32 = EVENT_SCHEMA_V;
fn none(d: &Demo) {
    assert_eq!(d.gate_events(), vec![], "negativa sem evento do Gate");
}
/// live_until of a persistent/instance entry of `contract` with `key`, read from the ledger copy.
fn ttl_of(d: &Demo, contract: &Address, key: xdr::ScVal) -> Option<u32> {
    let c: xdr::ScAddress = contract.try_into().unwrap();
    ledger_entries(&d.e).into_iter().find_map(|(k, _, t)| match k {
        xdr::LedgerKey::ContractData(kd) if kd.contract == c && kd.key == key => t,
        _ => None,
    })
}

// ------------------------------------------------------------ IND-01/02 eligibility ≠ authorization
both!(ind01_02_eligibility_does_not_authorize_and_authorization_does_not_override_eligibility, |k: Kind| {
    let d = Demo::new(k);
    // Payee and holder eligible; no agent signature: eligibility authorizes nothing.
    assert!(d.id().is_eligible(&d.payee) && d.id().is_eligible(&d.holder.id));
    row("IND-01", &d, "partes elegíveis, sem assinatura do agente", &d.exec(&[], 1, &d.payee, 50), auth("nova"));
    none(&d);
    let issuer_signs = d.agent(&d.issuer, 1, 0, &d.payee, 50);
    row("IND-01", &d, "emissor/admin assina a tupla no lugar do agente", &d.exec(&[issuer_signs], 1, &d.payee, 50), auth("nova"));
    none(&d);
    // Valid agent signature, payee made ineligible: authorization does not override eligibility.
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let before = d.snap();
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, false), Out::Ok);
    let s = d.snap();
    assert_eq!((&s.grants, &s.states, s.allow), (&before.grants, &before.states, before.allow), "mudar elegibilidade não altera mandato nem allowance");
    assert_eq!(d.gate_events(), vec![], "set_eligible não emite evento do Gate");
    row("IND-02", &d, "assinatura válida, destinatário inelegível", &d.exec(std::slice::from_ref(&a), 1, &d.payee, 50), Out::Identity(1));
    none(&d);
    assert_eq!(d.snap().st(1).seq, 0, "a tentativa barrada pela identidade não consome a sequência");
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    row("IND-02", &d, "elegibilidade restaurada: a MESMA entrada continua válida", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    assert_eq!(d.gate_events(), vec![GateEvent::Executed { id: 1, v: V, seq_after: 1, amount: 50 }]);
});

// ------------------------------------------------------------ IND-03/04 holder and agent eligibility
both!(ind03_04_holder_and_agent_eligibility, |k: Kind| {
    let d = Demo::new(k);
    assert_eq!(d.set_eligible(&d.issuer, &d.holder.id, false), Out::Ok);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("IND-03", &d, "titular inelegível: transferência delegada barrada", &d.exec(std::slice::from_ref(&a), 1, &d.payee, 50), Out::Identity(1));
    none(&d);
    row("IND-03", &d, "titular inelegível ainda revoga o próprio mandato", &d.revoke(2, &d.holder), Out::Ok);
    assert_eq!(d.gate_events(), vec![GateEvent::Revoked { id: 2, v: V, seq: 0 }]);
    let m = d.mandate(&d.ember, &d.holder, &d.payee, CAP, EXPIRES);
    row("IND-03", &d, "titular inelegível ainda emite mandato (titular + emissor)", &d.issue_by(3, &m, Some(&d.holder), Some(&d.issuer)), Out::Ok);
    assert_eq!(d.gate_events(), vec![GateEvent::Issued { id: 3, v: V, expires: EXPIRES }]);
    assert_eq!(d.set_eligible(&d.issuer, &d.holder.id, true), Out::Ok);
    row("IND-03", &d, "elegibilidade do titular restaurada: mesma entrada", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    // The agent is not a token party: its eligibility is irrelevant.
    assert!(!d.id().is_eligible(&d.nova.id) && !d.id().is_eligible(&d.ember.id), "agentes nunca habilitados");
    let b = d.agent(&d.ember, 3, 0, &d.payee, 40);
    row("IND-04", &d, "agente sem registro de elegibilidade executa", &d.exec(&[b], 3, &d.payee, 40), Out::Ok);
    assert_eq!(d.gate_events(), vec![GateEvent::Executed { id: 3, v: V, seq_after: 1, amount: 40 }]);
});

// ------------------------------------------------------------ IND-05/06 privileged roles and revocation
both!(ind05_06_privileged_roles_and_revocation_independence, |k: Kind| {
    let d = Demo::new(k);
    row("IND-05", &d, "emissor não revoga mandato do titular", &d.revoke(1, &d.issuer), auth("holder"));
    none(&d);
    let m = d.mandate(&d.nova, &d.holder, &d.payee, CAP, EXPIRES);
    row("IND-05", &d, "emissor sozinho não emite mandato", &d.issue_by(3, &m, None, Some(&d.issuer)), auth("holder"));
    let x = Address::generate(&d.e);
    d.name("x", &x);
    row("IND-05", &d, "emissão de unidades a conta inelegível (privilégio sujeito à identidade)", &d.mint(&d.issuer, &x, 10), Out::Identity(1));
    // Revocation does not touch eligibility; removing eligibility does not revoke.
    assert_eq!(d.revoke(1, &d.holder), Out::Ok);
    assert!(d.id().is_eligible(&d.holder.id) && d.id().is_eligible(&d.payee));
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, false), Out::Ok);
    assert!(!d.snap().st(2).revoked, "remover elegibilidade não revoga o mandato 2");
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("IND-06", &d, "revogado + partes elegíveis: Revoked (elegibilidade não reabre)", &d.exec(&[a], 1, &d.payee, 50), Out::Gate(GateError::Revoked));
    none(&d);
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    row("IND-06", &d, "o outro mandato continua", &d.exec(&[b], 2, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ IND-07/08/09 expiry, cumulative cap, sequence
both!(ind07_09_expiry_cap_sequence, |k: Kind| {
    let d = Demo::new(k);
    let seq0 = d.e.ledger().sequence();
    assert_eq!(d.issue(3, &d.nova, &d.payee, CAP, seq0 + 5), Out::Ok);
    let a = d.agent(&d.nova, 3, 0, &d.payee, 10);
    d.e.ledger().set_sequence_number(seq0 + 6);
    row("IND-07", &d, "mandato vencido, partes elegíveis", &d.exec(&[a], 3, &d.payee, 10), Out::Gate(GateError::Expired));
    none(&d);
    assert!(d.id().is_eligible(&d.payee), "vencimento do mandato não afeta elegibilidade");
    // Cumulative cap across executions, with an eligibility interruption in between.
    let a1 = d.agent(&d.nova, 1, 0, &d.payee, 120);
    row("IND-08", &d, "limite acumulado: 120 de 200", &d.exec(&[a1], 1, &d.payee, 120), Out::Ok);
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, false), Out::Ok);
    let a2 = d.agent(&d.nova, 1, 1, &d.payee, 80);
    row("IND-08", &d, "destinatário inelegível no meio da série", &d.exec(std::slice::from_ref(&a2), 1, &d.payee, 80), Out::Identity(1));
    assert_eq!((d.snap().st(1).spent, d.snap().st(1).seq), (120, 1), "falha não altera spent nem seq");
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    row("IND-09", &d, "mesma entrada (seq 1) após restaurar: +80 = cap exato", &d.exec(&[a2], 1, &d.payee, 80), Out::Ok);
    assert_eq!(d.gate_events(), vec![GateEvent::Executed { id: 1, v: V, seq_after: 2, amount: 80 }]);
    let a3 = d.agent(&d.nova, 1, 2, &d.payee, 1);
    row("IND-08", &d, "acima do limite acumulado (+1)", &d.exec(&[a3], 1, &d.payee, 1), Out::Gate(GateError::CapExceeded));
    none(&d);
    // Check order in the hook: cap before the agent signature, so an old
    // sequence on a mandate at its cap reports CapExceeded.
    let old = d.agent(&d.nova, 1, 1, &d.payee, 1);
    row("IND-09", &d, "seq antiga no mandato já no cap: o cap é verificado antes", &d.exec(&[old], 1, &d.payee, 1), Out::Gate(GateError::CapExceeded));
    assert_eq!((d.snap().st(1).spent, d.snap().st(1).seq), (200, 2));
    let e0 = d.agent(&d.ember, 2, 0, &d.payee, 10);
    assert_eq!(d.exec(&[e0], 2, &d.payee, 10), Out::Ok);
    let old = d.agent(&d.ember, 2, 0, &d.payee, 10);
    row("IND-09", &d, "sequência antiga (seq 0 com State.seq = 1), cap livre", &d.exec(&[old], 2, &d.payee, 10), auth("ember"));
    none(&d);
});

// ------------------------------------------------------------ IND-10 TTL
both!(ind10_ttl_independent_records, |k: Kind| {
    let d = Demo::new(k);
    let ttl_state = ttl_of(&d, &d.gate, sc(&d.e, Key::State(1))).expect("State(1)");
    let ttl_grant = ttl_of(&d, &d.gate, sc(&d.e, Key::Grant(1))).expect("Grant(1)");
    let ttl_elig = ttl_of(&d, &d.identity, sc(&d.e, demo_identity::IdKey::Eligible(d.payee.clone()))).expect("Eligible(payee)");
    println!("EVID | IND-10    | {:<14} | live_until: Grant(1)={ttl_grant} State(1)={ttl_state} (mandato, Gate); Eligible(payee)={ttl_elig} (identidade)", d.label());
    assert_eq!(ttl_grant, ttl_state, "Grant e State nascem com o mesmo TTL");
    assert_ne!(ttl_state, ttl_elig, "registros independentes, TTLs independentes");
    // Changing eligibility re-extends only the identity record.
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    assert_eq!(ttl_of(&d, &d.gate, sc(&d.e, Key::State(1))), Some(ttl_state), "set_eligible não estende o mandato");
    // LOCAL: past the mandate TTL the records are restored by testutils with
    // spent, seq and revoked preserved; the eligibility record is still live.
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    assert_eq!(d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    assert_eq!(d.revoke(2, &d.holder), Out::Ok);
    let before = d.snap();
    d.e.ledger().set_sequence_number(ttl_state + 1);
    let after = d.snap();
    assert_eq!((after.st(1), after.st(2)), (before.st(1), before.st(2)));
    assert!(d.id().is_eligible(&d.payee));
    row("IND-10", &d, "LOCAL: após o TTL do mandato, State preservado e elegibilidade viva", &Out::Ok, Out::Ok);
});

// ------------------------------------------------------------ IND-11/12 privileged ops and transfer policy
both!(ind11_12_privileged_operations_and_transfer_policy, |k: Kind| {
    let d = Demo::new(k);
    for n in ["forced_transfer", "recover_balance", "burn", "pause", "set_address_frozen", "set_compliance", "set_identity_verifier"] {
        row("IND-11", &d, &format!("token não exporta a operação privilegiada {n}"), &d.invoke(&d.token, n), missing(k));
    }
    for n in ["set_config", "set_executor", "unrevoke", "upgrade"] {
        row("IND-11", &d, &format!("Gate não exporta {n}"), &d.invoke(&d.gate, n), missing(k));
    }
    // Direct transfer: not exported by the token.
    row("IND-12", &d, "política direta: token não exporta transfer", &d.invoke(&d.token, "transfer"), missing(k));
    // Delegated through another spender: rejected by the Gate even with allowance and eligibility.
    let until = d.allow_until();
    assert_eq!(d.approve(&d.holder, &d.spender2.id, 100, until), Out::Ok);
    let en = d.spender2.sign(&d.e, &d.token, "transfer_from", (d.spender2.id.clone(), d.holder.id.clone(), d.payee.clone(), 50i128).into_val(&d.e), d.n(), d.exp());
    let out = d.with(&[en], || d.t().try_transfer_from(&d.spender2.id, &d.holder.id, &d.payee, &50));
    row("IND-12", &d, "política delegada: outro spender (allowance e partes elegíveis)", &out, Out::Gate(GateError::WrongSpender));
    none(&d);
    // Delegated through the Executor: only with mandate + agent.
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("IND-12", &d, "política delegada: Executor + mandato + agente", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    assert_eq!(d.gate_events(), vec![GateEvent::Executed { id: 1, v: V, seq_after: 1, amount: 50 }]);
    // Standard / Forced / Recovery through a fixture token wired to a second Gate (same artifact).
    let ft = d.e.deployer().with_address(d.deployer.id.clone(), salt(&d.e, "mandate:test:v1:fixture-token")).deployed_address();
    d.name("fixture-token", &ft);
    let cfg = Config { issuer: d.issuer.id.clone(), token: ft.clone(), executor: Address::generate(&d.e) };
    let g2 = d.create(Code::Gate, "mandate:test:v1:gate-2", (cfg,).into_val(&d.e)).unwrap();
    let new_wallet = Address::generate(&d.e);
    d.name("holder-new", &new_wallet);
    let fid = d.e.register(FixtureIdentity, (d.holder.id.clone(), new_wallet.clone()));
    d.name("fixture-identity", &fid);
    d.e.register_at(&ft, FixtureToken, (g2, fid));
    let f = FixtureTokenClient::new(&d.e, &ft);
    f.seed(&d.holder.id, &100);
    let en = d.holder.sign(&d.e, &ft, "transfer", (d.holder.id.clone(), d.payee.clone(), 10i128).into_val(&d.e), d.n(), d.exp());
    row("IND-12", &d, "transferência direta (Standard) num token fixture", &d.with(&[en], || f.try_transfer(&d.holder.id, &d.payee, &10)), Out::Gate(GateError::UnsupportedKind));
    row("IND-11", &d, "forced_transfer (Forced) num token fixture", &d.with(&[], || f.try_forced(&d.holder.id, &d.payee, &10)), Out::Gate(GateError::UnsupportedKind));
    row("IND-11", &d, "recover_balance (Recovery) num token fixture", &d.with(&[], || f.try_recover(&d.holder.id, &new_wallet)), Out::Gate(GateError::UnsupportedKind));
    none(&d);
});
