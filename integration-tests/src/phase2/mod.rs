//! TASK-002 Fase 2 — evidências T03–T19 (somente teste).
//!
//! Autorização real em tudo que não é setup de token: holder, emissor e agentes
//! são contas de contrato Ed25519 com credenciais AddressV2 (`set_auths`); o
//! Executor usa autorização de invoker real. Nenhum `mock_auths`/`mock_all_auths`.
//!
//! Rótulos de evidência (N-07):
//! - `CALL`  evento de host observado (fn_call/fn_return dos eventos de diagnóstico);
//! - `AUTH`  autorização de conta observada (`Env::auths()`);
//! - `EXPECT` atestação esperada por construção (não observável pelo teste);
//! - `DIFF`  evidência diferencial (controle × variante, mesma fixture);
//! - `ROW`   caso com causa observada; `REGR` regressão baseline × A9-H;
//! - `COST`  recursos medidos (testutils, contratos nativos); `EVID` observação.
pub mod a0;
mod a0lab;
pub use crate::adversary; // TASK-004: módulo compartilhado com o harness
pub mod baseline;

mod conditions;
mod cost;
mod regress;
mod sp;
mod surface;

use ed25519_dalek::{Signer, SigningKey};
use rand_core::OsRng;
use sha2::{Digest, Sha256};
use soroban_sdk::{
    auth::{Context, CustomAccountInterface},
    contract, contractimpl,
    crypto::Hash,
    symbol_short,
    testutils::{Address as _, Ledger},
    xdr::{self, SorobanAuthorizationEntry as Entry, WriteXdr},
    Address, BytesN, Env, Error, IntoVal, TryFromVal, Val, Vec,
};
use std::cell::{Cell, RefCell};
use std::fmt::Debug;
use std::string::{String, ToString};
use stellar_tokens::{
    fungible::Base,
    rwa::{
        compliance::{AccountSnapshot, TransferKind},
        RWA,
    },
};

use crate::fixtures::{predict, IdKey, Identity, Shares, SharesClient};
use crate::gate::{agent_args, Config, Ctx, GateClient, Mandate, State};
use crate::{Executor, ExecutorClient, Gate};
use adversary::{ExecAdv, ExecAdvClient};
use baseline::{ExecA3, GateA3};

// ------------------------------------------------------------ contas de teste
#[contract]
pub struct Wallet;
#[contractimpl]
impl Wallet {
    pub fn __constructor(e: Env, key: BytesN<32>) {
        e.storage().instance().set(&symbol_short!("pk"), &key);
    }
}
#[contractimpl]
impl CustomAccountInterface for Wallet {
    type Signature = BytesN<64>;
    type Error = soroban_sdk::Error;
    fn __check_auth(e: Env, payload: Hash<32>, sig: BytesN<64>, contexts: Vec<Context>) -> Result<(), Self::Error> {
        assert_eq!(contexts.len(), 1);
        assert!(matches!(contexts.get(0), Some(Context::Contract(_))));
        let pk: BytesN<32> = e.storage().instance().get(&symbol_short!("pk")).unwrap();
        e.crypto().ed25519_verify(&pk, &payload.into(), &sig);
        Ok(())
    }
}

/// Compliance alternativo que não chama o Gate (modela "callback ausente").
#[contract]
pub struct NoopCompliance;
#[contractimpl]
impl NoopCompliance {
    pub fn transferred(_e: Env, _f: AccountSnapshot, _t: AccountSnapshot, _a: i128, _k: TransferKind, _tk: Address) {}
}

/// Chave de pausa do OZ (`stellar_contract_utils::pausable::PausableStorageKey::Paused`),
/// redeclarada com a mesma codificação para não alterar o grafo do Cargo.lock.
/// A equivalência é verificada pela causa observada (`EnforcedPause`, #1000).
#[soroban_sdk::contracttype]
pub enum PausableStorageKey {
    Paused,
}

