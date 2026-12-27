// TASK-002 Fase 1C — SP-1..SP-6 e condições do parecer. Auth real (Ed25519,
// AddressV2) para holder/emissor/agentes; auth de invoker real para o Executor.
// Nenhum mock_auths / mock_all_auths.
use super::*;
use ed25519_dalek::{Signer, SigningKey};
use rand_core::OsRng;
use sha2::{Digest, Sha256};
use soroban_sdk::{
    auth::{Context, CustomAccountInterface},
    crypto::Hash,
    testutils::{
        storage::{Persistent as _, Temporary as _},
        Address as _, AuthorizedFunction, Ledger,
    },
    xdr::{self, SorobanAuthorizationEntry as Entry, WriteXdr},
    BytesN, Error, TryFromVal,
};
use std::cell::Cell;
use std::fmt::Debug;

// ------------------------------------------------------------ contas de teste
#[contract]
struct LocalAccount;
#[contractimpl]
impl LocalAccount {
    pub fn __constructor(e: Env, key: BytesN<32>) {
        e.storage().instance().set(&symbol_short!("pk"), &key);
    }
}
#[contractimpl]
impl CustomAccountInterface for LocalAccount {
    type Signature = BytesN<64>;
    type Error = soroban_sdk::Error;
    fn __check_auth(
        e: Env,
        payload: Hash<32>,
        sig: BytesN<64>,
        contexts: Vec<Context>,
    ) -> Result<(), Self::Error> {
        assert_eq!(contexts.len(), 1);
        assert!(matches!(contexts.get(0), Some(Context::Contract(_))));
        let pk: BytesN<32> = e.storage().instance().get(&symbol_short!("pk")).unwrap();
        e.crypto().ed25519_verify(&pk, &payload.into(), &sig);
        Ok(())
    }
}

/// Compliance alternativo que não chama o Gate (modela "callback ausente").
#[contract]
struct NoopCompliance;
#[contractimpl]
impl NoopCompliance {
    pub fn transferred(
        _e: Env,
        _from: AccountSnapshot,
        _to: AccountSnapshot,
        _amount: i128,
        _kind: TransferKind,
        _token: Address,
    ) {
    }
}

struct Actor {
    id: Address,
    key: SigningKey,
}
impl Actor {
    fn new(e: &Env) -> Self {
        let key = SigningKey::generate(&mut OsRng);
        let pk = BytesN::from_array(e, &key.verifying_key().to_bytes());
        Self { id: e.register(LocalAccount, (&pk,)), key }
    }
    fn sign(&self, e: &Env, target: &Address, name: &str, args: Vec<Val>, nonce: i64, exp: u32) -> Entry {
        let address: xdr::ScAddress = (&self.id).try_into().unwrap();
        let invocation = xdr::SorobanAuthorizedInvocation {
            function: xdr::SorobanAuthorizedFunction::ContractFn(xdr::InvokeContractArgs {
                contract_address: target.try_into().unwrap(),
                function_name: name.try_into().unwrap(),
                args: args.try_into().unwrap(),
            }),
            sub_invocations: Default::default(),
        };
        let preimage = xdr::HashIdPreimage::SorobanAuthorizationWithAddress(
            xdr::HashIdPreimageSorobanAuthorizationWithAddress {
                network_id: xdr::Hash(e.ledger().network_id().to_array()),
                address: address.clone(),
                nonce,
                signature_expiration_ledger: exp,
                invocation: invocation.clone(),
            },
        );
        let sig = self
            .key
            .sign(&Sha256::digest(preimage.to_xdr(xdr::Limits::none()).unwrap()))
            .to_bytes();
        Entry {
            root_invocation: invocation,
            credentials: xdr::SorobanCredentials::AddressV2(xdr::SorobanAddressCredentials {
                address,
                nonce,
                signature_expiration_ledger: exp,
                signature: xdr::ScVal::Bytes(xdr::ScBytes(sig.to_vec().try_into().unwrap())),
            }),
        }
    }
}

// ------------------------------------------------------------ classificação
const GATE_NAMES: [&str; 16] = [
    "WrongToken", "UnsupportedKind", "WrongSpender", "NoContext", "StaleContext",
    "ContextMismatch", "UnknownMandate", "NoState", "PairMismatch", "Revoked", "Expired",
    "CapExceeded", "InvalidAmount", "Overflow", "AlreadyIssued", "InvalidMandate",
];

