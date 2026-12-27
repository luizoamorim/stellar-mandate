//! TASK-004-PLAN §12: INIT-01–03, ID-01–02, MINT-01–05, APPR-01–04.
//! Every scenario runs twice: `<name>::native` and `<name>::wasm`.
use integration_tests::{both, harness::*};
use mandate_interfaces::*;
use soroban_sdk::{testutils::Address as _, testutils::Ledger, Address, IntoVal, String as SString};

fn hex(b: &soroban_sdk::BytesN<32>) -> std::string::String {
    b.to_array().iter().map(|x| format!("{x:02x}")).collect()
}

// ------------------------------------------------------------ INIT-01
both!(init01_four_instances_predicted_and_cross_config, |k: Kind| {
    let d = Demo::deploy(k, Opts { bootstrap: false, ..Opts::default() });
    // Addresses: each create already asserted created == predicted.
    // Published salt values (docs/TASK-004-CONTRACT-INTERFACES.md §2).
    for (label, want) in [
        (SALT_IDENTITY, "378959a775ac0e32333ee7fc4df5edbc8dbcebb9126440fd2a4693aa918d3532"),
        (SALT_GATE, "7914230f3c2238227dfcedd783cbf4b9218c9513418cfe126e6317ce2aca338d"),
        (SALT_EXECUTOR, "daeb27fadbf06a6bdce04a92b381f42fc10629e64db55df648f326b214a48c91"),
        (SALT_TOKEN, "54765086577ea064cd73e8b5e297004533a9a28efb61135bbd95433bbd12bbd5"),
    ] {
        assert_eq!(hex(&salt(&d.e, label)), want, "{label}");
    }
    let names = ["identity", "gate", "executor", "token"];
    for (i, a) in d.predicted.iter().enumerate() {
        println!("EVID | INIT-01   | {:<14} | {} previsto = criado = {a:?}", d.label(), names[i]);
    }
    row("INIT-01", &d, "quatro instâncias nos endereços previstos (deployer + salt)", &Out::Ok, Out::Ok);
    // Code at each address (Wasm): the instance executable is the uploaded artifact.
    if k == Kind::Wasm {
        for (c, a) in [(Code::Identity, &d.identity), (Code::Gate, &d.gate), (Code::Executor, &d.exec), (Code::Token, &d.token)] {
            let at = code_hash(&d.e, a).expect("instância Wasm");
            assert_eq!(at, hex(&d.wasm_hash(c)), "{}", c.wasm());
            println!("EVID | INIT-01   | {:<14} | {}.wasm instalado no endereço: {at}", d.label(), c.wasm());
        }
        row("INIT-01", &d, "hash do código em cada endereço = SHA-256 do artefato", &Out::Ok, Out::Ok);
    }
    // Cross configuration, read through the public views (and, for the
    // Executor, which has no view, from its instance storage in the ledger).
    assert_eq!(d.id().admin(), d.issuer.id);
    assert_eq!(d.g().config(), Config { issuer: d.issuer.id.clone(), token: d.token.clone(), executor: d.exec.clone() });
    let t = d.t();
    assert_eq!((t.issuer(), t.compliance(), t.identity_verifier()), (d.issuer.id.clone(), d.gate.clone(), d.identity.clone()));
    assert_eq!((t.name(), t.symbol(), t.decimals(), t.total_supply()), (SString::from_str(&d.e, NAME), SString::from_str(&d.e, SYMBOL), DECIMALS, 0));
    assert_eq!(instance_value(&d.e, &d.exec, ::executor::ExKey::Gate), Some(sc(&d.e, d.gate.clone())));
    assert_eq!(instance_value(&d.e, &d.exec, ::executor::ExKey::Token), Some(sc(&d.e, d.token.clone())));
    println!(
        "EVID | INIT-01   | {:<14} | identity.admin=issuer; gate.config=(issuer, token, executor); token=(issuer, compliance=gate, identity, {NAME}, {SYMBOL}, decimals {DECIMALS}, supply 0); executor.instance=(gate, token)",
        d.label()
    );
    row("INIT-01", &d, "configuração cruzada dos quatro contratos", &Out::Ok, Out::Ok);
});