pub struct Actor {
    pub id: Address,
    key: SigningKey,
}
impl Actor {
    pub fn new(e: &Env) -> Self {
        let key = SigningKey::generate(&mut OsRng);
        let pk = BytesN::from_array(e, &key.verifying_key().to_bytes());
        Self { id: e.register(Wallet, (&pk,)), key }
    }
    pub fn sign(&self, e: &Env, target: &Address, name: &str, args: Vec<Val>, nonce: i64, exp: u32) -> Entry {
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
        let sig = self.key.sign(&Sha256::digest(preimage.to_xdr(xdr::Limits::none()).unwrap())).to_bytes();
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

// ------------------------------------------------------------ variantes
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum GateKind {
    Def,
    A3,
}
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ExecKind {
    Def,
    Adv,
    A3,
}
#[derive(Clone, Copy)]
pub struct Setup {
    pub gate: GateKind,
    pub exec: ExecKind,
    pub label: &'static str,
}
/// Gate e Executor definitivos.
pub const A9H: Setup = Setup { gate: GateKind::Def, exec: ExecKind::Def, label: "A9-H" };
/// Gate definitivo com Executor defeituoso/malicioso (só teste).
pub const A9H_ADV: Setup = Setup { gate: GateKind::Def, exec: ExecKind::Adv, label: "A9-H/adv" };
/// Baseline A3+A9 sem emissão nem verificação da atestação (N-02).
pub const A3_BASE: Setup = Setup { gate: GateKind::A3, exec: ExecKind::A3, label: "A3+A9/base" };
/// Baseline A3+A9 com Executor defeituoso (regressão).
pub const A3_ADV: Setup = Setup { gate: GateKind::A3, exec: ExecKind::Adv, label: "A3+A9/adv" };
/// Só emissão, sem verificação (= modo "A3+A9" do spike; decomposição do custo).
pub const A3_EMIT: Setup = Setup { gate: GateKind::A3, exec: ExecKind::Adv, label: "A3+A9/emit" };

// ------------------------------------------------------------ classificação
const GATE_NAMES: [&str; 18] = [
    "WrongToken", "UnsupportedKind", "WrongSpender", "NoContext", "StaleContext",
    "ContextMismatch", "UnknownMandate", "NoState", "PairMismatch", "Revoked", "Expired",
    "CapExceeded", "InvalidAmount", "Overflow", "AlreadyIssued", "InvalidMandate",
    "StateExists", "InvalidConfig",
];

pub fn token_err(code: u32) -> &'static str {
    match code {
        100 => "InsufficientBalance",
        101 => "InsufficientAllowance",
        300 => "RWA::InsufficientBalance",
        302 => "AddressFrozen",
        303 => "InsufficientFreeTokens",
        1000 => "EnforcedPause",
        _ => "?",
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Out {
    Ok,
    Gate(&'static str),
    Exec(&'static str),
    /// Erro de contrato emitido pelo token OZ (código bruto).
    Token(u32),
    /// Erro de contrato emitido pela identidade.
    Identity(u32),
    /// Erro de contrato emitido por um `Caller` (chamador externo).
    Caller(u32),
    /// Falha de auth do host, com o endereço reportado no evento de diagnóstico.
    Auth(String),
    Other(String),
}
impl std::fmt::Display for Out {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Out::Ok => write!(f, "Ok"),
            Out::Gate(n) => write!(f, "Gate::{n}"),
            Out::Exec(n) => write!(f, "Executor::{n}"),
            Out::Token(c) => write!(f, "Token(#{c} {})", token_err(*c)),
            Out::Identity(c) => write!(f, "Identity(#{c} NotEligible)"),
            Out::Caller(c) => write!(f, "Caller(#{c})"),
            Out::Auth(w) => write!(f, "Auth({w})"),
            Out::Other(s) => write!(f, "{s}"),
        }
    }
}
pub fn auth(w: &str) -> Out {
    Out::Auth(w.into())
}

#[derive(Debug, Clone, PartialEq)]
pub struct Snap {
    pub bal: [i128; 4],
    pub allow: [i128; 2],
    pub grants: std::vec::Vec<Option<Mandate>>,
    pub states: std::vec::Vec<Option<State>>,
    pub ctx: [Option<Ctx>; 3],
}
impl Snap {
    pub fn st(&self, id: u32) -> State {
        let i = IDS.iter().position(|x| *x == id).expect("id fora do snapshot");
        self.states[i].clone().unwrap()
    }
}

/// Ids observados pelo snapshot tipado: 1..=7 (o id 7 é o da validação N-03)
/// e 99 (id ausente de T11). F2-04: além deste snapshot tipado, toda rejeição
/// compara a cópia integral das entradas do ledger (`ledger_entries`).
pub const IDS: [u32; 8] = [1, 2, 3, 4, 5, 6, 7, 99];

type LedgerRow = (xdr::LedgerKey, xdr::LedgerEntry, Option<u32>);

/// Compara duas cópias integrais. Para cada entrada devolve `Some(false)` se
/// idêntica e `Some(true)` se só o `live_until` mudou de expirado (< `seq`) para
/// vivo, isto é, restauração automática do testutils ao acessar uma entrada
/// arquivada (na rede isso exige RestoreFootprintOp explícito). Qualquer outra
/// diferença omite a entrada do resultado, e o chamador falha.
pub fn auto_restored(a: &[LedgerRow], b: &[LedgerRow], seq: u32) -> std::vec::Vec<bool> {
    if a.len() != b.len() {
        return std::vec::Vec::new();
    }
    a.iter()
        .zip(b)
        .filter_map(|(x, y)| {
            if x == y {
                Some(false)
            } else if x.0 == y.0 && x.1 == y.1 && x.2.is_some_and(|t| t < seq) && y.2.is_some_and(|t| t >= seq) {
                Some(true)
            } else {
                None
            }
        })
        .collect()
}
/// Diferença legível entre duas cópias integrais (chaves alteradas, novas e removidas).
pub fn ledger_diff(a: &[LedgerRow], b: &[LedgerRow]) -> String {
    let mut out = std::vec::Vec::new();
    for x in a {
        match b.iter().find(|y| y.0 == x.0) {
            None => out.push(format!("removida {:?}", x.0)),
            Some(y) if y != x => out.push(format!("alterada {:?} ttl {:?}->{:?} igual_entry={}", x.0, x.2, y.2, x.1 == y.1)),
            _ => {}
        }
    }
    for y in b {
        if !a.iter().any(|x| x.0 == y.0) {
            out.push(format!("nova {:?}", y.0));
        }
    }
    out.join(" | ")
}

/// Cópia integral do armazenamento do host: todas as entradas do ledger
/// (instâncias, persistent, temporary, nonces de credencial e código), com o
/// `live_until` de cada uma, ordenadas pela chave.
pub fn ledger_entries(e: &Env) -> std::vec::Vec<(xdr::LedgerKey, xdr::LedgerEntry, Option<u32>)> {
    let mut v: std::vec::Vec<_> = e
        .to_ledger_snapshot()
        .ledger_entries
        .into_iter()
        .map(|(k, (en, ttl))| (*k, *en, ttl))
        .collect();
    v.sort_by(|a, b| a.0.cmp(&b.0));
    v
}

pub struct Lab {
    pub e: Env,
    pub setup: Setup,
    pub holder: Actor,
    pub holder2: Actor,
    pub issuer: Actor,
    pub nova: Actor,
    pub ember: Actor,
    pub payee: Address,
    pub other: Address,
    pub token: Address,
    pub gate: Address,
    pub exec: Address,
    pub identity: Address,
    nonce: Cell<i64>,
    extra: RefCell<std::vec::Vec<(String, Address)>>,
    /// Sequência fn_call/fn_return da última invocação feita via `with`.
    pub trace: RefCell<std::vec::Vec<String>>,
    /// Evento de erro bruto da última rejeição feita via `with` (F2-04).
    pub raw: RefCell<String>,
}

impl Lab {
    pub fn new(setup: Setup) -> Self {
        Self::build(setup, None)
    }
    pub fn with_max_ttl(setup: Setup, max_ttl: u32) -> Self {
        Self::build(setup, Some(max_ttl))
    }
    fn build(setup: Setup, max_ttl: Option<u32>) -> Self {
        let mut e = Env::default();
        e.set_config(soroban_sdk::testutils::EnvTestConfig { capture_snapshot_at_drop: false, ..Default::default() });
        e.ledger().set_network_id(Sha256::digest(b"Mandate TASK-002 phase 2").into());
        e.ledger().set_sequence_number(10);
        if let Some(m) = max_ttl {
            e.ledger().set_max_entry_ttl(m);
        }
        let holder = Actor::new(&e);
        let holder2 = Actor::new(&e);
        let issuer = Actor::new(&e);
        let nova = Actor::new(&e);
        let ember = Actor::new(&e);
        let payee = Address::generate(&e);
        let other = Address::generate(&e);
        let token = e.register(Shares, ());
        let identity = e.register(Identity, ());
        // N-04: endereço do Executor calculado antes; Gate nasce apontando para ele.
        let exec = predict(&e, &issuer.id, 0x9e);
        let cfg = Config { issuer: issuer.id.clone(), token: token.clone(), executor: exec.clone() };
        let gate = match setup.gate {
            GateKind::Def => e.register(Gate, (cfg,)),
            GateKind::A3 => e.register(GateA3, (cfg,)),
        };
        match setup.exec {
            ExecKind::Def => e.register_at(&exec, Executor, (&gate,)),
            ExecKind::Adv => e.register_at(&exec, ExecAdv, (&gate,)),
            ExecKind::A3 => e.register_at(&exec, ExecA3, (&gate,)),
        };
        e.as_contract(&identity, || {
            for x in [&holder.id, &holder2.id, &payee, &other] {
                e.storage().instance().set(&IdKey::Eligible(x.clone()), &true);
            }
        });
        let max = e.ledger().get().max_entry_ttl;
        let allow_until = 50_000u32.min(10 + max - 2);
        e.as_contract(&token, || {
            RWA::set_compliance(&e, &gate);
            RWA::set_identity_verifier(&e, &identity);
            Base::mint(&e, &holder.id, 1000);
            Base::mint(&e, &holder2.id, 500);
            Base::set_allowance(&e, &holder.id, &exec, 400, allow_until);
            Base::set_allowance(&e, &holder2.id, &exec, 300, allow_until);
        });
        for c in [&token, &exec, &identity, &gate, &holder.id, &holder2.id, &issuer.id, &nova.id, &ember.id] {
            e.as_contract(c, || {
                let t = 100_000u32.min(e.storage().max_ttl());
                e.storage().instance().extend_ttl(t, t)
            });
        }
        let lab = Self {
            e,
            setup,
            holder,
            holder2,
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
            extra: RefCell::new(std::vec::Vec::new()),
            trace: RefCell::new(std::vec::Vec::new()),
            raw: RefCell::new(String::new()),
        };
        assert_eq!(lab.issue(1, &lab.nova, &lab.payee, 200, 1000), Out::Ok);
        assert_eq!(lab.issue(2, &lab.ember, &lab.payee, 200, 1000), Out::Ok);
        lab
    }
    pub fn label(&self) -> &'static str {
        self.setup.label
    }
    /// Nonces de credencial distintos por entrada (escolhidos pelo signatário).
    pub fn n(&self) -> i64 {
        let v = self.nonce.get();
        self.nonce.set(v + 1);
        v
    }
    pub fn g(&self) -> GateClient<'_> {
        GateClient::new(&self.e, &self.gate)
    }
    pub fn x(&self) -> ExecutorClient<'_> {
        ExecutorClient::new(&self.e, &self.exec)
    }
    pub fn adv(&self) -> ExecAdvClient<'_> {
        assert_eq!(self.setup.exec, ExecKind::Adv, "caminho x_* exige Executor adversarial");
        ExecAdvClient::new(&self.e, &self.exec)
    }
    pub fn name(&self, name: &str, a: &Address) {
        self.extra.borrow_mut().push((name.to_string(), a.clone()));
    }
    pub fn names(&self) -> std::vec::Vec<(String, Address)> {
        let mut v: std::vec::Vec<(String, Address)> = [
            ("identity", &self.identity),
            ("executor", &self.exec),
            ("nova", &self.nova.id),
            ("ember", &self.ember.id),
            ("holder2", &self.holder2.id),
            ("holder", &self.holder.id),
            ("issuer", &self.issuer.id),
            ("token", &self.token),
            ("gate", &self.gate),
            ("payee", &self.payee),
            ("other", &self.other),
        ]
        .iter()
        .map(|(n, a)| (n.to_string(), (*a).clone()))
        .collect();
        v.extend(self.extra.borrow().iter().cloned());
        v
    }
    pub fn mandate(&self, agent: &Actor, principal: &Actor, payee: &Address, cap: i128, expires: u32) -> Mandate {
        Mandate { principal: principal.id.clone(), agent: agent.id.clone(), payee: payee.clone(), cap, expires }
    }
    pub fn issue(&self, id: u32, agent: &Actor, payee: &Address, cap: i128, expires: u32) -> Out {
        self.issue_m(id, &self.mandate(agent, &self.holder, payee, cap, expires), &self.holder)
    }
    pub fn issue_m(&self, id: u32, m: &Mandate, principal: &Actor) -> Out {
        let exp = self.e.ledger().sequence() + 400;
        let entries = [
            principal.sign(&self.e, &self.gate, "issue", (id, m).into_val(&self.e), self.n(), exp),
            self.issuer.sign(&self.e, &self.gate, "issue", (id, m).into_val(&self.e), self.n(), exp),
        ];
        self.with(&entries, || self.g().try_issue(&id, m))
    }
    pub fn revoke(&self, id: u32) -> Out {
        self.revoke_by(id, &self.holder)
    }
    pub fn revoke_by(&self, id: u32, principal: &Actor) -> Out {
        let exp = self.e.ledger().sequence() + 400;
        let en = principal.sign(&self.e, &self.gate, "revoke", (id,).into_val(&self.e), self.n(), exp);
        self.with(&[en], || self.g().try_revoke(&id))
    }
    /// Entrada do agente (holder -> `to`), tupla da TASK-001.
    pub fn agent(&self, who: &Actor, id: u32, seq: u32, to: &Address, amount: i128) -> Entry {
        self.agent_full(who, id, seq, &self.holder.id, to, amount, self.e.ledger().sequence() + 400, None)
    }
    /// Entrada do agente com todos os campos controláveis (autorizações cruzadas).
    #[allow(clippy::too_many_arguments)]
    pub fn agent_full(
        &self,
        who: &Actor,
        id: u32,
        seq: u32,
        from: &Address,
        to: &Address,
        amount: i128,
        exp: u32,
        target: Option<(&Address, &Address, &Address)>, // (gate, token, spender)
    ) -> Entry {
        let (gate, token, spender) = target.unwrap_or((&self.gate, &self.token, &self.exec));
        who.sign(
            &self.e,
            gate,
            "transferred",
            agent_args(&self.e, token, spender, id, seq, from, to, amount),
            self.n(),
            exp,
        )
    }
    pub fn snap(&self) -> Snap {
        let s = SharesClient::new(&self.e, &self.token);
        let g = self.g();
        Snap {
            bal: [
                s.balance(&self.holder.id),
                s.balance(&self.holder2.id),
                s.balance(&self.payee),
                s.balance(&self.other),
            ],
            allow: [s.allowance(&self.holder.id, &self.exec), s.allowance(&self.holder2.id, &self.exec)],
            grants: IDS.iter().map(|i| g.grant(i)).collect(),
            states: IDS.iter().map(|i| g.state(i)).collect(),
            ctx: [
                g.ctx(&self.holder.id, &self.payee),
                g.ctx(&self.holder.id, &self.other),
                g.ctx(&self.holder2.id, &self.payee),
            ],
        }
    }
    /// Executa com as entradas dadas; em falha exige estado integral idêntico ao
    /// anterior (inclusive um contexto pré-existente) e devolve a causa raiz.
    pub fn with<T, C: Debug, I: Debug>(
        &self,
        entries: &[Entry],
        f: impl FnOnce() -> Result<Result<T, C>, Result<Error, I>>,
    ) -> Out {
        let before = self.snap();
        let before_ledger = ledger_entries(&self.e);
        self.e.set_auths(entries);
        let r = f();
        *self.trace.borrow_mut() = self.calls(true);
        self.e.set_auths(&[]);
        let out = match r {
            Ok(Ok(_)) => Out::Ok,
            Ok(Err(c)) => Out::Other(format!("conversion {c:?}")),
            Err(Err(i)) => Out::Other(format!("invoke {i:?}")),
            Err(Ok(top)) => {
                *self.raw.borrow_mut() = self.raw_error();
                let out = self.root_cause();
                let structured = root_cause_structured(&self.e, &self.names());
                match &out {
                    Out::Other(_) => assert!(matches!(structured, Out::Other(_)), "{out} x {structured}"),
                    _ => assert_eq!(out, structured, "decodificadores textual e estruturado divergem"),
                }
                check_top(&out, &top);
                out
            }
        };
        if out != Out::Ok {
            assert_eq!(before, self.snap(), "rejeição deve restaurar o estado anterior");
            let after_ledger = ledger_entries(&self.e);
            let restored = auto_restored(&before_ledger, &after_ledger, self.e.ledger().sequence());
            if restored.len() != before_ledger.len().max(after_ledger.len()) {
                panic!("rejeição deve restaurar TODAS as entradas do ledger: {}", ledger_diff(&before_ledger, &after_ledger));
            }
            let n = restored.iter().filter(|r| **r).count();
            if n > 0 {
                println!("EVID | LEDGER | {} | rejeição: {n} entrada(s) arquivada(s) restaurada(s) automaticamente pelo testutils (mesmo conteúdo, só live_until); demais entradas idênticas", self.label());
            }
        }
        out
    }
    pub fn root_cause(&self) -> Out {
        root_cause_in(&self.e, &self.names())
    }
    pub fn raw_error(&self) -> String {
        raw_error_in(&self.e, &self.names())
    }
    pub fn name_of(&self, a: &Address) -> String {
        self.names().into_iter().find(|(_, x)| x == a).map(|(n, _)| n).unwrap_or(format!("{a:?}"))
    }
    pub fn render_args(&self, args: &Vec<Val>) -> String {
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
    pub fn calls(&self, returns: bool) -> std::vec::Vec<String> {
        calls_in(&self.e, &self.names(), returns)
    }
    /// `execute` honesto do holder para `to` (mesma função em todas as variantes).
    pub fn exec(&self, entries: &[Entry], id: u32, to: &Address, amount: i128) -> Out {
        self.exec_from(entries, id, &self.holder.id, to, amount)
    }
    pub fn exec_from(&self, entries: &[Entry], id: u32, from: &Address, to: &Address, amount: i128) -> Out {
        self.with(entries, || self.x().try_execute(&id, from, to, &amount))
    }
    /// Contexto residual de Ember (id 2) em (holder, payee), criado por um Executor
    /// defeituoso; devolve a entrada de Ember assinada ANTES do resíduo.
    pub fn residual(&self) -> (Entry, u64) {
        let presigned = self.agent(&self.ember, 2, 0, &self.payee, 50);
        let n = self.adv().x_stage_only(&2, &self.holder.id, &self.payee, &50);
        let c = self.snap().ctx[0].clone().expect("resíduo presente");
        assert_eq!((c.id, c.amount, c.corr), (2, 50, n));
        (presigned, n)
    }
}


