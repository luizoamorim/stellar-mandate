//! TASK-004-PLAN §12: AUTH-01–13. Native and Wasm (`<name>::native|wasm`).
use integration_tests::{both, harness::*};
use mandate_interfaces::*;
use sha2::{Digest, Sha256};
use soroban_sdk::testutils::Ledger;

// ------------------------------------------------------------ AUTH-01–03
both!(auth01_03_issue_requires_both, |k: Kind| {
    let d = Demo::new(k);
    let m = d.mandate(&d.nova, &d.holder, &d.payee, CAP, EXPIRES);
    row("AUTH-02", &d, "issue sem autorização do titular", &d.issue_by(3, &m, None, Some(&d.issuer)), auth("holder"));
    row("AUTH-03", &d, "issue sem autorização do emissor", &d.issue_by(3, &m, Some(&d.holder), None), auth("issuer"));
    row("AUTH-03", &d, "issue com emissor substituído por terceiro (Ember)", &d.issue_by(3, &m, Some(&d.holder), Some(&d.ember)), auth("issuer"));
    row("AUTH-01", &d, "issue com titular e emissor", &d.issue_by(3, &m, Some(&d.holder), Some(&d.issuer)), Out::Ok);
    assert_eq!(d.g().grant(&3), Some(m));
    assert_eq!(d.g().state(&3), Some(State { spent: 0, seq: 0, revoked: false, last_corr: 0 }));
});

// ------------------------------------------------------------ AUTH-04–08
both!(auth04_08_agent_authorization, |k: Kind| {
    let d = Demo::new(k);
    row("AUTH-05", &d, "execute sem autorização do agente", &d.exec(&[], 1, &d.payee, 50), auth("nova"));
    println!("RAW | AUTH-05 {} | {}", d.label(), d.raw.borrow());
    let wrong = d.agent(&d.ember, 1, 0, &d.payee, 50);
    row("AUTH-06", &d, "agente incorreto (Ember assina a tupla do id 1)", &d.exec(&[wrong], 1, &d.payee, 50), auth("nova"));
    println!("RAW | AUTH-06 {} | {}", d.label(), d.raw.borrow());
    let holder_signs = d.agent(&d.holder, 1, 0, &d.payee, 50);
    row("AUTH-06", &d, "titular (não o agente) assina a tupla", &d.exec(&[holder_signs], 1, &d.payee, 50), auth("nova"));
    let a50 = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AUTH-07", &d, "valor alterado (Nova assinou 50, execute 60)", &d.exec(&[a50], 1, &d.payee, 60), auth("nova"));
    let to_other = d.agent(&d.nova, 1, 0, &d.other, 50);
    row("AUTH-08", &d, "destino alterado na assinatura (Nova assinou other)", &d.exec(&[to_other], 1, &d.payee, 50), auth("nova"));
    let a = d.agent(&d.nova, 1, 0, &d.other, 50);
    row("AUTH-08", &d, "destino diferente do Grant (execute para other)", &d.exec(&[a], 1, &d.other, 50), Out::Gate(GateError::PairMismatch));
    let s = d.snap();
    assert_eq!((s.bal, s.allow[0], s.st(1)), ([1000, 500, 0, 0], 400, State { spent: 0, seq: 0, revoked: false, last_corr: 0 }));
    let ok = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let before = d.snap();
    let corr_out = d.exec(std::slice::from_ref(&ok), 1, &d.payee, 50);
    row("AUTH-04", &d, "agente correto, tupla correta", &corr_out, Out::Ok);
    let s = d.snap();
    assert_eq!((s.bal[0], s.bal[2], s.allow[0]), (before.bal[0] - 50, 50, 350));
    assert_eq!((s.st(1).spent, s.st(1).seq, s.ctx[0].clone()), (50, 1, None));
    assert_eq!(s.states[1], before.states[1], "mandato 2 intocado");
});

// ------------------------------------------------------------ AUTH-09–13
both!(auth09_13_sequence_replay_expiry_revocation_network, |k: Kind| {
    let d = Demo::new(k);
    let a0 = d.agent(&d.nova, 1, 0, &d.payee, 50);
    assert_eq!(d.exec(std::slice::from_ref(&a0), 1, &d.payee, 50), Out::Ok);
    let old_seq = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AUTH-09", &d, "sequência antiga (seq 0 com State.seq = 1)", &d.exec(&[old_seq], 1, &d.payee, 50), auth("nova"));
    row("AUTH-10", &d, "replay da entrada já consumida", &d.exec(std::slice::from_ref(&a0), 1, &d.payee, 50), auth("nova"));
    // W-03: isolate the host credential nonce — correct seq (1), REUSED nonce.
    let used = match &a0.credentials {
        soroban_sdk::xdr::SorobanCredentials::AddressV2(c) => c.nonce,
        _ => unreachable!(),
    };
    let reuse = d.agent_nonce(&d.nova, 1, 1, &d.holder.id, &d.payee, 50, used);
    row("AUTH-10", &d, "seq correta (1), nonce de credencial já consumido", &d.exec(&[reuse], 1, &d.payee, 50), auth("nova"));
    let fresh = d.agent(&d.nova, 1, 1, &d.payee, 50);
    row("AUTH-10", &d, "controle: seq 1 com nonce novo", &d.exec(&[fresh], 1, &d.payee, 50), Out::Ok);
    let seq = d.e.ledger().sequence();
    let args = agent_args(&d.e, &d.token, &d.exec, 1, 2, &d.holder.id, &d.payee, 50);
    let short = d.nova.sign(&d.e, &d.gate, "transferred", args.clone(), d.n(), seq + 5);
    d.e.ledger().set_sequence_number(seq + 6);
    row("AUTH-11", &d, "assinatura expirada (expiration = L+5, execute em L+6)", &d.exec(&[short], 1, &d.payee, 50), auth("nova"));
    let other_net: [u8; 32] = Sha256::digest(b"Test SDF Network ; September 2015").into();
    let foreign = d.nova.sign_on(&d.e, &d.gate, "transferred", args, d.n(), d.exp(), other_net);
    // The payload signed by Nova binds the network id, so the account's own
    // `__check_auth` rejects the signature (ed25519_verify) before any policy.
    let out = d.exec(&[foreign], 1, &d.payee, 50);
    let raw = d.raw.borrow().clone();
    println!("RAW | AUTH-13 {} | {raw}", d.label());
    assert!(raw.starts_with("[Failed Diagnostic Event (not emitted)] contract:nova,"), "emitido pela conta de Nova");
    row("AUTH-13", &d, "entrada assinada para outra rede (network id diferente)", &out, Out::Host("Error(Crypto, InvalidInput)".into()));
    let presigned = d.agent(&d.nova, 1, 2, &d.payee, 50);
    assert_eq!(d.revoke(1, &d.holder), Out::Ok);
    row("AUTH-12", &d, "revogação posterior à assinatura (entrada válida)", &d.exec(&[presigned], 1, &d.payee, 50), Out::Gate(GateError::Revoked));
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    row("AUTH-12", &d, "controle: o outro mandato continua executável", &d.exec(&[b], 2, &d.payee, 50), Out::Ok);
    assert_eq!(d.snap().st(1), State { spent: 100, seq: 2, revoked: true, last_corr: d.snap().st(1).last_corr });
});