// ------------------------------------------------------------ INIT-02
both!(init02_wiring_and_order, |k: Kind| {
    // (a) Executor created at an address the Gate does not name.
    let d = Demo::predict(k, Opts::default());
    assert!(d.create(Code::Identity, SALT_IDENTITY, (d.issuer.id.clone(),).into_val(&d.e)).is_ok());
    assert!(d.create(Code::Gate, SALT_GATE, (d.config(),).into_val(&d.e)).is_ok());
    let out = d.create(Code::Executor, "mandate:testnet:v1:executor-wrong", (d.gate.clone(),).into_val(&d.e)).err().unwrap_or(Out::Ok);
    row("INIT-02", &d, "Executor fora do endereço nomeado na Config do Gate", &out, Out::Exec(ExecError::WrongWiring));
    // (b) Executor before the Gate: the constructor cannot read Gate.config().
    let d = Demo::predict(k, Opts::default());
    let out = d.create(Code::Executor, SALT_EXECUTOR, (d.gate.clone(),).into_val(&d.e)).err().unwrap_or(Out::Ok);
    println!("EVID | INIT-02   | {:<14} | Executor antes do Gate: causa observada = {out}", d.label());
    assert_ne!(out, Out::Ok, "ordem Gate -> Executor é obrigatória");
    row("INIT-02", &d, "Executor criado antes do Gate (Gate indisponível)", &out, Out::Host("Error(Storage, MissingValue)".into()));
    // (c) Executor whose Gate names the Gate itself as token.
    let d = Demo::predict(k, Opts::default());
    assert!(d.create(Code::Identity, SALT_IDENTITY, (d.issuer.id.clone(),).into_val(&d.e)).is_ok());
    let cfg = Config { issuer: d.issuer.id.clone(), token: d.issuer.id.clone(), executor: d.exec.clone() };
    let out = d.create(Code::Gate, SALT_GATE, (cfg,).into_val(&d.e)).err().unwrap_or(Out::Ok);
    row("INIT-02", &d, "Gate com issuer == token", &out, Out::Gate(GateError::InvalidConfig));
    let d = Demo::predict(k, Opts::default());
    let cfg = Config { issuer: d.gate.clone(), token: d.token.clone(), executor: d.exec.clone() };
    let out = d.create(Code::Gate, SALT_GATE, (cfg,).into_val(&d.e)).err().unwrap_or(Out::Ok);
    row("INIT-02", &d, "Gate com issuer == o próprio Gate (F2-02)", &out, Out::Gate(GateError::InvalidConfig));
    // W-03: the remaining four role coincidences, also on the Wasm pair.
    for (label, pick) in [
        ("Gate com issuer == executor", ["issuer", "token", "issuer"]),
        ("Gate com token == executor", ["issuer", "exec", "exec"]),
        ("Gate com executor == o próprio Gate", ["issuer", "token", "gate"]),
        ("Gate com token == o próprio Gate", ["issuer", "gate", "exec"]),
    ] {
        let d = Demo::predict(k, Opts::default());
        let addr = |n: &str| match n {
            "issuer" => d.issuer.id.clone(),
            "token" => d.token.clone(),
            "exec" => d.exec.clone(),
            _ => d.gate.clone(),
        };
        let cfg = Config { issuer: addr(pick[0]), token: addr(pick[1]), executor: addr(pick[2]) };
        let out = d.create(Code::Gate, SALT_GATE, (cfg,).into_val(&d.e)).err().unwrap_or(Out::Ok);
        row("INIT-02", &d, label, &out, Out::Gate(GateError::InvalidConfig));
    }
    // (d) Token with coinciding roles.
    let d = Demo::predict(k, Opts::default());
    let args = d.token_args(&d.issuer.id, &d.identity, &d.identity);
    let out = d.create(Code::Token, SALT_TOKEN, args).err().unwrap_or(Out::Ok);
    row("INIT-02", &d, "token com compliance == identity", &out, Out::Token(TokenError::InvalidConfig as u32));
    // Control: the mandatory order succeeds (Demo::deploy asserts every step).
    let d = Demo::deploy(k, Opts { bootstrap: false, ..Opts::default() });
    row("INIT-02", &d, "controle: Identity -> Gate -> Executor -> Token previstos", &Out::Ok, Out::Ok);
});

