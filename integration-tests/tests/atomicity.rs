//! TASK-004-PLAN §12: AT-01–14. Native and Wasm (`<name>::native|wasm`).
//! Scenarios with the adversarial Executor (`+adv`) run the Gate, token and
//! identity as Wasm (or native) with the test-only `ExecAdv` at the Executor
//! address. The definitive Executor is never replaced in the other scenarios.
use integration_tests::{both, harness::*};
use mandate_interfaces::*;
use soroban_sdk::{testutils::Address as _, testutils::AuthorizedFunction, testutils::Ledger, Address, IntoVal};

fn adv(k: Kind) -> Demo {
    Demo::deploy(k, Opts { exec: Exec::Adversarial, ..Opts::default() })
}

// ------------------------------------------------------------ AT-01
both!(at01_valid_path_consumes_context, |k: Kind| {
    let d = Demo::new(k);
    let before = d.snap();
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    d.e.set_auths(&[a]);
    let corr = d.x().execute(&1, &d.holder.id, &d.payee, &50);
    let calls = d.calls(false);
    let auths = d.e.auths();
    d.e.set_auths(&[]);
    let s = d.snap();
    row("AT-01", &d, "execute válido (Nova, id 1, 50)", &Out::Ok, Out::Ok);
    assert_eq!((s.bal[0], s.bal[2], s.allow[0], s.supply), (before.bal[0] - 50, 50, 350, before.supply));
    assert_eq!(s.st(1), State { spent: 50, seq: 1, revoked: false, last_corr: corr });
    assert_eq!(s.ctx[0], None, "contexto consumido");
    assert_eq!(s.states[1], before.states[1], "mandato 2 intocado");
    for c in &calls {
        println!("CALL | AT-01 {} | {c}", d.label());
    }
    for want in ["-> executor, execute", "-> gate, stage", "-> token, transfer_from", "-> gate, transferred", "-> nova, __check_auth", "-> gate, ctx"] {
        assert!(calls.iter().any(|c| c.contains(want)), "{want}");
    }
    assert!(!calls.iter().any(|c| c.contains("executor, __check_auth")), "o Executor não é conta");
    assert_eq!(auths.len(), 1, "só o agente aparece como autorização de conta");
    let (who, inv) = &auths[0];
    assert_eq!(who, &d.nova.id);
    let AuthorizedFunction::Contract((c, f, args)) = &inv.function else { panic!() };
    assert_eq!((c, f.clone()), (&d.gate, soroban_sdk::Symbol::new(&d.e, "transferred")));
    assert_eq!(args, &agent_args(&d.e, &d.token, &d.exec, 1, 0, &d.holder.id, &d.payee, 50));
    println!("AUTH | AT-01 {} | nova autorizou gate.transferred(move, token, executor, 1, 0, holder, payee, 50)", d.label());
    println!("EVID | AT-01 {} | corr retornado = State(1).last_corr = {corr}", d.label());
});