#[derive(Debug, Clone, PartialEq)]
enum Out {
    Ok,
    Gate(&'static str),
    Exec(&'static str),
    /// Erro de contrato fora do Gate/Executor (ex.: token OZ), código bruto.
    Contract(u32),
    /// Falha de auth do host com o endereço reportado no evento de diagnóstico.
    Auth(String),
    Other(String),
}
impl std::fmt::Display for Out {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Out::Ok => write!(f, "Ok"),
            Out::Gate(n) => write!(f, "Gate::{n}"),
            Out::Exec(n) => write!(f, "Executor::{n}"),
            Out::Contract(c) => write!(f, "Contract(#{c})"),
            Out::Auth(w) => write!(f, "Auth({w})"),
            Out::Other(s) => write!(f, "{s}"),
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
struct Snap {
    holder: i128,
    payee: i128,
    other: i128,
    allowance: i128,
    st1: Option<State>,
    st2: Option<State>,
    ctx_payee: Option<Ctx>,
    ctx_other: Option<Ctx>,
}

struct Lab {
    e: Env,
    attest: bool,
    holder: Actor,
    issuer: Actor,
    nova: Actor,
    ember: Actor,
    payee: Address,
    other: Address,
    token: Address,
    gate: Address,
    exec: Address,
    identity: Address,
    nonce: Cell<i64>,
}

fn mode(attest: bool) -> &'static str {
    if attest { "A9-H " } else { "A3+A9" }
}

impl Lab {
    fn new(attest: bool) -> Self {
        let mut e = Env::default();
        e.set_config(soroban_sdk::testutils::EnvTestConfig {
            capture_snapshot_at_drop: false,
            ..Default::default()
        });
        e.ledger()
            .set_network_id(Sha256::digest(b"Mandate TASK-002 spike A9-H").into());
        e.ledger().set_sequence_number(10);
        let holder = Actor::new(&e);
        let issuer = Actor::new(&e);
        let nova = Actor::new(&e);
        let ember = Actor::new(&e);
        let payee = Address::generate(&e);
        let other = Address::generate(&e);
        let token = e.register(Shares, ());
        let exec = e.register(Executor, (&token,));
        let identity = e.register(Identity, ());
        let gate = e.register(
            Gate,
            (Config {
                issuer: issuer.id.clone(),
                token: token.clone(),
                executor: exec.clone(),
                attest,
            },),
        );
        ExecutorClient::new(&e, &exec).set_gate(&gate);
        e.as_contract(&identity, || {
            for x in [&holder.id, &payee, &other] {
                e.storage().instance().set(&Key::Eligible(x.clone()), &true);
            }
        });
        e.as_contract(&token, || {
            RWA::set_compliance(&e, &gate);
            RWA::set_identity_verifier(&e, &identity);
            Base::mint(&e, &holder.id, 1000);
            Base::set_allowance(&e, &holder.id, &exec, 400, 50_000);
        });
        // Instâncias longas para que testes de TTL observem só Grant/State/Ctx.
        for c in [&token, &exec, &identity, &gate] {
            e.as_contract(c, || e.storage().instance().extend_ttl(100_000, 100_000));
        }
        let lab = Self {
            e,
            attest,
            holder,
            issuer,
            nova,
            ember,
            payee,
            other,
            token,
            gate,
            exec,
            identity,
            nonce: Cell::new(1000),
        };
        assert_eq!(lab.issue(1, &lab.nova, &lab.payee, 200, 1000), Out::Ok);
        assert_eq!(lab.issue(2, &lab.ember, &lab.payee, 200, 1000), Out::Ok);
        lab
    }
    fn n(&self) -> i64 {
        let v = self.nonce.get();
        self.nonce.set(v + 1);
        v
    }
    fn g(&self) -> GateClient<'_> {
        GateClient::new(&self.e, &self.gate)
    }
    fn x(&self) -> ExecutorClient<'_> {
        ExecutorClient::new(&self.e, &self.exec)
    }
    fn names(&self) -> [(&'static str, &Address); 10] {
        [
            ("identity", &self.identity),
            ("executor", &self.exec),
            ("nova", &self.nova.id),
            ("ember", &self.ember.id),
            ("holder", &self.holder.id),
            ("issuer", &self.issuer.id),
            ("token", &self.token),
            ("gate", &self.gate),
            ("payee", &self.payee),
            ("other", &self.other),
        ]
    }
    fn issue(&self, id: u32, agent: &Actor, payee: &Address, cap: i128, expires: u32) -> Out {
        let m = Mandate {
            principal: self.holder.id.clone(),
            agent: agent.id.clone(),
            payee: payee.clone(),
            cap,
            expires,
        };
        let exp = self.e.ledger().sequence() + 400;
        let entries = [
            self.holder.sign(&self.e, &self.gate, "issue", (id, &m).into_val(&self.e), self.n(), exp),
            self.issuer.sign(&self.e, &self.gate, "issue", (id, &m).into_val(&self.e), self.n(), exp),
        ];
        self.with(&entries, || self.g().try_issue(&id, &m))
    }
    fn revoke(&self, id: u32) -> Out {
        let exp = self.e.ledger().sequence() + 400;
        let en = self.holder.sign(&self.e, &self.gate, "revoke", (id,).into_val(&self.e), self.n(), exp);
        self.with(&[en], || self.g().try_revoke(&id))
    }
    /// Entrada assinada do agente: tupla idêntica à da TASK-001.
    fn agent(&self, who: &Actor, id: u32, seq: u32, to: &Address, amount: i128) -> Entry {
        let exp = self.e.ledger().sequence() + 400;
        who.sign(
            &self.e,
            &self.gate,
            "transferred",
            (
                symbol_short!("move"),
                &self.token,
                &self.exec,
                id,
                seq,
                &self.holder.id,
                to,
                amount,
            )
                .into_val(&self.e),
            self.n(),
            exp,
        )
    }
    fn snap(&self) -> Snap {
        let s = SharesClient::new(&self.e, &self.token);
        Snap {
            holder: s.balance(&self.holder.id),
            payee: s.balance(&self.payee),
            other: s.balance(&self.other),
            allowance: s.allowance(&self.holder.id, &self.exec),
            st1: self.g().state(&1),
            st2: self.g().state(&2),
            ctx_payee: self.g().ctx(&self.holder.id, &self.payee),
            ctx_other: self.g().ctx(&self.holder.id, &self.other),
        }
    }
    /// Executa com as entradas dadas; em falha, exige estado idêntico ao anterior
    /// (incluindo um contexto residual pré-existente) e devolve a causa raiz.
    fn with<T, C: Debug, I: Debug>(
        &self,
        entries: &[Entry],
        f: impl FnOnce() -> Result<Result<T, C>, Result<Error, I>>,
    ) -> Out {
        let before = self.snap();
        self.e.set_auths(entries);
        let r = f();
        self.e.set_auths(&[]);
        let out = match r {
            Ok(Ok(_)) => Out::Ok,
            Ok(Err(c)) => Out::Other(format!("conversion {c:?}")),
            Err(Err(i)) => Out::Other(format!("invoke {i:?}")),
            Err(Ok(_top)) => self.root_cause(),
        };
        if out != Out::Ok {
            assert_eq!(before, self.snap(), "rejeição deve restaurar o estado anterior");
        }
        out
    }
    /// Primeiro evento de erro emitido pela última invocação raiz (causa raiz).
    /// O buffer de diagnóstico do host é reiniciado a cada invocação raiz
    /// (verificado empiricamente), então ele contém só a chamada que falhou.
    /// Códigos de contrato são atribuídos pelo contrato emissor do evento.
    fn root_cause(&self) -> Out {
        let ev = self.e.host().get_diagnostic_events().unwrap().0;
        for x in ev.iter() {
            let t = format!("{x}");
            if !t.contains("topics:[error, Error(") {
                continue;
            }
            if t.contains("Error(Auth, InvalidAction)") && t.contains("Unauthorized function call") {
                for (name, a) in self.names() {
                    let s = format!("{a:?}");
                    let k = s.trim_start_matches("Contract(").trim_end_matches(')');
                    if t.contains(k) {
                        return Out::Auth(name.into());
                    }
                }
                return Out::Auth("?".into());
            }
            if let Some(i) = t.find("Error(Contract, #") {
                let rest = &t[i + 17..];
                let code: u32 = rest[..rest.find(')').unwrap()].parse().unwrap();
                let key = |a: &Address| {
                    let s = format!("{a:?}");
                    s.trim_start_matches("Contract(").trim_end_matches(')').to_string()
                };
                let emitter = t.strip_prefix("[Failed Diagnostic Event (not emitted)] contract:")
                    .or_else(|| t.strip_prefix("[Diagnostic Event] contract:"))
                    .map(|r| r[..r.find(',').unwrap()].to_string())
                    .unwrap_or_default();
                return if emitter == key(&self.gate) && (1..=16).contains(&code) {
                    Out::Gate(GATE_NAMES[(code - 1) as usize])
                } else if emitter == key(&self.exec) && code == 901 {
                    Out::Exec("NotConsumed")
                } else if emitter == key(&self.token) {
                    Out::Contract(code)
                } else {
                    Out::Other(format!("Contract(#{code}) emitido por {emitter}"))
                };
            }
            let i = t.find("Error(").unwrap();
            return Out::Other(t[i..i + t[i..].find(')').unwrap() + 1].to_string());
        }
        Out::Other("sem evento de erro".into())
    }
    fn name_of(&self, a: &Address) -> String {
        self.names().iter().find(|(_, x)| *x == a).map(|(n, _)| n.to_string()).unwrap_or(format!("{a:?}"))
    }
    fn render_args(&self, args: &Vec<Val>) -> String {
        let v: std::vec::Vec<String> = args
            .iter()
            .map(|x| match Address::try_from_val(&self.e, &x) {
                Ok(a) => self.name_of(&a),
                Err(_) => match u64::try_from_val(&self.e, &x) {
                    Ok(n) => format!("U64({n})"),
                    Err(_) => format!("{x:?}"),
                },
            })
            .collect();
        v.join(", ")
    }
    fn strkeys_to_names(&self, mut t: String) -> String {
        for (name, a) in self.names() {
            let s = format!("{a:?}");
            let k = s.trim_start_matches("Contract(").trim_end_matches(')').to_string();
            t = t.replace(&k, name);
        }
        t
    }
    fn exec(&self, entries: &[Entry], id: u32, to: &Address, amount: i128) -> Out {
        self.with(entries, || self.x().try_execute(&id, &self.holder.id, to, &amount))
    }
}

fn row(id: &str, lab: &Lab, case: &str, out: &Out, expect: Out) {
    println!("ROW | {id:<8} | {} | {case:<58} | {out}", mode(lab.attest));
    assert_eq!(out, &expect, "{id} {} {case}", mode(lab.attest));
}
fn both(f: impl Fn(&Lab)) {
    for attest in [true, false] {
        f(&Lab::new(attest));
    }
}

// =========================================================== SP-1
#[test]
fn sp1_positive_flow_and_auth_tree() {
    both(|f| {
        let before = f.snap();
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        f.e.set_auths(&[a]);
        let nonce = f.x().execute(&1, &f.holder.id, &f.payee, &50);
        let diag = f.e.host().get_diagnostic_events().unwrap().0;
        let auths = f.e.auths();
        f.e.set_auths(&[]);
        let s = f.snap();
        row("SP-1", f, "stage->attest->transfer_from (Nova, id 1, 50)", &Out::Ok, Out::Ok);
        assert_eq!((s.holder, s.payee, s.allowance), (before.holder - 50, 50, 350));
        assert_eq!(
            s.st1,
            Some(State { spent: 50, seq: 1, revoked: false, last_nonce: nonce })
        );
        assert_eq!(s.ctx_payee, None);
        assert_eq!(s.st2, before.st2, "mandato 2 intocado");
        println!(
            "EVID | SP-1 | {} | nonce(stage)=nonce(atestado)=State.last_nonce={nonce}",
            mode(f.attest)
        );
        // (a) Sequência de chamadas efetivamente executada pelo host (fn_call).
        if f.attest {
            let mut depth = 0usize;
            for x in diag.iter() {
                let t = format!("{x}");
                if let Some(i) = t.find("topics:[fn_call, ") {
                    let body = &t[i + 17..];
                    let end = body.find(']').unwrap();
                    println!("CALL | SP-1 | {}-> {}", "  ".repeat(depth), f.strkeys_to_names(body[..end].to_string()));
                    depth += 1;
                } else if t.contains("topics:[fn_return, ") {
                    depth = depth.saturating_sub(1);
                }
            }
        }
        // (b) Árvore de auth de CONTA verificada pelo host (Env::auths).
        for (addr, inv) in auths.iter() {
            if let AuthorizedFunction::Contract((c, func, args)) = &inv.function {
                println!(
                    "TREE | SP-1 | {} | {} autorizou {}.{}({}) sub_invocations={}",
                    mode(f.attest), f.name_of(addr), f.name_of(c), format!("{func:?}").trim_start_matches("Symbol(").trim_end_matches(')'), f.render_args(args), inv.sub_invocations.len()
                );
            }
        }
        // (c) Atestação de INVOKER (não aparece em Env::auths: o host não expõe
        // InvokerContractAuthorizationTracker à observação de testes).
        if f.attest {
            println!(
                "TREE | SP-1 | A9-H  | executor (invoker, authorize_as_current_contract) autorizou gate.transferred({}) sub_invocations=0",
                f.render_args(&attest_args(&f.e, 1, &f.holder.id, &f.payee, 50, nonce))
            );
        }
        assert_eq!(auths.len(), 1, "só o agente aparece como auth de conta");
        assert_eq!(auths[0].0, f.nova.id);
        // Mandato 2 com controle positivo equivalente.
        let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
        row("SP-1", f, "controle: Ember, id 2, 50", &f.exec(&[b], 2, &f.payee, 50), Out::Ok);
    });
}

// =========================================================== SP-2
#[test]
fn sp2_attested_tuple_mismatch() {
    // (rótulo, att_id, att_to=other?, att_amount, delta do nonce)
    let cases: [(&str, u32, bool, i128, u64); 5] = [
        ("controle: atestação idêntica", 1, false, 50, 0),
        ("atestação com id=2 (outro mandato)", 2, false, 50, 0),
        ("atestação com amount=49", 1, false, 49, 0),
        ("atestação com nonce+1", 1, false, 50, 1),
        ("atestação com to=other", 1, true, 50, 0),
    ];
    for (i, (label, att_id, other, att_amount, delta)) in cases.iter().enumerate() {
        both(|f| {
            let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
            let att_to = if *other { f.other.clone() } else { f.payee.clone() };
            let out = f.with(&[a], || {
                f.x().try_x_custom(&1, &f.holder.id, &f.payee, &50, att_id, &att_to, att_amount, delta)
            });
            let expect = if i == 0 || !f.attest { Out::Ok } else { Out::Auth("executor".into()) };
            row("SP-2", f, label, &out, expect);
        });
    }
}

// =========================================================== SP-3
#[test]
fn sp3_attestation_scope_is_next_subcall() {
    both(|f| {
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        let out = f.with(&[a], || f.x().try_x_attest_before_stage(&1, &f.holder.id, &f.payee, &50));
        let exp = if f.attest { Out::Auth("executor".into()) } else { Out::Ok };
        row("SP-3a", f, "atestação ANTES do stage", &out, exp);
    });
    both(|f| {
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        let out = f.with(&[a], || f.x().try_x_attest_then_view(&1, &f.holder.id, &f.payee, &50));
        let exp = if f.attest { Out::Auth("executor".into()) } else { Out::Ok };
        row("SP-3b", f, "stage, atestação, view intermediária, transfer", &out, exp);
    });
    both(|f| {
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("SP-3c", f, "controle: ordem correta", &f.exec(&[a], 1, &f.payee, 50), Out::Ok);
    });
}

// =========================================================== SP-4
/// Cria resíduo de Ember (id 2) em (holder, payee) e devolve a entrada pré-assinada
/// de Ember (assinada ANTES do resíduo: autorização anterior ainda válida).
fn residual(f: &Lab) -> (Entry, u64) {
    let presigned = f.agent(&f.ember, 2, 0, &f.payee, 50);
    let n = f.x().x_stage_only(&2, &f.holder.id, &f.payee, &50);
    let c = f.snap().ctx_payee.expect("resíduo presente");
    assert_eq!((c.id, c.amount, c.nonce), (2, 50, n));
    (presigned, n)
}

#[test]
fn sp4_residual_context_same_ledger() {
    let auth_or_ok = |f: &Lab| if f.attest { Out::Auth("executor".into()) } else { Out::Ok };
    both(|f| {
        let (p, _) = residual(f);
        let out = f.with(&[p], || f.x().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
        row("SP-4a", f, "T2 mesmo ledger: transfer sem stage e sem atestar", &out, auth_or_ok(f));
    });
    both(|f| {
        let (p, n1) = residual(f);
        let out = f.with(&[p], || f.x().try_x_move_guess(&2, &f.holder.id, &f.payee, &50));
        row("SP-4b", f, "T2: atesta (id 2, 50) com nonce novo, sem stage", &out, auth_or_ok(f));
        println!("EVID | SP-4b | {} | nonce residual={n1} (o Executor defeituoso gerou outro)", mode(f.attest));
    });
    both(|f| {
        let (p, _) = residual(f);
        let out = f.with(&[p], || f.x().try_x_move_peek(&f.holder.id, &f.payee, &50));
        row("SP-4c", f, "T2: MALICIOSO lê o resíduo e o atesta", &out, Out::Ok);
    });
    both(|f| {
        let (p, n1) = residual(f);
        let out = f.exec(&[p], 2, &f.payee, 50);
        row("SP-4d", f, "controle: execute honesto c/ assinatura anterior", &out, Out::Ok);
        let st = f.snap().st2.unwrap();
        assert_ne!(st.last_nonce, n1, "consumiu o contexto novo, não o residual");
        assert_eq!(f.snap().ctx_payee, None);
    });
    both(|f| {
        let (p, _) = residual(f);
        f.e.ledger().set_sequence_number(11);
        let out = f.with(&[p], || f.x().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
        row("SP-4e", f, "L+1: transfer sem stage (validade de ledger)", &out, Out::Gate("StaleContext"));
    });
    both(|f| {
        let (_, _) = residual(f);
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        let out = f.exec(&[a], 1, &f.payee, 50);
        row("SP-4f", f, "resíduo do id 2 não bloqueia id 1 no mesmo par", &out, Out::Ok);
    });
}

#[test]
fn sp4g_swallowed_failure_residual() {
    both(|f| {
        // Executor defeituoso engole a falha do hook (agente errado) e retorna Ok.
        let wrong = f.agent(&f.ember, 1, 0, &f.payee, 50);
        f.e.set_auths(&[wrong]);
        let moved = f.x().x_swallow(&1, &f.holder.id, &f.payee, &50);
        f.e.set_auths(&[]);
        assert!(!moved);
        let c = f.snap().ctx_payee.expect("falha engolida confirma o contexto");
        assert_eq!((c.id, c.amount, f.snap().holder), (1, 50, 1000));
        println!("EVID | SP-4g | {} | x_swallow -> Ok(false); resíduo id={} amount={} confirmado; saldo 1000", mode(f.attest), c.id, c.amount);
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        let out = f.with(&[a], || f.x().try_x_move_unstaged(&f.holder.id, &f.payee, &50));
        let exp = if f.attest { Out::Auth("executor".into()) } else { Out::Ok };
        row("SP-4g", f, "consumir resíduo de falha engolida, sem stage", &out, exp);
        let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
        row("SP-4g", f, "controle: outro mandato no mesmo par executa", &f.exec(&[b], 2, &f.payee, 50), Out::Ok);
    });
}

// =========================================================== SP-5
#[test]
fn sp5_two_transfers_one_invocation() {
    // 2x2: (restage, reattest). Isola validade do contexto x escopo da atestação.
    let cases = [
        (false, false, "1 stage, 1 atestação, 2 transfers"),
        (true, false, "re-stage sem re-atestar"),
        (false, true, "re-atestar sem re-stage"),
        (true, true, "controle: re-stage e re-atestar"),
    ];
    for (restage, reattest, label) in cases {
        both(|f| {
            let a0 = f.agent(&f.nova, 1, 0, &f.payee, 50);
            let a1 = f.agent(&f.nova, 1, 1, &f.payee, 50);
            let out = f.with(&[a0, a1], || {
                f.x().try_x_double(&1, &f.holder.id, &f.payee, &50, &restage, &reattest)
            });
            let expect = match (restage, reattest) {
                (false, _) => Out::Gate("NoContext"),
                (true, false) if f.attest => Out::Auth("executor".into()),
                _ => Out::Ok,
            };
            row("SP-5", f, label, &out, expect);
            if out == Out::Ok {
                assert_eq!(f.snap().st1.unwrap().seq, 2);
            }
        });
    }
}

// =========================================================== SP-6
#[test]
fn sp6_cost_comparison() {
    // (mandatos extras no Gate, entradas não relacionadas em outro contrato)
    for (extra, unrelated) in [(0u32, 0u32), (50, 0), (0, 100)] {
        both(|f| {
            for i in 0..extra {
                assert_eq!(f.issue(100 + i, &f.nova, &f.payee, 200, 1000), Out::Ok);
            }
            // Controle de artefato do testutils: entradas que a transação não toca.
            f.e.as_contract(&f.identity, || {
                for i in 0..unrelated {
                    f.e.storage().persistent().set(&(symbol_short!("junk"), i), &i);
                }
            });
            let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
            assert_eq!(f.exec(&[a], 1, &f.payee, 50), Out::Ok);
            let r = f.e.cost_estimate().resources();
            println!(
                "COST | {} | mandatos={:>2} nao_relacionadas={:>3} | instr={:>8} mem={:>7} disk_read_entries={} mem_read_entries={} write_entries={} disk_read_bytes={} write_bytes={}",
                mode(f.attest), 2 + extra, unrelated, r.instructions, r.mem_bytes, r.disk_read_entries,
                r.memory_read_entries, r.write_entries, r.disk_read_bytes, r.write_bytes
            );
        });
    }
}

// =========================================================== Condições do parecer
#[test]
fn c_rollback_with_preexisting_residual() {
    both(|f| {
        let (_, n1) = residual(f);
        let before = f.snap();
        // Falha (agente errado para o id 1): o resíduo do id 2 deve CONTINUAR lá.
        let wrong = f.agent(&f.ember, 1, 0, &f.payee, 50);
        let out = f.exec(&[wrong], 1, &f.payee, 50);
        row("C-ROLL", f, "falha com resíduo pré-existente", &out, Out::Auth("nova".into()));
        assert_eq!(f.snap(), before);
        assert_eq!(f.snap().ctx_payee.unwrap().nonce, n1, "rollback restaura o resíduo");
        let ok = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("C-ROLL", f, "controle: execução válida sobrescreve", &f.exec(&[ok], 1, &f.payee, 50), Out::Ok);
        assert_eq!(f.snap().ctx_payee, None);
    });
}

#[test]
fn c_missing_grant_or_state() {
    both(|f| {
        let a = f.agent(&f.nova, 99, 0, &f.payee, 50);
        row("C-GRANT", f, "id 99 inexistente", &f.exec(&[a], 99, &f.payee, 50), Out::Gate("UnknownMandate"));
        f.e.as_contract(&f.gate, || f.e.storage().persistent().remove(&Key::State(1)));
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("C-STATE", f, "State(1) ausente com Grant presente", &f.exec(&[a], 1, &f.payee, 50), Out::Gate("NoState"));
        let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
        row("C-STATE", f, "controle: id 2 íntegro", &f.exec(&[b], 2, &f.payee, 50), Out::Ok);
    });
}

#[test]
fn c_ttl_archival_restoration() {
    both(|f| {
        let now = f.e.ledger().sequence();
        assert_eq!(f.issue(3, &f.nova, &f.other, 100, 20_000), Out::Ok);
        let (gt, st) = f.e.as_contract(&f.gate, || {
            let p = f.e.storage().persistent();
            (p.get_ttl(&Key::Grant(3)), p.get_ttl(&Key::State(3)))
        });
        println!("EVID | C-TTL | {} | Grant(3) ttl={gt} State(3) ttl={st} (expires-now+margem={})", mode(f.attest), 20_000 - now + TTL_MARGIN);
        assert!(gt >= 20_000 - now && st >= 20_000 - now);
        // Contexto temporário.
        f.x().x_stage_only(&3, &f.holder.id, &f.other, &10);
        let ct = f.e.as_contract(&f.gate, || {
            f.e.storage().temporary().get_ttl(&Key::Ctx(f.holder.id.clone(), f.other.clone()))
        });
        println!("EVID | C-TTL | {} | Ctx ttl={ct} (min temporário do testutils)", mode(f.attest));
        f.e.ledger().set_sequence_number(now + ct + 1);
        let gone = f.g().ctx(&f.holder.id, &f.other);
        println!("EVID | C-TTL | {} | Ctx após ttl: {gone:?}", mode(f.attest));
        assert_eq!(gone, None);
        // Mandato 1: usar (spent 50, seq 1) e então ultrapassar o TTL de State(1).
        f.e.ledger().set_sequence_number(now);
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        assert_eq!(f.exec(&[a], 1, &f.payee, 50), Out::Ok);
        let used = f.g().state(&1).unwrap();
        let t1 = f.e.as_contract(&f.gate, || f.e.storage().persistent().get_ttl(&Key::State(1)));
        f.e.ledger().set_sequence_number(now + t1 + 10);
        let r = f.g().try_state(&1);
        println!("EVID | C-TTL | {} | State(1) ttl={t1}; leitura após o TTL -> {r:?}", mode(f.attest));
        // Observação em testutils (modo de footprint de gravação): a entrada é restaurada
        // com o valor persistido; nunca volta a um State padrão.
        assert_eq!(r, Ok(Ok(Some(used))));
    });
}

#[test]
fn c_revocation_consumption_sequence() {
    both(|f| {
        assert_eq!(f.revoke(2), Out::Ok);
        let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
        row("C-REV", f, "id 2 revogado", &f.exec(&[b], 2, &f.payee, 50), Out::Gate("Revoked"));
        let a0 = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("C-REV", f, "controle: id 1 segue ativo", &f.exec(&[a0.clone()], 1, &f.payee, 50), Out::Ok);
        let replay = f.exec(&[a0], 1, &f.payee, 50);
        row("C-SEQ", f, "replay da entrada consumida", &replay, Out::Auth("nova".into()));
        let stale = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("C-SEQ", f, "assinatura nova com seq velho (0)", &f.exec(&[stale], 1, &f.payee, 50), Out::Auth("nova".into()));
        let ok = f.agent(&f.nova, 1, 1, &f.payee, 50);
        row("C-SEQ", f, "controle: seq 1", &f.exec(&[ok], 1, &f.payee, 50), Out::Ok);
    });
}

#[test]
fn c_positive_values_and_checked_arithmetic() {
    both(|f| {
        for amt in [0i128, -5] {
            let a = f.agent(&f.nova, 1, 0, &f.payee, amt);
            row("C-POS", f, &format!("amount={amt}"), &f.exec(&[a], 1, &f.payee, amt), Out::Gate("InvalidAmount"));
        }
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("C-POS", f, "amount acima do cap restante (cap 200, 250)", &{
            let x = f.agent(&f.nova, 1, 0, &f.payee, 250);
            f.exec(&[x], 1, &f.payee, 250)
        }, Out::Gate("CapExceeded"));
        f.e.as_contract(&f.gate, || {
            f.e.storage().persistent().set(
                &Key::State(1),
                &State { spent: i128::MAX - 10, seq: 0, revoked: false, last_nonce: 0 },
            )
        });
        row("C-POS", f, "spent+amount estoura i128", &f.exec(&[a], 1, &f.payee, 50), Out::Gate("Overflow"));
        f.e.as_contract(&f.gate, || {
            f.e.storage().persistent().set(
                &Key::State(2),
                &State { spent: 0, seq: u32::MAX, revoked: false, last_nonce: 0 },
            )
        });
        let b = f.agent(&f.ember, 2, u32::MAX, &f.payee, 50);
        row("C-POS", f, "seq+1 estoura u32", &f.exec(&[b], 2, &f.payee, 50), Out::Gate("Overflow"));
    });
}

#[test]
fn c_incompatible_pairs() {
    both(|f| {
        let a = f.agent(&f.nova, 1, 0, &f.other, 50);
        row("C-PAIR", f, "stage com par != Grant (payee=other)", &f.exec(&[a], 1, &f.other, 50), Out::Gate("PairMismatch"));
        let a = f.agent(&f.nova, 1, 0, &f.other, 50);
        let out = f.with(&[a], || f.x().try_x_pair_swap(&1, &f.holder.id, &f.payee, &f.other, &50));
        row("C-PAIR", f, "prepara (holder,payee), transfere (holder,other)", &out, Out::Gate("NoContext"));
    });
}

#[test]
fn c_context_amount_mismatch() {
    both(|f| {
        let a = f.agent(&f.nova, 1, 0, &f.payee, 51);
        let out = f.with(&[a], || f.x().try_x_amount_swap(&1, &f.holder.id, &f.payee, &50, &51));
        row("C-AMT", f, "prepara 50, move 51 (agente assinou 51)", &out, Out::Gate("ContextMismatch"));
    });
}

#[test]
fn c_shared_allowance_and_balance() {
    both(|f| {
        f.e.as_contract(&f.token, || Base::set_allowance(&f.e, &f.holder.id, &f.exec, 60, 50_000));
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("C-SHARE", f, "id 1 consome 50 da allowance compartilhada (60)", &f.exec(&[a], 1, &f.payee, 50), Out::Ok);
        let b = f.agent(&f.ember, 2, 0, &f.payee, 50);
        let out = f.exec(&[b], 2, &f.payee, 50);
        row("C-SHARE", f, "id 2 (cap livre) com allowance restante 10", &out, Out::Contract(101));
    });
}

#[test]
fn c_missing_callback_and_direct_calls() {
    both(|f| {
        let noop = f.e.register(NoopCompliance, ());
        f.e.as_contract(&f.token, || RWA::set_compliance(&f.e, &noop));
        let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
        row("C-MISS", f, "token sem o Gate como compliance", &f.exec(&[a], 1, &f.payee, 50), Out::Exec("NotConsumed"));
        f.e.as_contract(&f.token, || RWA::set_compliance(&f.e, &f.gate));
        let out = f.with(&[], || f.g().try_stage(&1, &f.holder.id, &f.payee, &50, &7));
        row("C-DIRECT", f, "terceiro chama Gate.stage", &out, Out::Auth("executor".into()));
        let snap = |a: &Address| AccountSnapshot { address: a.clone(), balance: 0, frozen: 0 };
        let out = f.with(&[], || {
            f.g().try_transferred(&snap(&f.holder.id), &snap(&f.payee), &1, &TransferKind::Delegated(f.exec.clone()), &f.token)
        });
        row("C-DIRECT", f, "terceiro chama Gate.transferred", &out, Out::Auth("token".into()));
    });
}