fn key(a: &Address) -> String {
    let s = format!("{a:?}");
    s.trim_start_matches("Contract(").trim_end_matches(')').to_string()
}

pub fn strkeys_to_names(names: &[(String, Address)], mut t: String) -> String {
    for (name, a) in names {
        t = t.replace(&key(a), name);
    }
    t
}

/// Primeiro evento de erro da última invocação raiz (causa raiz). O buffer de
/// diagnóstico é reiniciado a cada invocação raiz. Erros de contrato são
/// atribuídos ao contrato emissor; erros de auth, ao endereço do evento.
pub fn root_cause_in(e: &Env, names: &[(String, Address)]) -> Out {
    let ev = e.host().get_diagnostic_events().unwrap().0;
    for x in ev.iter() {
        let t = format!("{x}");
        if !t.contains("topics:[error, Error(") {
            continue;
        }
        if t.contains("Error(Auth,") {
            for (name, a) in names {
                if t.contains(&key(a)) {
                    return Out::Auth(name.clone());
                }
            }
            return Out::Other(strkeys_to_names(names, t));
        }
        if let Some(i) = t.find("Error(Contract, #") {
            let rest = &t[i + 17..];
            let code: u32 = rest[..rest.find(')').unwrap()].parse().unwrap();
            let emitter = t
                .strip_prefix("[Failed Diagnostic Event (not emitted)] contract:")
                .or_else(|| t.strip_prefix("[Diagnostic Event] contract:"))
                .map(|r| r[..r.find(',').unwrap()].to_string())
                .unwrap_or_default();
            let named = names.iter().find(|(_, a)| key(a) == emitter).map(|(n, _)| n.clone());
            return match (named.as_deref(), code) {
                (Some("gate"), 1..=18) => Out::Gate(GATE_NAMES[(code - 1) as usize]),
                (Some("executor"), 901) => Out::Exec("NotConsumed"),
                (Some("executor"), 902) => Out::Exec("WrongWiring"),
                (Some("token"), _) => Out::Token(code),
                (Some("identity"), _) => Out::Identity(code),
                (Some(n), _) if n.starts_with("caller") => Out::Caller(code),
                _ => Out::Other(format!("Contract(#{code}) emitido por {}", named.unwrap_or(emitter))),
            };
        }
        let i = t.find("Error(").unwrap();
        let err = &t[i..i + t[i..].find(')').unwrap() + 1];
        // Pânico nativo: a mensagem fica num evento de diagnóstico vizinho.
        let msg = ev
            .iter()
            .map(|y| format!("{y}"))
            .find_map(|u| u.find("caught panic '").map(|j| u[j + 14..].split('\'').next().unwrap_or("").to_string()))
            .map(|m| format!("panic '{m}'"))
            .unwrap_or_default();
        return Out::Other(format!("{err} {msg}").trim().to_string());
    }
    Out::Other("sem evento de erro".into())
}