// ------------------------------------------------------------ AT-02/03
both!(at02_03_token_side_failures_revert, |k: Kind| {
    let d = Demo::new(k);
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, false), Out::Ok);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AT-02", &d, "destinatário perde elegibilidade: falha de identidade", &d.exec(std::slice::from_ref(&a), 1, &d.payee, 50), Out::Identity(1));
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    row("AT-02", &d, "controle: elegibilidade restaurada, mesma entrada", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    let until = d.allow_until();
    assert_eq!(d.approve(&d.holder, &d.exec, 30, until), Out::Ok);
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    row("AT-03", &d, "allowance insuficiente (30 < 50)", &d.exec(std::slice::from_ref(&b), 2, &d.payee, 50), Out::Token(101));
    assert_eq!(d.approve(&d.holder, &d.exec, 100, until), Out::Ok);
    row("AT-03", &d, "controle: allowance renovada, mesma entrada", &d.exec(&[b], 2, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ AT-04/05
both!(at04_05_attestation_absent_or_divergent, |k: Kind| {
    let d = adv(k);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    let out = d.with(std::slice::from_ref(&a), || d.adv().try_x_unattested(&1, &d.holder.id, &d.payee, &50));
    row("AT-04", &d, "atestação ausente (agente assinou)", &out, auth("executor"));
    println!("RAW | AT-04 {} | {}", d.label(), d.raw.borrow());
    for (label, att_id, to_other, att_amount, delta) in [
        ("atestação com id = 2", 2u32, false, 50i128, 0u64),
        ("atestação com amount = 49", 1, false, 49, 0),
        ("atestação com corr + 1", 1, false, 50, 1),
        ("atestação com to = other", 1, true, 50, 0),
    ] {
        let to = if to_other { d.other.clone() } else { d.payee.clone() };
        let out = d.with(std::slice::from_ref(&a), || d.adv().try_x_custom(&1, &d.holder.id, &d.payee, &50, &att_id, &to, &att_amount, &delta));
        row("AT-05", &d, label, &out, auth("executor"));
    }
    let out = d.with(&[], || d.adv().try_x_custom(&1, &d.holder.id, &d.payee, &50, &1, &d.payee, &50, &0));
    row("AT-05", &d, "atestação idêntica sem assinatura do agente", &out, auth("nova"));
    let out = d.with(&[a], || d.adv().try_x_custom(&1, &d.holder.id, &d.payee, &50, &1, &d.payee, &50, &0));
    row("AT-05", &d, "controle: atestação idêntica e agente", &out, Out::Ok);
});

// ------------------------------------------------------------ AT-06/07
both!(at06_07_residual_context, |k: Kind| {
    let d = adv(k);
    let (p, _) = d.residual();
    let out = d.with(std::slice::from_ref(&p), || d.adv().try_x_move_unstaged(&d.holder.id, &d.payee, &50));
    row("AT-06", &d, "resíduo no mesmo ledger: transferência sem stage nem atestação", &out, auth("executor"));
    let out = d.with(std::slice::from_ref(&p), || d.adv().try_x_move_guess(&2, &d.holder.id, &d.payee, &50));
    row("AT-06", &d, "resíduo no mesmo ledger: atesta com corr novo, sem stage", &out, auth("executor"));
    let out = d.with(&[], || d.adv().try_x_move_peek(&d.holder.id, &d.payee, &50));
    row("AT-06", &d, "resíduo reatestado (SP-4c) sem credencial do agente", &out, auth("ember"));
    let out = d.with(std::slice::from_ref(&p), || d.adv().try_x_move_peek(&d.holder.id, &d.payee, &50));
    row("AT-06", &d, "LIMITE SP-4c: resíduo reatestado com credencial válida", &out, Out::Ok);
    let d = adv(k);
    let (p, _) = d.residual();
    d.e.ledger().set_sequence_number(d.e.ledger().sequence() + 1);
    let out = d.with(std::slice::from_ref(&p), || d.adv().try_x_move_peek(&d.holder.id, &d.payee, &50));
    row("AT-07", &d, "resíduo de ledger anterior reatestado (L+1)", &out, Out::Gate(GateError::StaleContext));
    row("AT-07", &d, "controle L+1: execute honesto sobrescreve o resíduo", &d.exec(&[p], 2, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ AT-08/09
both!(at08_09_pair_and_amount_mismatch, |k: Kind| {
    let d = adv(k);
    let a = d.agent(&d.nova, 1, 0, &d.other, 50);
    let out = d.with(&[a], || d.adv().try_x_pair_swap(&1, &d.holder.id, &d.payee, &d.other, &50));
    row("AT-08", &d, "prepara (holder, payee), transfere (holder, other)", &out, Out::Gate(GateError::NoContext));
    let a = d.agent(&d.nova, 1, 0, &d.payee, 51);
    let out = d.with(&[a], || d.adv().try_x_amount_swap(&1, &d.holder.id, &d.payee, &50, &51));
    row("AT-09", &d, "prepara 50, move 51 (agente assinou 51)", &out, Out::Gate(GateError::ContextMismatch));
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AT-09", &d, "controle: execute honesto", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ AT-10
both!(at10_callback_without_consumption, |k: Kind| {
    let d = Demo::deploy(k, Opts { compliance: Compliance::Noop, ..Opts::default() });
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AT-10", &d, "token sem o Gate como compliance: contexto não consumido", &d.exec(&[a], 1, &d.payee, 50), Out::Exec(ExecError::NotConsumed));
    let s = d.snap();
    assert_eq!((s.bal[0], s.allow[0], s.ctx[0].clone()), (1000, 400, None), "saldo, allowance e contexto revertidos");
    // Control with the normal deployment.
    let d = Demo::new(k);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AT-10", &d, "controle: compliance = Gate", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ AT-11/12
both!(at11_12_mandate_and_holder_isolation, |k: Kind| {
    let d = Demo::new(k);
    let nova1 = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AT-11", &d, "entrada de Nova (id 1) apresentada para o id 2", &d.exec(std::slice::from_ref(&nova1), 2, &d.payee, 50), auth("ember"));
    let m3 = d.mandate(&d.nova, &d.holder2, &d.payee, CAP, EXPIRES);
    assert_eq!(d.issue_by(3, &m3, Some(&d.holder2), Some(&d.issuer)), Out::Ok);
    row("AT-12", &d, "id 1 (do holder) executado com from = holder2", &d.exec_from(std::slice::from_ref(&nova1), 1, &d.holder2.id, &d.payee, 50), Out::Gate(GateError::PairMismatch));
    let wrong_from = d.agent_from(&d.nova, 3, 0, &d.holder.id, &d.payee, 50);
    row("AT-12", &d, "Nova assina o id 3 com from = holder (é do holder2)", &d.exec_from(&[wrong_from], 3, &d.holder2.id, &d.payee, 50), auth("nova"));
    let ok3 = d.agent_from(&d.nova, 3, 0, &d.holder2.id, &d.payee, 50);
    row("AT-12", &d, "id 3 do holder2 com a sua entrada", &d.exec_from(&[ok3], 3, &d.holder2.id, &d.payee, 50), Out::Ok);
    row("AT-11", &d, "id 1 com a sua entrada", &d.exec(&[nova1], 1, &d.payee, 50), Out::Ok);
    let s = d.snap();
    assert_eq!((s.bal, s.allow[0], s.allow[1]), ([950, 450, 100, 0], 350, 250));
    assert_eq!((s.st(1).spent, s.st(2).spent, s.st(3).spent), (50, 0, 50));
    // Residue of id 2 does not block id 1 on the same pair (adversarial Executor).
    let d = adv(k);
    d.residual();
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("AT-11", &d, "resíduo do id 2 não bloqueia o id 1 no mesmo par", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
});

// ------------------------------------------------------------ AT-13
both!(at13_wrong_token_or_spender, |k: Kind| {
    let d = Demo::new(k);
    let snap = |a: &Address| AccountSnapshot { address: a.clone(), balance: 0, frozen: 0 };
    let kind = TransferKind::Delegated(d.exec.clone());
    let out = d.with(&[], || d.g().try_transferred(&snap(&d.holder.id), &snap(&d.payee), &50, &kind, &d.token));
    row("AT-13", &d, "terceiro chama Gate.transferred em nome do token", &out, auth("token"));
    let fake = Address::generate(&d.e);
    d.name("fake-token", &fake);
    let out = d.with(&[], || d.g().try_transferred(&snap(&d.holder.id), &snap(&d.payee), &50, &kind, &fake));
    row("AT-13", &d, "Gate.transferred com token não configurado", &out, Out::Gate(GateError::WrongToken));
    let out = d.with(&[], || d.g().try_stage(&1, &d.holder.id, &d.payee, &50, &7));
    row("AT-13", &d, "terceiro chama Gate.stage", &out, auth("executor"));
    // A second spender with its own allowance moves through the real token.
    let until = d.allow_until();
    assert_eq!(d.approve(&d.holder, &d.spender2.id, 100, until), Out::Ok);
    let en = d.spender2.sign(&d.e, &d.token, "transfer_from", (d.spender2.id.clone(), d.holder.id.clone(), d.payee.clone(), 50i128).into_val(&d.e), d.n(), d.exp());
    let out = d.with(&[en], || d.t().try_transfer_from(&d.spender2.id, &d.holder.id, &d.payee, &50));
    row("AT-13", &d, "outro spender (allowance própria) usa transfer_from", &out, Out::Gate(GateError::WrongSpender));
    assert_eq!(d.snap().allow[2], 100, "allowance do outro spender intacta");
});

// ------------------------------------------------------------ AT-14
both!(at14_unsupported_transfer_kinds, |k: Kind| {
    // (a) The real token exports no Standard / Forced / Recovery path.
    let d = Demo::new(k);
    for n in ["transfer", "forced_transfer", "recover_balance"] {
        row("AT-14", &d, &format!("token real não exporta {n}"), &d.invoke(&d.token, n), missing(k));
    }
    // (b) A fixture token that does expose them, wired to a second Gate (same
    // Gate artifact) whose Config names the fixture token. Addresses are
    // predicted, as in the main deployment.
    let ft = d.e.deployer().with_address(d.deployer.id.clone(), salt(&d.e, "mandate:test:v1:fixture-token")).deployed_address();
    d.name("fixture-token", &ft);
    let cfg = Config { issuer: d.issuer.id.clone(), token: ft.clone(), executor: Address::generate(&d.e) };
    let g2 = d.create(Code::Gate, "mandate:test:v1:gate-2", (cfg,).into_val(&d.e)).unwrap();
    let new_wallet = Address::generate(&d.e);
    d.name("holder-new", &new_wallet);
    let fid = d.e.register(FixtureIdentity, (d.holder.id.clone(), new_wallet.clone()));
    d.name("fixture-identity", &fid);
    d.e.register_at(&ft, FixtureToken, (g2.clone(), fid));
    let f = FixtureTokenClient::new(&d.e, &ft);
    f.seed(&d.holder.id, &100);
    let en = d.holder.sign(&d.e, &ft, "transfer", (d.holder.id.clone(), d.payee.clone(), 10i128).into_val(&d.e), d.n(), d.exp());
    let out = d.with(&[en], || f.try_transfer(&d.holder.id, &d.payee, &10));
    row("AT-14", &d, "Gate rejeita TransferKind::Standard (token fixture)", &out, Out::Gate(GateError::UnsupportedKind));
    let out = d.with(&[], || f.try_forced(&d.holder.id, &d.payee, &10));
    row("AT-14", &d, "Gate rejeita TransferKind::Forced (token fixture)", &out, Out::Gate(GateError::UnsupportedKind));
    let out = d.with(&[], || f.try_recover(&d.holder.id, &new_wallet));
    row("AT-14", &d, "Gate rejeita TransferKind::Recovery (token fixture)", &out, Out::Gate(GateError::UnsupportedKind));
    assert_eq!((f.balance(&d.holder.id), f.balance(&d.payee), f.balance(&new_wallet)), (100, 0, 0));
});