// ------------------------------------------------------------ INIT-03
both!(init03_no_public_reconfiguration, |k: Kind| {
    let d = Demo::new(k);
    let sets: [(&str, &Address, &[&str]); 4] = [
        ("gate", &d.gate, &["set_config", "set_executor", "set_token", "set_issuer", "unrevoke", "reset", "clear", "pending", "upgrade", "init", "initialize", "extend", "destroyed"]),
        ("executor", &d.exec, &["set_gate", "set_token", "stage", "attest", "x_stage_only", "x_move_peek", "x_swallow", "upgrade", "init", "initialize"]),
        ("token", &d.token, &["transfer", "forced_transfer", "recover_balance", "burn", "burn_from", "pause", "unpause", "set_address_frozen", "freeze_partial_tokens", "set_compliance", "set_identity_verifier", "set_issuer", "set_admin", "upgrade", "clawback"]),
        ("identity", &d.identity, &["set_admin", "recovery_target", "upgrade", "init", "set_claim_topics_and_issuers"]),
    ];
    for (who, a, names) in sets {
        let mut seen = std::collections::BTreeSet::new();
        for n in names {
            let out = d.invoke(a, n);
            assert_eq!(out, missing(k), "{who}.{n}");
            seen.insert(out.to_string());
        }
        row("INIT-03", &d, &format!("{who}: {} funções de reconfiguração/experimentais", names.len()), &Out::Host(seen.into_iter().collect()), missing(k));
    }
    // Constructors are not re-invocable, even with VALID arguments (W-03):
    // exact cause required, full snapshot and ledger preserved (via `with`).
    let ctors: [(&str, &Address, soroban_sdk::Vec<soroban_sdk::Val>); 4] = [
        ("gate", &d.gate, (d.config(),).into_val(&d.e)),
        ("executor", &d.exec, (d.gate.clone(),).into_val(&d.e)),
        ("token", &d.token, d.token_args(&d.issuer.id, &d.gate, &d.identity)),
        ("identity", &d.identity, (d.issuer.id.clone(),).into_val(&d.e)),
    ];
    for (who, a, args) in ctors {
        let out = d.with(&[], || d.e.try_invoke_contract::<soroban_sdk::Val, soroban_sdk::Error>(a, &soroban_sdk::Symbol::new(&d.e, "__constructor"), args));
        row("INIT-03", &d, &format!("reinvocar {who}.__constructor com argumentos válidos"), &out, Out::Host("Error(Context, InvalidAction)".into()));
    }
});

// ------------------------------------------------------------ ID-01/02
both!(id01_02_eligibility_admin_only, |k: Kind| {
    let d = Demo::new(k);
    let x = Address::generate(&d.e);
    d.name("x", &x);
    row("ID-02", &d, "terceiro (titular) altera elegibilidade", &d.set_eligible(&d.holder, &x, true), auth("issuer"));
    assert!(!d.id().is_eligible(&x));
    row("ID-01", &d, "administrador habilita conta", &d.set_eligible(&d.issuer, &x, true), Out::Ok);
    assert!(d.id().is_eligible(&x));
    row("ID-01", &d, "administrador remove elegibilidade (registro apagado)", &d.set_eligible(&d.issuer, &x, false), Out::Ok);
    assert!(!d.id().is_eligible(&x));
    row("ID-02", &d, "verify_identity de conta sem registro", &d.with(&[], || d.id().try_verify_identity(&x)), Out::Identity(IdentityError::NotEligible as u32));
});