/// Segundo decodificador da causa raiz (F2-04), independente do texto: lê os
/// campos XDR do primeiro evento de diagnóstico `error` (tópico `ScVal::Error`,
/// `contract_id` do emissor e o primeiro `ScVal::Address` dos dados para auth).
pub fn root_cause_structured(e: &Env, names: &[(String, Address)]) -> Out {
    let ev = e.host().get_diagnostic_events().unwrap().0;
    let sc = |a: &Address| -> xdr::ScAddress { a.try_into().unwrap() };
    let name_of = |x: &xdr::ScAddress| names.iter().find(|(_, a)| &sc(a) == x).map(|(n, _)| n.clone());
    fn first_address(v: &xdr::ScVal) -> Option<xdr::ScAddress> {
        match v {
            xdr::ScVal::Address(a) => Some(a.clone()),
            xdr::ScVal::Vec(Some(items)) => items.iter().find_map(first_address),
            _ => None,
        }
    }
    for he in ev.iter() {
        let xdr::ContractEventBody::V0(b) = &he.event.body;
        let t = b.topics.as_slice();
        if t.len() < 2 || t[0] != xdr::ScVal::Symbol("error".try_into().unwrap()) {
            continue;
        }
        let xdr::ScVal::Error(err) = &t[1] else { continue };
        return match err {
            xdr::ScError::Auth(_) => match first_address(&b.data).and_then(|a| name_of(&a)) {
                Some(n) => Out::Auth(n),
                None => Out::Other("auth sem endereço nomeado".into()),
            },
            xdr::ScError::Contract(code) => {
                let emitter = he.event.contract_id.clone().map(xdr::ScAddress::Contract).and_then(|a| name_of(&a));
                match (emitter.as_deref(), *code) {
                    (Some("gate"), 1..=18) => Out::Gate(GATE_NAMES[(*code - 1) as usize]),
                    (Some("executor"), 901) => Out::Exec("NotConsumed"),
                    (Some("executor"), 902) => Out::Exec("WrongWiring"),
                    (Some("token"), c) => Out::Token(c),
                    (Some("identity"), c) => Out::Identity(c),
                    (Some(n), c) if n.starts_with("caller") => Out::Caller(c),
                    _ => Out::Other("contrato".into()),
                }
            }
            _ => Out::Other("outro".into()),
        };
    }
    Out::Other("sem evento de erro".into())
}