// ------------------------------------------------------------ MINT-01–05
both!(mint01_05_issuance, |k: Kind| {
    let d = Demo::new(k);
    let before = d.snap();
    row("MINT-01", &d, "emissor emite 10 ao titular (RWA::mint)", &d.mint(&d.issuer, &d.holder.id, 10), Out::Ok);
    let t = d.trace.borrow().clone();
    assert!(t.iter().any(|c| c.contains("-> gate, created")), "callback created chamado");
    assert!(t.iter().any(|c| c.contains("-> identity, verify_identity")), "identidade verificada");
    let s = d.snap();
    assert_eq!((s.bal[0], s.supply), (before.bal[0] + 10, before.supply + 10));
    assert_eq!((&s.states, &s.ctx, s.allow), (&before.states, &before.ctx, before.allow), "mandatos, contextos e allowance intactos");
    println!("EVID | MINT-01   | {:<14} | saldo {}->{} supply {}->{}; trace: token.mint -> identity.verify_identity -> gate.created", d.label(), before.bal[0], s.bal[0], before.supply, s.supply);
    row("MINT-02", &d, "terceiro (titular) tenta emitir", &d.mint(&d.holder, &d.holder.id, 10), auth("issuer"));
    let x = Address::generate(&d.e);
    d.name("x", &x);
    row("MINT-03", &d, "emissão para conta inelegível", &d.mint(&d.issuer, &x, 10), Out::Identity(1));
    row("MINT-03", &d, "emissão com amount = 0", &d.mint(&d.issuer, &d.holder.id, 0), Out::Token(TokenError::InvalidAmount as u32));
    // MINT-04: compliance that rejects `created` (second instance of the same token artifact).
    let reject = d.e.register(RejectCompliance, ());
    d.name("fixture-reject", &reject);
    let t3 = d.create(Code::Token, "mandate:test:v1:rwa-token-reject", d.token_args(&d.issuer.id, &reject, &d.identity)).unwrap();
    d.name("token3", &t3);
    let c3 = mandate_interfaces::RwaTokenClient::new(&d.e, &t3);
    let en = d.issuer.sign(&d.e, &t3, "mint", (d.holder.id.clone(), 10i128).into_val(&d.e), d.n(), d.exp());
    let out = d.with(&[en], || c3.try_mint(&d.holder.id, &10));
    row("MINT-04", &d, "created rejeitado pelo compliance: saldo e supply revertidos", &out, Out::Fixture(FixtureError::Rejected as u32));
    assert_eq!((c3.balance(&d.holder.id), c3.total_supply()), (0, 0));
    // MINT-05: a token the Gate does not name (same artifact, compliance = the Gate).
    let t2 = d.create(Code::Token, "mandate:test:v1:rwa-token-2", d.token_args(&d.issuer.id, &d.gate, &d.identity)).unwrap();
    d.name("token2", &t2);
    let c2 = mandate_interfaces::RwaTokenClient::new(&d.e, &t2);
    let en = d.issuer.sign(&d.e, &t2, "mint", (d.holder.id.clone(), 10i128).into_val(&d.e), d.n(), d.exp());
    let out = d.with(&[en], || c2.try_mint(&d.holder.id, &10));
    row("MINT-05", &d, "token não configurado no Gate chama created", &out, Out::Gate(GateError::WrongToken));
    assert_eq!((c2.balance(&d.holder.id), c2.total_supply()), (0, 0));
    let snap = |a: &Address| AccountSnapshot { address: a.clone(), balance: 0, frozen: 0 };
    let out = d.with(&[], || d.g().try_created(&snap(&d.holder.id), &10, &d.token));
    row("MINT-05", &d, "terceiro chama Gate.created em nome do token", &out, auth("token"));
});

// ------------------------------------------------------------ APPR-01–04
both!(appr01_04_approval, |k: Kind| {
    let d = Demo::new(k);
    let until = d.allow_until();
    row("APPR-01", &d, "titular aprova 123 ao Executor (Base::approve)", &d.approve(&d.holder, &d.exec, 123, until), Out::Ok);
    assert_eq!(d.snap().allow[0], 123);
    // Another account signs the holder's approve.
    let en = d.issuer.sign(&d.e, &d.token, "approve", (d.holder.id.clone(), d.exec.clone(), 999i128, until).into_val(&d.e), d.n(), d.exp());
    let out = d.with(&[en], || d.t().try_approve(&d.holder.id, &d.exec, &999, &until));
    row("APPR-02", &d, "aprovação sem autorização do titular", &out, auth("holder"));
    row("APPR-03", &d, "aprovação zero revoga a allowance", &d.approve(&d.holder, &d.exec, 0, until), Out::Ok);
    assert_eq!(d.snap().allow[0], 0);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("APPR-03", &d, "execute com allowance zero", &d.exec(&[a], 1, &d.payee, 50), Out::Token(101));
    let seq = d.e.ledger().sequence();
    row("APPR-04", &d, "aprovação com live_until no passado", &d.approve(&d.holder, &d.exec, 100, seq - 1), Out::Token(102));
    row("APPR-04", &d, "aprovação curta (live_until = L+5)", &d.approve(&d.holder, &d.exec, 100, seq + 5), Out::Ok);
    d.e.ledger().set_sequence_number(seq + 6);
    assert_eq!(d.snap().allow[0], 0, "allowance expirada lida como zero");
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("APPR-04", &d, "execute após expirar a allowance", &d.exec(&[a], 1, &d.payee, 50), Out::Token(101));
    let until = d.allow_until();
    row("APPR-01", &d, "controle: nova aprovação substitui a anterior", &d.approve(&d.holder, &d.exec, 400, until), Out::Ok);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    row("APPR-01", &d, "controle: execute com allowance renovada", &d.exec(&[a], 1, &d.payee, 50), Out::Ok);
    assert_eq!(d.snap().allow[0], 350);
});