/// Terceira conferência, também independente do texto (F2-04): confere a
/// classificação contra o `Error` estruturado devolvido pela invocação raiz
/// (tipo e código). O emissor continua vindo do evento; o código e o tipo, não.
pub fn check_top(out: &Out, top: &Error) {
    use soroban_sdk::xdr::ScErrorType;
    let contract = |c: u32| assert_eq!(*top, Error::from_contract_error(c), "{out} x {top:?}");
    match out {
        Out::Gate(n) => contract(GATE_NAMES.iter().position(|x| x == n).unwrap() as u32 + 1),
        Out::Exec("NotConsumed") => contract(901),
        Out::Exec("WrongWiring") => contract(902),
        Out::Exec(n) => panic!("Executor::{n} sem código"),
        Out::Token(c) | Out::Identity(c) | Out::Caller(c) => contract(*c),
        // Auth em sub-chamada chega à raiz convertido em (Context, InvalidAction).
        Out::Auth(_) => assert!(
            top.is_type(ScErrorType::Auth) || *top == Error::from((ScErrorType::Context, xdr::ScErrorCode::InvalidAction)),
            "{out} x {top:?}"
        ),
        Out::Ok | Out::Other(_) => {}
    }
}

/// Texto bruto do primeiro evento de erro da última invocação raiz, com
/// endereços substituídos por nomes (preservado para os casos críticos, F2-04).
pub fn raw_error_in(e: &Env, names: &[(String, Address)]) -> String {
    let ev = e.host().get_diagnostic_events().unwrap().0;
    ev.iter()
        .map(|x| format!("{x}"))
        .find(|t| t.contains("topics:[error, Error("))
        .map(|t| strkeys_to_names(names, t))
        .unwrap_or_else(|| "sem evento de erro".into())
}

/// Sequência fn_call (e fn_return, se pedido) observada na última invocação raiz.
pub fn calls_in(e: &Env, names: &[(String, Address)], returns: bool) -> std::vec::Vec<String> {
    let diag = e.host().get_diagnostic_events().unwrap().0;
    let mut out = std::vec::Vec::new();
    let mut depth = 0usize;
    for x in diag.iter() {
        let t = format!("{x}");
        if let Some(i) = t.find("topics:[fn_call, ") {
            let body = &t[i + 17..];
            let end = body.find(']').unwrap();
            out.push(format!("{}-> {}", "  ".repeat(depth), strkeys_to_names(names, body[..end].to_string())));
            depth += 1;
        } else if let Some(i) = t.find("topics:[fn_return, ") {
            depth = depth.saturating_sub(1);
            if returns {
                let body = &t[i + 19..];
                let end = body.find(']').unwrap();
                out.push(format!("{}<- {}", "  ".repeat(depth), &body[..end]));
            }
        }
    }
    out
}

pub fn row(id: &str, lab: &Lab, case: &str, out: &Out, expect: Out) {
    println!("ROW | {id:<9} | {:<10} | {case:<62} | {out}", lab.label());
    assert_eq!(out, &expect, "{id} {} {case}", lab.label());
}
