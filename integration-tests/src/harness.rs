//! TASK-004 harness: the four contracts deployed at precomputed deterministic
//! addresses and initialized only through constructors, public functions and
//! real authorizations.
//!
//! - `Kind::Native` registers the native contract structs at the predicted
//!   addresses (`register_at`).
//! - `Kind::Wasm` uploads the REAL artifacts built by `stellar contract build`
//!   (`target/wasm32v1-none/release/*.wasm`, or `MANDATE_WASM_DIR`). It
//!   creates each instance with `deployer().with_address(deployer, salt)
//!   .deploy_contract(..)`, authorized by an Ed25519 signature of the deployer
//!   over `CreateContractV2HostFn`. That is the same derivation the network
//!   uses.
//!
//! Every account (deployer, issuer, holders, agents) is an Ed25519 custom
//! account contract with AddressV2 credentials (`set_auths`). Nothing calls
//! `mock_auths`, `mock_all_auths` or `as_contract`. The only exceptions are
//! scenarios labelled "artificial", which write storage directly to reach
//! states the public API cannot (State absent, extreme values).
//!
//! Every rejection compares the typed snapshot AND the full copy of the
//! ledger entries before and after (F2-04).
//!
//! Labels: `native`, `wasm` (the four A9-H contracts are the Wasm artifacts).
//! `wasm+adv` means the Gate, token and identity are Wasm and the adversarial
//! Executor is a native test fixture at the Executor address.
//! `wasm+fixture` means the four contracts are Wasm except the named fixture.
use ed25519_dalek::{Signer, SigningKey};
use mandate_interfaces::{
    agent_args, salt, Config, Ctx, ExecError, GateClient, GateError, IdentityClient, Mandate,
    RwaTokenClient, State, SALT_EXECUTOR, SALT_GATE, SALT_IDENTITY, SALT_TOKEN,
};
use rand_core::OsRng;
use sha2::{Digest, Sha256};
use soroban_sdk::{
    auth::{Context, CustomAccountInterface},
    contract, contracterror, contractimpl, contracttype,
    crypto::Hash,
    panic_with_error, symbol_short,
    testutils::{Address as _, Ledger},
    xdr::{self, SorobanAuthorizationEntry as Entry, WriteXdr},
    Address, BytesN, ContractExecutable, Env, Error, IntoVal, MuxedAddress, String as SString,
    Symbol, TryFromVal, Val, Vec,
};
use std::cell::{Cell, RefCell};
use std::fmt::Debug;
use stellar_tokens::{
    fungible::Base,
    rwa::{
        compliance::{AccountSnapshot, TransferKind},
        RWA,
    },
};

pub const NAME: &str = "Mandate Demo Asset";
pub const SYMBOL: &str = "MDA";
pub const DECIMALS: u32 = 0;
pub const SUPPLY: i128 = 1000;
pub const SUPPLY2: i128 = 500;
pub const ALLOWANCE: i128 = 400;
pub const ALLOWANCE2: i128 = 300;
pub const CAP: i128 = 200;
pub const EXPIRES: u32 = 1000;

// ================================================================ accounts

/// Ed25519 custom account: accepts exactly one authorization context per
/// entry (a contract call or a contract creation), signed by its key.
#[contract]
pub struct Account;
#[contractimpl]
impl Account {
    pub fn __constructor(e: Env, key: BytesN<32>) {
        e.storage().instance().set(&symbol_short!("pk"), &key);
    }
}
#[contractimpl]
impl CustomAccountInterface for Account {
    type Signature = BytesN<64>;
    type Error = soroban_sdk::Error;
    fn __check_auth(e: Env, payload: Hash<32>, sig: BytesN<64>, contexts: Vec<Context>) -> Result<(), Self::Error> {
        assert_eq!(contexts.len(), 1);
        let pk: BytesN<32> = e.storage().instance().get(&symbol_short!("pk")).unwrap();
        e.crypto().ed25519_verify(&pk, &payload.into(), &sig);
        Ok(())
    }
}

pub struct Actor {
    pub id: Address,
    key: SigningKey,
}

impl Actor {
    pub fn new(e: &Env) -> Self {
        let key = SigningKey::generate(&mut OsRng);
        let pk = BytesN::from_array(e, &key.verifying_key().to_bytes());
        Self { id: e.register(Account, (&pk,)), key }
    }

    fn entry(&self, e: &Env, function: xdr::SorobanAuthorizedFunction, nonce: i64, exp: u32, network: [u8; 32]) -> Entry {
        let address: xdr::ScAddress = (&self.id).try_into().unwrap();
        let invocation = xdr::SorobanAuthorizedInvocation { function, sub_invocations: Default::default() };
        let preimage = xdr::HashIdPreimage::SorobanAuthorizationWithAddress(
            xdr::HashIdPreimageSorobanAuthorizationWithAddress {
                network_id: xdr::Hash(network),
                address: address.clone(),
                nonce,
                signature_expiration_ledger: exp,
                invocation: invocation.clone(),
            },
        );
        let _ = e;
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

    /// Entry for `target.name(args)` signed for the current network.
    pub fn sign(&self, e: &Env, target: &Address, name: &str, args: Vec<Val>, nonce: i64, exp: u32) -> Entry {
        self.sign_on(e, target, name, args, nonce, exp, e.ledger().network_id().to_array())
    }

    /// Same, signed for an arbitrary network id (AUTH-13).
    #[allow(clippy::too_many_arguments)]
    pub fn sign_on(&self, e: &Env, target: &Address, name: &str, args: Vec<Val>, nonce: i64, exp: u32, network: [u8; 32]) -> Entry {
        let f = xdr::SorobanAuthorizedFunction::ContractFn(xdr::InvokeContractArgs {
            contract_address: target.try_into().unwrap(),
            function_name: name.try_into().unwrap(),
            args: args.try_into().unwrap(),
        });
        self.entry(e, f, nonce, exp, network)
    }

    /// Deployer authorization for `CreateContractV2HostFn` (Wasm + constructor).
    pub fn sign_create(&self, e: &Env, salt: &BytesN<32>, wasm: &BytesN<32>, args: Vec<Val>, nonce: i64, exp: u32) -> Entry {
        let f = xdr::SorobanAuthorizedFunction::CreateContractV2HostFn(xdr::CreateContractArgsV2 {
            contract_id_preimage: xdr::ContractIdPreimage::Address(xdr::ContractIdPreimageFromAddress {
                address: (&self.id).try_into().unwrap(),
                salt: xdr::Uint256(salt.to_array()),
            }),
            executable: xdr::ContractExecutable::Wasm(xdr::Hash(wasm.to_array())),
            constructor_args: args.try_into().unwrap(),
        });
        self.entry(e, f, nonce, exp, e.ledger().network_id().to_array())
    }
}

// ================================================================ fixtures
// Test-only contracts. None of them is part of the four artifacts.

/// Relay for Wasm creation in the test host. It only calls
/// `deployer().with_address(deployer, salt).deploy_contract(..)`; the deployer
/// still authorizes `CreateContractV2HostFn` with its own signature, and the
/// address derivation (deployer, salt) is the one the network uses. Reason:
/// in soroban-env-host 28.0.2 testutils, checking a native custom account
/// during a creation started outside any invocation frame panics with
/// "RefCell already mutably borrowed"; inside a frame it works. On the
/// network the deployer account submits `CreateContractV2` directly.
#[contract]
pub struct Launcher;
#[contractimpl]
impl Launcher {
    pub fn create(e: Env, deployer: Address, wasm: BytesN<32>, salt: BytesN<32>, args: Vec<Val>) -> Address {
        e.deployer().with_address(deployer, salt).deploy_contract(ContractExecutable::Wasm(wasm), args)
    }
}

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum FixtureError {
    Rejected = 7001,
}

/// Compliance that consumes nothing (models "callback missing", AT-10).
#[contract]
pub struct NoopCompliance;
#[contractimpl]
impl NoopCompliance {
    pub fn transferred(_e: Env, _f: AccountSnapshot, _t: AccountSnapshot, _a: i128, _k: TransferKind, _tk: Address) {}
    pub fn created(_e: Env, _t: AccountSnapshot, _a: i128, _tk: Address) {}
}

/// Compliance that rejects every mint (MINT-04).
#[contract]
pub struct RejectCompliance;
#[contractimpl]
impl RejectCompliance {
    pub fn created(e: Env, _t: AccountSnapshot, _a: i128, _tk: Address) {
        panic_with_error!(&e, FixtureError::Rejected);
    }
}

/// Token fixture with the OpenZeppelin paths the real token does NOT expose
/// (direct `transfer`, `forced_transfer`, `recover_balance`), used only to
/// show that the Gate rejects Standard, Forced and Recovery (AT-14).
#[contract]
pub struct FixtureToken;
#[contractimpl]
impl FixtureToken {
    pub fn __constructor(e: Env, compliance: Address, identity: Address) {
        RWA::set_compliance(&e, &compliance);
        RWA::set_identity_verifier(&e, &identity);
    }
    /// Fixture: balance without the `created` hook.
    pub fn seed(e: Env, to: Address, amount: i128) {
        Base::mint(&e, &to, amount);
    }
    pub fn transfer(e: Env, from: Address, to: Address, amount: i128) {
        RWA::transfer(&e, &from, &MuxedAddress::from(to), amount);
    }
    pub fn forced(e: Env, from: Address, to: Address, amount: i128) {
        RWA::forced_transfer(&e, &from, &to, amount);
    }
    pub fn recover(e: Env, old: Address, new: Address) -> bool {
        RWA::recover_balance(&e, &old, &new)
    }
    pub fn balance(e: Env, owner: Address) -> i128 {
        Base::balance(&e, &owner)
    }
}

#[contracttype]
#[derive(Clone)]
pub enum FixKey {
    Recovery(Address),
}

/// Identity fixture for `FixtureToken`: everyone eligible, one recovery pair.
#[contract]
pub struct FixtureIdentity;
#[contractimpl]
impl FixtureIdentity {
    pub fn __constructor(e: Env, old: Address, new: Address) {
        e.storage().instance().set(&FixKey::Recovery(old), &new);
    }
    pub fn verify_identity(_e: Env, _account: Address) {}
    pub fn recovery_target(e: Env, old: Address) -> Option<Address> {
        e.storage().instance().get(&FixKey::Recovery(old))
    }
}

// ================================================================ artifacts

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Kind {
    Native,
    Wasm,
}
impl Kind {
    pub fn label(self) -> &'static str {
        match self {
            Kind::Native => "native",
            Kind::Wasm => "wasm",
        }
    }
}

pub struct Artifact {
    pub file: std::string::String,
    pub bytes: std::vec::Vec<u8>,
    pub sha256: std::string::String,
}

pub fn wasm_dir() -> std::path::PathBuf {
    match std::env::var("MANDATE_WASM_DIR") {
        Ok(d) => d.into(),
        Err(_) => repo_root().join("target/wasm32v1-none/release"),
    }
}

/// Reads a real artifact. Fails with an explicit message if it was not built.
pub fn artifact(name: &str) -> Artifact {
    artifact_in(&wasm_dir(), name)
}

/// Reads a real artifact from an explicit directory (e.g. a versioned
/// interface package under `dist/`).
pub fn artifact_in(dir: &std::path::Path, name: &str) -> Artifact {
    let path = dir.join(format!("{name}.wasm"));
    let bytes = std::fs::read(&path).unwrap_or_else(|_| {
        panic!("artefato Wasm ausente: {} (rode `stellar contract build --locked`)", path.display())
    });
    let sha256 = Sha256::digest(&bytes).iter().map(|b| format!("{b:02x}")).collect();
    Artifact { file: format!("{name}.wasm"), bytes, sha256 }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Code {
    Identity,
    Gate,
    Executor,
    Token,
}
impl Code {
    pub fn wasm(self) -> &'static str {
        match self {
            Code::Identity => "demo_identity",
            Code::Gate => "mandate_gate",
            Code::Executor => "executor",
            Code::Token => "rwa_token",
        }
    }
}

// ================================================================ outcomes

#[derive(Debug, Clone, PartialEq)]
pub enum Out {
    Ok,
    Gate(GateError),
    Exec(ExecError),
    /// Contract error emitted by the token (own or OpenZeppelin code).
    Token(u32),
    Identity(u32),
    Fixture(u32),
    Caller(u32),
    /// Host authorization failure, with the address carried by the event.
    Auth(std::string::String),
    /// Host error that is neither a contract nor an auth error (e.g. MissingValue).
    Host(std::string::String),
    Other(std::string::String),
}

pub fn token_err(code: u32) -> &'static str {
    match code {
        100 => "InsufficientBalance",
        101 => "InsufficientAllowance",
        102 => "InvalidLiveUntilLedger",
        103 => "LessThanZero",
        302 => "AddressFrozen",
        303 => "InsufficientFreeTokens",
        1000 => "EnforcedPause",
        4001 => "InvalidAmount",
        4002 => "InvalidConfig",
        _ => "?",
    }
}

impl std::fmt::Display for Out {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Out::Ok => write!(f, "Ok"),
            Out::Gate(x) => write!(f, "Gate::{x:?}"),
            Out::Exec(x) => write!(f, "Executor::{x:?}"),
            Out::Token(c) => write!(f, "Token(#{c} {})", token_err(*c)),
            Out::Identity(c) => write!(f, "Identity(#{c} NotEligible)"),
            Out::Fixture(c) => write!(f, "Fixture(#{c})"),
            Out::Caller(c) => write!(f, "Caller(#{c})"),
            Out::Auth(w) => write!(f, "Auth({w})"),
            Out::Host(s) | Out::Other(s) => write!(f, "{s}"),
        }
    }
}

pub fn auth(w: &str) -> Out {
    Out::Auth(w.into())
}

fn gate_err(code: u32) -> Option<GateError> {
    use GateError::*;
    [
        WrongToken, UnsupportedKind, WrongSpender, NoContext, StaleContext, ContextMismatch,
        UnknownMandate, NoState, PairMismatch, Revoked, Expired, CapExceeded, InvalidAmount, Overflow,
        AlreadyIssued, InvalidMandate, StateExists, InvalidConfig,
    ]
    .into_iter()
    .find(|x| *x as u32 == code)
}

/// Root cause read from the XDR fields of the first diagnostic `error` event
/// (independent of any text formatting): topic `ScVal::Error`, the emitter's
/// `contract_id` for contract errors, the first `ScVal::Address` of the data
/// for auth errors.
pub fn root_cause(e: &Env, names: &[(std::string::String, Address)]) -> Out {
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
                None => Out::Other(format!("auth sem endereço nomeado: {:?}", b.data)),
            },
            xdr::ScError::Contract(code) => {
                let emitter = he.event.contract_id.clone().map(xdr::ScAddress::Contract).and_then(|a| name_of(&a));
                match (emitter.as_deref(), *code) {
                    (Some(g), c) if g.starts_with("gate") && gate_err(c).is_some() => Out::Gate(gate_err(c).unwrap()),
                    (Some(x), 901) if x.starts_with("executor") => Out::Exec(ExecError::NotConsumed),
                    (Some(x), 902) if x.starts_with("executor") => Out::Exec(ExecError::WrongWiring),
                    (Some(t), c) if t.starts_with("token") => Out::Token(c),
                    (Some("identity"), c) => Out::Identity(c),
                    (Some(n), c) if n.starts_with("fixture") => Out::Fixture(c),
                    (Some(n), c) if n.starts_with("caller") => Out::Caller(c),
                    (n, c) => Out::Other(format!("Contract(#{c}) emitido por {}", n.unwrap_or("?"))),
                }
            }
            other => Out::Host(format!("{:?}", Error::from(other.clone()))),
        };
    }
    Out::Other("sem evento de erro".into())
}

/// Raw text of the first error event (preserved for critical cases).
pub fn raw_error(e: &Env, names: &[(std::string::String, Address)]) -> std::string::String {
    let ev = e.host().get_diagnostic_events().unwrap().0;
    let mut t = ev
        .iter()
        .map(|x| format!("{x}"))
        .find(|t| t.contains("topics:[error, Error("))
        .unwrap_or_else(|| "sem evento de erro".into());
    for (n, a) in names {
        let k = format!("{a:?}");
        t = t.replace(k.trim_start_matches("Contract(").trim_end_matches(')'), n);
    }
    t
}

/// Cross-check against the structured error returned by the root invocation.
/// Auth failures inside a sub-call reach the root as (Context, InvalidAction).
pub fn check_top(out: &Out, top: &Error) {
    use soroban_sdk::xdr::{ScErrorCode, ScErrorType};
    let contract = |c: u32| assert_eq!(*top, Error::from_contract_error(c), "{out} x {top:?}");
    match out {
        Out::Gate(x) => contract(*x as u32),
        Out::Exec(x) => contract(*x as u32),
        Out::Token(c) | Out::Identity(c) | Out::Fixture(c) | Out::Caller(c) => contract(*c),
        Out::Auth(_) => assert!(
            top.is_type(ScErrorType::Auth) || *top == Error::from((ScErrorType::Context, ScErrorCode::InvalidAction)),
            "{out} x {top:?}"
        ),
        _ => {}
    }
}

/// Sequence of fn_call (and fn_return) observed in the last root invocation.
pub fn calls(e: &Env, names: &[(std::string::String, Address)], returns: bool) -> std::vec::Vec<std::string::String> {
    let diag = e.host().get_diagnostic_events().unwrap().0;
    let mut out = std::vec::Vec::new();
    let mut depth = 0usize;
    let rename = |mut t: std::string::String| {
        for (n, a) in names {
            let k = format!("{a:?}");
            t = t.replace(k.trim_start_matches("Contract(").trim_end_matches(')'), n);
        }
        t
    };
    for x in diag.iter() {
        let t = format!("{x}");
        if let Some(i) = t.find("topics:[fn_call, ") {
            let body = &t[i + 17..];
            out.push(format!("{}-> {}", "  ".repeat(depth), rename(body[..body.find(']').unwrap()].to_string())));
            depth += 1;
        } else if let Some(i) = t.find("topics:[fn_return, ") {
            depth = depth.saturating_sub(1);
            if returns {
                let body = &t[i + 19..];
                out.push(format!("{}<- {}", "  ".repeat(depth), &body[..body.find(']').unwrap()]));
            }
        }
    }
    out
}

// ================================================================ ledger copy

pub type LedgerRow = (xdr::LedgerKey, xdr::LedgerEntry, Option<u32>);

/// Full copy of the host storage (every ledger entry with its `live_until`).
pub fn ledger_entries(e: &Env) -> std::vec::Vec<LedgerRow> {
    let mut v: std::vec::Vec<_> = e.to_ledger_snapshot().ledger_entries.into_iter().map(|(k, (en, ttl))| (*k, *en, ttl)).collect();
    v.sort_by(|a, b| a.0.cmp(&b.0));
    v
}

/// `Some(n)`: identical except for `n` entries the testutils auto-restored
/// (same content, `live_until` from expired to live). `None`: other change.
pub fn same_ledger(a: &[LedgerRow], b: &[LedgerRow], seq: u32) -> Option<usize> {
    if a.len() != b.len() {
        return None;
    }
    let mut restored = 0;
    for (x, y) in a.iter().zip(b) {
        if x == y {
            continue;
        }
        if x.0 == y.0 && x.1 == y.1 && x.2.is_some_and(|t| t < seq) && y.2.is_some_and(|t| t >= seq) {
            restored += 1;
        } else {
            return None;
        }
    }
    Some(restored)
}

/// Contract instance as stored in the ledger (executable + instance storage),
/// read from the full ledger copy, without `as_contract`.
pub fn instance(e: &Env, a: &Address) -> Option<xdr::ScContractInstance> {
    let target: xdr::ScAddress = a.try_into().unwrap();
    ledger_entries(e).into_iter().find_map(|(k, en, _)| match (&k, &en.data) {
        (xdr::LedgerKey::ContractData(kd), xdr::LedgerEntryData::ContractData(d))
            if kd.contract == target && kd.key == xdr::ScVal::LedgerKeyContractInstance =>
        {
            match &d.val {
                xdr::ScVal::ContractInstance(i) => Some(i.clone()),
                _ => None,
            }
        }
        _ => None,
    })
}

/// Hex SHA-256 of the Wasm executable installed at `a` (`None` for a native
/// test contract, whose instance carries no Wasm hash in testutils).
pub fn code_hash(e: &Env, a: &Address) -> Option<std::string::String> {
    match instance(e, a)?.executable {
        xdr::ContractExecutable::Wasm(h) => {
            let hex: std::string::String = h.0.iter().map(|b| format!("{b:02x}")).collect();
            // testutils registers native contracts with an all-zero placeholder hash
            if h.0 == [0u8; 32] { None } else { Some(hex) }
        }
        _ => None,
    }
}

/// Value stored under `key` in the instance storage of `a`.
pub fn instance_value<K: IntoVal<Env, Val>>(e: &Env, a: &Address, key: K) -> Option<xdr::ScVal> {
    let k = xdr::ScVal::try_from_val(e, &key.into_val(e)).unwrap();
    let st = instance(e, a)?.storage?;
    st.iter().find(|en| en.key == k).map(|en| en.val.clone())
}

pub fn sc<T: IntoVal<Env, Val>>(e: &Env, v: T) -> xdr::ScVal {
    xdr::ScVal::try_from_val(e, &v.into_val(e)).unwrap()
}

// ================================================================ deployment

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Exec {
    /// The definitive Executor (native struct or Wasm artifact).
    Real,
    /// Test-only adversarial Executor (`adversary::ExecAdv`, always native).
    Adversarial,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Compliance {
    /// The token's compliance is the Gate (normal deployment).
    Gate,
    /// The token's compliance is `NoopCompliance` (callback missing, AT-10).
    Noop,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub struct Opts {
    pub exec: Exec,
    pub compliance: Compliance,
    /// Eligibility, mint, approve and issue of ids 1 and 2.
    pub bootstrap: bool,
    /// TASK-005: only `holder` is eligible and funded (total_supply = 1000);
    /// `holder2` gets neither eligibility, balance nor allowance.
    pub single_holder: bool,
    /// Artifact directory, relative to the repository root (Wasm only).
    /// `None` = `MANDATE_WASM_DIR` or `target/wasm32v1-none/release`.
    pub wasm_dir: Option<&'static str>,
    /// Network passphrase of the local host (network id = SHA-256 of it).
    pub network: &'static str,
}
pub const LOCAL_NETWORK: &str = "Mandate TASK-004 local";
impl Default for Opts {
    fn default() -> Self {
        Self { exec: Exec::Real, compliance: Compliance::Gate, bootstrap: true, single_holder: false, wasm_dir: None, network: LOCAL_NETWORK }
    }
}

/// Repository root (the workspace root).
/// Read at run time (cargo sets CARGO_MANIFEST_DIR for test binaries), so the
/// absolute build path is not embedded in the test executables (R1 note on
/// executable hashes).
pub fn repo_root() -> std::path::PathBuf {
    std::env::var_os("CARGO_MANIFEST_DIR")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from("integration-tests"))
        .join("..")
}

#[derive(Debug, Clone, PartialEq)]
pub struct Snap {
    /// holder, holder2, payee, other
    pub bal: [i128; 4],
    pub supply: i128,
    /// (holder, exec), (holder2, exec), (holder, spender2)
    pub allow: [i128; 3],
    pub grants: std::vec::Vec<Option<Mandate>>,
    pub states: std::vec::Vec<Option<State>>,
    /// (holder, payee), (holder, other), (holder2, payee)
    pub ctx: [Option<Ctx>; 3],
    /// holder, holder2, payee, other
    pub eligible: [bool; 4],
}
pub const IDS: [u32; 5] = [1, 2, 3, 4, 99];
impl Snap {
    pub fn st(&self, id: u32) -> State {
        self.states[IDS.iter().position(|x| *x == id).unwrap()].clone().unwrap()
    }
}

pub struct Demo {
    pub e: Env,
    pub kind: Kind,
    pub opts: Opts,
    pub deployer: Actor,
    pub issuer: Actor,
    pub holder: Actor,
    pub holder2: Actor,
    pub nova: Actor,
    pub ember: Actor,
    pub spender2: Actor,
    pub payee: Address,
    pub other: Address,
    /// Predicted addresses: identity, gate, executor, token.
    pub predicted: [Address; 4],
    pub identity: Address,
    pub gate: Address,
    pub exec: Address,
    pub token: Address,
    /// Wasm hashes uploaded to the host (Wasm only), by artifact name.
    pub uploaded: RefCell<std::vec::Vec<(std::string::String, BytesN<32>, std::string::String)>>,
    nonce: Cell<i64>,
    extra: RefCell<std::vec::Vec<(std::string::String, Address)>>,
    pub raw: RefCell<std::string::String>,
    pub trace: RefCell<std::vec::Vec<std::string::String>>,
    pub auths: RefCell<std::vec::Vec<(Address, soroban_sdk::testutils::AuthorizedInvocation)>>,
    /// Contract events CONFIRMED by the last invocation made via `with`
    /// (`Env::events().all()`: excludes events of failed calls).
    pub events: RefCell<std::vec::Vec<xdr::ContractEvent>>,
    /// Contract events of failed calls in that invocation (not emitted).
    pub failed_events: Cell<usize>,
    /// Confirmed contract events of the last `with`, with stream metadata.
    pub last: RefCell<std::vec::Vec<RawEvent>>,
    /// Every confirmed contract event of every root invocation made via
    /// `with` since the deployment (bootstrap included), in stream order.
    pub feed: RefCell<std::vec::Vec<RawEvent>>,
    /// Monotonic, unique order of root invocations made via `with`.
    pub tx_order: Cell<u64>,
}

pub fn new_env(network: &[u8]) -> Env {
    let mut e = Env::default();
    e.set_config(soroban_sdk::testutils::EnvTestConfig { capture_snapshot_at_drop: false, ..Default::default() });
    e.ledger().set_network_id(Sha256::digest(network).into());
    e.ledger().set_sequence_number(10);
    e
}

impl Demo {
    pub fn new(kind: Kind) -> Self {
        Self::deploy(kind, Opts::default())
    }

    /// Deploys the four contracts in the mandatory order
    /// Identity -> Gate -> Executor -> Token, at the predicted addresses, and
    /// (if `bootstrap`) runs the public bootstrap. Every step must succeed.
    pub fn deploy(kind: Kind, opts: Opts) -> Self {
        let d = Self::predict(kind, opts);
        let i = d.create(Code::Identity, SALT_IDENTITY, (d.issuer.id.clone(),).into_val(&d.e));
        assert_eq!(i, Ok(d.identity.clone()));
        let g = d.create(Code::Gate, SALT_GATE, (d.config(),).into_val(&d.e));
        assert_eq!(g, Ok(d.gate.clone()));
        let x = match opts.exec {
            Exec::Real => d.create(Code::Executor, SALT_EXECUTOR, (d.gate.clone(),).into_val(&d.e)),
            Exec::Adversarial => {
                d.e.register_at(&d.exec, crate::adversary::ExecAdv, (d.gate.clone(),));
                Ok(d.exec.clone())
            }
        };
        assert_eq!(x, Ok(d.exec.clone()));
        let compliance = match opts.compliance {
            Compliance::Gate => d.gate.clone(),
            Compliance::Noop => {
                let n = d.e.register(NoopCompliance, ());
                d.name("fixture-noop", &n);
                n
            }
        };
        let t = d.create(Code::Token, SALT_TOKEN, d.token_args(&d.issuer.id, &compliance, &d.identity));
        assert_eq!(t, Ok(d.token.clone()));
        if opts.bootstrap {
            d.bootstrap();
        }
        d
    }

    /// Environment, accounts and predicted addresses; nothing deployed yet
    /// (except the Wasm upload). Used directly by the initialization tests.
    pub fn predict(kind: Kind, opts: Opts) -> Self {
        let e = new_env(opts.network.as_bytes());
        let deployer = Actor::new(&e);
        let at = |label: &str| e.deployer().with_address(deployer.id.clone(), salt(&e, label)).deployed_address();
        let predicted = [at(SALT_IDENTITY), at(SALT_GATE), at(SALT_EXECUTOR), at(SALT_TOKEN)];
        let d = Self {
            issuer: Actor::new(&e),
            holder: Actor::new(&e),
            holder2: Actor::new(&e),
            nova: Actor::new(&e),
            ember: Actor::new(&e),
            spender2: Actor::new(&e),
            payee: Address::generate(&e),
            other: Address::generate(&e),
            identity: predicted[0].clone(),
            gate: predicted[1].clone(),
            exec: predicted[2].clone(),
            token: predicted[3].clone(),
            predicted,
            deployer,
            kind,
            opts,
            uploaded: RefCell::new(std::vec::Vec::new()),
            nonce: Cell::new(1000),
            extra: RefCell::new(std::vec::Vec::new()),
            raw: RefCell::new(std::string::String::new()),
            trace: RefCell::new(std::vec::Vec::new()),
            auths: RefCell::new(std::vec::Vec::new()),
            events: RefCell::new(std::vec::Vec::new()),
            failed_events: Cell::new(0),
            last: RefCell::new(std::vec::Vec::new()),
            feed: RefCell::new(std::vec::Vec::new()),
            tx_order: Cell::new(0),
            e,
        };
        if kind == Kind::Wasm {
            let dir = match opts.wasm_dir {
                Some(d) => repo_root().join(d),
                None => wasm_dir(),
            };
            for c in [Code::Identity, Code::Gate, Code::Executor, Code::Token] {
                let a = artifact_in(&dir, c.wasm());
                let h = d.e.deployer().upload_contract_wasm(soroban_sdk::Bytes::from_slice(&d.e, &a.bytes));
                let hex: std::string::String = h.to_array().iter().map(|b| format!("{b:02x}")).collect();
                assert_eq!(hex, a.sha256, "hash registrado no host = SHA-256 dos bytes lidos");
                d.uploaded.borrow_mut().push((c.wasm().into(), h, a.sha256));
            }
        }
        d
    }

    pub fn label(&self) -> std::string::String {
        let base = self.kind.label();
        match (self.opts.exec, self.opts.compliance) {
            (Exec::Adversarial, _) => format!("{base}+adv"),
            (_, Compliance::Noop) => format!("{base}+fixture"),
            _ => base.into(),
        }
    }

    pub fn config(&self) -> Config {
        Config { issuer: self.issuer.id.clone(), token: self.token.clone(), executor: self.exec.clone() }
    }

    pub fn token_args(&self, issuer: &Address, compliance: &Address, identity: &Address) -> Vec<Val> {
        (
            issuer.clone(),
            compliance.clone(),
            identity.clone(),
            DECIMALS,
            SString::from_str(&self.e, NAME),
            SString::from_str(&self.e, SYMBOL),
        )
            .into_val(&self.e)
    }

    pub fn launcher(&self) -> Address {
        if let Some((_, a)) = self.extra.borrow().iter().find(|(n, _)| n == "launcher") {
            return a.clone();
        }
        let a = self.e.register(Launcher, ());
        self.name("launcher", &a);
        a
    }

    pub fn wasm_hash(&self, c: Code) -> BytesN<32> {
        self.uploaded.borrow().iter().find(|(n, _, _)| n == c.wasm()).map(|(_, h, _)| h.clone()).unwrap()
    }

    /// Creates `code` at the address derived from (deployer, salt(label)).
    /// Wasm: signed `CreateContractV2HostFn` + `deploy_contract`. Native:
    /// `register_at` of the native struct at the same address. A constructor
    /// failure is caught and returned with its root cause.
    pub fn create(&self, code: Code, label: &str, args: Vec<Val>) -> Result<Address, Out> {
        let s = salt(&self.e, label);
        let at = self.e.deployer().with_address(self.deployer.id.clone(), s.clone()).deployed_address();
        if !self.names().iter().any(|(_, a)| a == &at) {
            let base = match code {
                Code::Identity => "identity",
                Code::Gate => "gate",
                Code::Executor => "executor",
                Code::Token => "token",
            };
            self.name(&format!("{base}@{label}"), &at);
        }
        let launcher = if self.kind == Kind::Wasm { Some(self.launcher()) } else { None };
        let before = ledger_entries(&self.e);
        let r = self.create_raw(code, &s, &at, args, launcher);
        if r.is_err() {
            // W-03: a failed creation leaves no instance and no other change.
            assert!(instance(&self.e, &at).is_none(), "criação falhou mas a instância existe");
            let mut after = ledger_entries(&self.e);
            if self.kind == Kind::Native {
                // testutils: native `register_at` writes a placeholder
                // ContractCode entry before running the constructor and does
                // not undo it when the constructor fails. Tolerated only here,
                // only for ContractCode keys that did not exist before.
                let added: std::vec::Vec<_> = after.iter().filter(|x| !before.iter().any(|y| y.0 == x.0)).map(|x| x.0.clone()).collect();
                assert!(added.iter().all(|k| matches!(k, xdr::LedgerKey::ContractCode(_))), "criação nativa falhou e criou entradas: {added:?}");
                after.retain(|x| !added.contains(&x.0));
            }
            assert!(
                same_ledger(&before, &after, self.e.ledger().sequence()) == Some(0),
                "criação falhou e alterou o ledger: {} -> {} entradas",
                before.len(),
                after.len()
            );
        }
        r
    }

    fn create_raw(&self, code: Code, s: &BytesN<32>, at: &Address, args: Vec<Val>, launcher: Option<Address>) -> Result<Address, Out> {
        let at = at.clone();
        if let Some(launcher) = launcher {
            let h = self.wasm_hash(code);
            let entry = self.deployer.sign_create(&self.e, s, &h, args.clone(), self.n(), self.e.ledger().sequence() + 100);
            self.e.set_auths(&[entry]);
            let r = LauncherClient::new(&self.e, &launcher).try_create(&self.deployer.id, &h, s, &args);
            *self.trace.borrow_mut() = self.calls(true);
            *self.auths.borrow_mut() = self.e.auths();
            self.e.set_auths(&[]);
            return match r {
                Ok(Ok(a)) => {
                    assert_eq!(a, at, "endereço criado = endereço previsto");
                    Ok(a)
                }
                Ok(Err(c)) => Err(Out::Other(format!("conversion {c:?}"))),
                Err(Err(i)) => Err(Out::Other(format!("invoke {i:?}"))),
                Err(Ok(top)) => {
                    *self.raw.borrow_mut() = raw_error(&self.e, &self.names());
                    let out = self.root_cause();
                    // A constructor failure crosses the create host function and
                    // reaches the root as (Context, InvalidAction); the emitter
                    // and the code still come from the structured event.
                    use soroban_sdk::xdr::{ScErrorCode, ScErrorType};
                    if top != Error::from((ScErrorType::Context, ScErrorCode::InvalidAction)) {
                        check_top(&out, &top);
                    }
                    Err(out)
                }
            };
        }
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| match self.kind {
            Kind::Wasm => unreachable!(),
            Kind::Native => match code {
                Code::Identity => self.e.register_at(&at, demo_identity::DemoIdentity, args.clone()),
                Code::Gate => self.e.register_at(&at, mandate_gate::MandateGate, args.clone()),
                Code::Executor => self.e.register_at(&at, ::executor::Executor, args.clone()),
                Code::Token => self.e.register_at(&at, rwa_token::RwaToken, args.clone()),
            },
        }));
        self.e.set_auths(&[]);
        match r {
            Ok(a) => {
                assert_eq!(a, at, "endereço criado = endereço previsto");
                Ok(a)
            }
            Err(_) => Err(self.root_cause()),
        }
    }

    // ------------------------------------------------------------ bootstrap

    pub fn allow_until(&self) -> u32 {
        let max = self.e.ledger().get().max_entry_ttl;
        (self.e.ledger().sequence() + 50_000).min(self.e.ledger().sequence() + max - 2)
    }

    /// Public bootstrap (TASK-004-PLAN §8 steps 6–9), every step with real
    /// authorization: eligibility by the admin, mint by the issuer, approve by
    /// each holder, issue by holder + issuer.
    pub fn bootstrap(&self) {
        let single = self.opts.single_holder;
        for a in [&self.holder.id, &self.holder2.id, &self.payee, &self.other] {
            if single && a == &self.holder2.id {
                continue;
            }
            assert_eq!(self.set_eligible(&self.issuer, a, true), Out::Ok);
        }
        assert_eq!(self.mint(&self.issuer, &self.holder.id, SUPPLY), Out::Ok);
        if !single {
            assert_eq!(self.mint(&self.issuer, &self.holder2.id, SUPPLY2), Out::Ok);
        }
        let until = self.allow_until();
        assert_eq!(self.approve(&self.holder, &self.exec, ALLOWANCE, until), Out::Ok);
        if !single {
            assert_eq!(self.approve(&self.holder2, &self.exec, ALLOWANCE2, until), Out::Ok);
        }
        assert_eq!(self.issue(1, &self.nova, &self.payee, CAP, EXPIRES), Out::Ok);
        assert_eq!(self.issue(2, &self.ember, &self.payee, CAP, EXPIRES), Out::Ok);
    }

    pub fn n(&self) -> i64 {
        let v = self.nonce.get();
        self.nonce.set(v + 1);
        v
    }
    pub fn exp(&self) -> u32 {
        self.e.ledger().sequence() + 400
    }
    pub fn g(&self) -> GateClient<'_> {
        GateClient::new(&self.e, &self.gate)
    }
    pub fn x(&self) -> mandate_interfaces::ExecutorClient<'_> {
        mandate_interfaces::ExecutorClient::new(&self.e, &self.exec)
    }
    pub fn t(&self) -> RwaTokenClient<'_> {
        RwaTokenClient::new(&self.e, &self.token)
    }
    pub fn id(&self) -> IdentityClient<'_> {
        IdentityClient::new(&self.e, &self.identity)
    }
    pub fn adv(&self) -> crate::adversary::ExecAdvClient<'_> {
        assert_eq!(self.opts.exec, Exec::Adversarial);
        crate::adversary::ExecAdvClient::new(&self.e, &self.exec)
    }

    pub fn set_eligible(&self, admin: &Actor, account: &Address, eligible: bool) -> Out {
        let en = admin.sign(&self.e, &self.identity, "set_eligible", (account.clone(), eligible).into_val(&self.e), self.n(), self.exp());
        self.with(&[en], || self.id().try_set_eligible(account, &eligible))
    }
    pub fn mint(&self, signer: &Actor, to: &Address, amount: i128) -> Out {
        let en = signer.sign(&self.e, &self.token, "mint", (to.clone(), amount).into_val(&self.e), self.n(), self.exp());
        self.with(&[en], || self.t().try_mint(to, &amount))
    }
    pub fn approve(&self, owner: &Actor, spender: &Address, amount: i128, until: u32) -> Out {
        let en = owner.sign(&self.e, &self.token, "approve", (owner.id.clone(), spender.clone(), amount, until).into_val(&self.e), self.n(), self.exp());
        self.with(&[en], || self.t().try_approve(&owner.id, spender, &amount, &until))
    }
    pub fn mandate(&self, agent: &Actor, principal: &Actor, payee: &Address, cap: i128, expires: u32) -> Mandate {
        Mandate { principal: principal.id.clone(), agent: agent.id.clone(), payee: payee.clone(), cap, expires }
    }
    pub fn issue(&self, id: u32, agent: &Actor, payee: &Address, cap: i128, expires: u32) -> Out {
        self.issue_by(id, &self.mandate(agent, &self.holder, payee, cap, expires), Some(&self.holder), Some(&self.issuer))
    }
    pub fn issue_by(&self, id: u32, m: &Mandate, principal: Option<&Actor>, issuer: Option<&Actor>) -> Out {
        let args: Vec<Val> = (id, m.clone()).into_val(&self.e);
        let entries: std::vec::Vec<Entry> = [principal, issuer]
            .into_iter()
            .flatten()
            .map(|a| a.sign(&self.e, &self.gate, "issue", args.clone(), self.n(), self.exp()))
            .collect();
        self.with(&entries, || self.g().try_issue(&id, m))
    }
    pub fn revoke(&self, id: u32, principal: &Actor) -> Out {
        let en = principal.sign(&self.e, &self.gate, "revoke", (id,).into_val(&self.e), self.n(), self.exp());
        self.with(&[en], || self.g().try_revoke(&id))
    }
    /// Agent entry over the TASK-001 tuple, from `holder` to `to`.
    pub fn agent(&self, who: &Actor, id: u32, seq: u32, to: &Address, amount: i128) -> Entry {
        self.agent_from(who, id, seq, &self.holder.id, to, amount)
    }
    pub fn agent_from(&self, who: &Actor, id: u32, seq: u32, from: &Address, to: &Address, amount: i128) -> Entry {
        self.agent_nonce(who, id, seq, from, to, amount, self.n())
    }
    /// Agent entry with an explicit credential nonce (host nonce, G6).
    #[allow(clippy::too_many_arguments)]
    pub fn agent_nonce(&self, who: &Actor, id: u32, seq: u32, from: &Address, to: &Address, amount: i128, nonce: i64) -> Entry {
        let args = agent_args(&self.e, &self.token, &self.exec, id, seq, from, to, amount);
        who.sign(&self.e, &self.gate, "transferred", args, nonce, self.exp())
    }
    pub fn exec(&self, entries: &[Entry], id: u32, to: &Address, amount: i128) -> Out {
        self.exec_from(entries, id, &self.holder.id, to, amount)
    }
    pub fn exec_from(&self, entries: &[Entry], id: u32, from: &Address, to: &Address, amount: i128) -> Out {
        self.with(entries, || self.x().try_execute(&id, from, to, &amount))
    }
    /// Residue of Ember (id 2) on (holder, payee) left by the adversarial
    /// Executor; returns Ember's entry signed BEFORE the residue and its corr.
    pub fn residual(&self) -> (Entry, u64) {
        let presigned = self.agent(&self.ember, 2, 0, &self.payee, 50);
        let n = self.adv().x_stage_only(&2, &self.holder.id, &self.payee, &50);
        let c = self.snap().ctx[0].clone().expect("resíduo presente");
        assert_eq!((c.id, c.amount, c.corr), (2, 50, n));
        (presigned, n)
    }

    // ------------------------------------------------------------ observation

    pub fn name(&self, n: &str, a: &Address) {
        self.extra.borrow_mut().push((n.into(), a.clone()));
    }
    pub fn names(&self) -> std::vec::Vec<(std::string::String, Address)> {
        let mut v: std::vec::Vec<(std::string::String, Address)> = [
            ("identity", &self.identity),
            ("gate", &self.gate),
            ("executor", &self.exec),
            ("token", &self.token),
            ("deployer", &self.deployer.id),
            ("issuer", &self.issuer.id),
            ("holder", &self.holder.id),
            ("holder2", &self.holder2.id),
            ("nova", &self.nova.id),
            ("ember", &self.ember.id),
            ("spender2", &self.spender2.id),
            ("payee", &self.payee),
            ("other", &self.other),
        ]
        .iter()
        .map(|(n, a)| (n.to_string(), (*a).clone()))
        .collect();
        v.extend(self.extra.borrow().iter().cloned());
        v
    }
    pub fn name_of(&self, a: &Address) -> std::string::String {
        self.names().into_iter().find(|(_, x)| x == a).map(|(n, _)| n).unwrap_or(format!("{a:?}"))
    }
    pub fn root_cause(&self) -> Out {
        root_cause(&self.e, &self.names())
    }
    pub fn calls(&self, returns: bool) -> std::vec::Vec<std::string::String> {
        calls(&self.e, &self.names(), returns)
    }

    pub fn snap(&self) -> Snap {
        let t = self.t();
        let g = self.g();
        let i = self.id();
        let acc = [&self.holder.id, &self.holder2.id, &self.payee, &self.other];
        Snap {
            bal: acc.map(|a| t.balance(a)),
            supply: t.total_supply(),
            allow: [
                t.allowance(&self.holder.id, &self.exec),
                t.allowance(&self.holder2.id, &self.exec),
                t.allowance(&self.holder.id, &self.spender2.id),
            ],
            grants: IDS.iter().map(|x| g.grant(x)).collect(),
            states: IDS.iter().map(|x| g.state(x)).collect(),
            ctx: [g.ctx(&self.holder.id, &self.payee), g.ctx(&self.holder.id, &self.other), g.ctx(&self.holder2.id, &self.payee)],
            eligible: acc.map(|a| i.is_eligible(a)),
        }
    }

    /// Runs `f` with the given entries. On failure requires the typed snapshot
    /// AND every ledger entry to be identical to before (including a
    /// pre-existing context), and returns the root cause, cross-checked
    /// against the structured top-level error.
    pub fn with<T, C: Debug, I: Debug>(&self, entries: &[Entry], f: impl FnOnce() -> Result<Result<T, C>, Result<Error, I>>) -> Out {
        let before = self.snap();
        let before_ledger = ledger_entries(&self.e);
        self.e.set_auths(entries);
        let r = f();
        *self.events.borrow_mut() = {
            use soroban_sdk::testutils::Events as _;
            self.e.events().all().events().to_vec()
        };
        self.failed_events.set(
            self.e
                .host()
                .get_events()
                .unwrap()
                .0
                .iter()
                .filter(|h| h.failed_call && h.event.type_ == xdr::ContractEventType::Contract)
                .count(),
        );
        self.record_stream();
        *self.trace.borrow_mut() = self.calls(true);
        *self.auths.borrow_mut() = self.e.auths();
        let out = match r {
            Ok(Ok(_)) => Out::Ok,
            Ok(Err(c)) => Out::Other(format!("conversion {c:?}")),
            Err(Err(i)) => Out::Other(format!("invoke {i:?}")),
            Err(Ok(top)) => {
                *self.raw.borrow_mut() = raw_error(&self.e, &self.names());
                let out = self.root_cause();
                check_top(&out, &top);
                out
            }
        };
        self.e.set_auths(&[]);
        if out != Out::Ok {
            assert_eq!(before, self.snap(), "rejeição deve restaurar o estado anterior");
            let after_ledger = ledger_entries(&self.e);
            match same_ledger(&before_ledger, &after_ledger, self.e.ledger().sequence()) {
                Some(0) => {}
                Some(n) => println!("EVID | LEDGER | {} | rejeição: {n} entrada(s) arquivada(s) restaurada(s) automaticamente pelo testutils (mesmo conteúdo, só live_until)", self.label()),
                None => panic!("rejeição deve restaurar TODAS as entradas do ledger"),
            }
        }
        out
    }

    /// Invokes `name()` (no arguments) on `a`, with the same rollback checks.
    pub fn invoke(&self, a: &Address, name: &str) -> Out {
        self.with(&[], || self.e.try_invoke_contract::<Val, Error>(a, &Symbol::new(&self.e, name), Vec::new(&self.e)))
    }

    /// Resources of the last root invocation (testutils metering).
    pub fn cost(&self) -> Cost {
        let r = self.e.cost_estimate().resources();
        Cost {
            instr: r.instructions,
            mem: r.mem_bytes,
            read_entries: r.disk_read_entries + r.memory_read_entries,
            write_entries: r.write_entries,
            read_bytes: r.disk_read_bytes,
            write_bytes: r.write_bytes,
            events_bytes: r.contract_events_size_bytes,
            fee: self.e.cost_estimate().fee().total,
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Cost {
    pub instr: i64,
    pub mem: i64,
    pub read_entries: u32,
    pub write_entries: u32,
    pub read_bytes: u32,
    pub write_bytes: u32,
    pub events_bytes: u32,
    pub fee: i64,
}

/// Host error for a function the contract does not export: the native test
/// host reports it in the Context class, the Wasm VM in the WasmVm class.
pub fn missing(k: Kind) -> Out {
    match k {
        Kind::Native => Out::Host("Error(Context, MissingValue)".into()),
        Kind::Wasm => Out::Host("Error(WasmVm, MissingValue)".into()),
    }
}

pub fn row(id: &str, d: &Demo, case: &str, out: &Out, expect: Out) {
    println!("ROW | {id:<9} | {:<14} | {case:<66} | {out}", d.label());
    assert_eq!(out, &expect, "{id} {} {case}", d.label());
}

/// Generates `<name>_native` and `<name>_wasm` from one scenario body
/// `fn(Kind)`. The suffix makes it explicit which kind each test ran.
#[macro_export]
macro_rules! both {
    ($name:ident, $body:expr) => {
        mod $name {
            use super::*;
            #[test]
            fn native() {
                ($body)($crate::harness::Kind::Native)
            }
            #[test]
            fn wasm() {
                ($body)($crate::harness::Kind::Wasm)
            }
        }
    };
}

// ================================================================ canonical ABI

/// Canonical type name of a spec type (complete, recursive).
pub fn spec_type(t: &xdr::ScSpecTypeDef) -> std::string::String {
    use xdr::ScSpecTypeDef as T;
    match t {
        T::Val => "Val".into(),
        T::Bool => "bool".into(),
        T::Void => "()".into(),
        T::Error => "Error".into(),
        T::U32 => "u32".into(),
        T::I32 => "i32".into(),
        T::U64 => "u64".into(),
        T::I64 => "i64".into(),
        T::Timepoint => "Timepoint".into(),
        T::Duration => "Duration".into(),
        T::U128 => "u128".into(),
        T::I128 => "i128".into(),
        T::U256 => "U256".into(),
        T::I256 => "I256".into(),
        T::Bytes => "Bytes".into(),
        T::String => "String".into(),
        T::Symbol => "Symbol".into(),
        T::Address => "Address".into(),
        T::MuxedAddress => "MuxedAddress".into(),
        T::Option(o) => format!("Option<{}>", spec_type(&o.value_type)),
        T::Result(r) => format!("Result<{}, {}>", spec_type(&r.ok_type), spec_type(&r.error_type)),
        T::Vec(v) => format!("Vec<{}>", spec_type(&v.element_type)),
        T::Map(m) => format!("Map<{}, {}>", spec_type(&m.key_type), spec_type(&m.value_type)),
        T::Tuple(t) => format!("({})", t.value_types.iter().map(spec_type).collect::<std::vec::Vec<_>>().join(", ")),
        T::BytesN(b) => format!("BytesN<{}>", b.n),
        T::Udt(u) => u.name.to_utf8_string_lossy(),
    }
}

/// Canonical, complete and sorted rendering of a Wasm `contractspecv0`:
/// every function (arguments and return), struct (fields), union (cases),
/// enum, error enum (codes) and event (topics, parameters, location, data
/// format). One line per entry; documentation strings are excluded.
pub fn abi_canonical(wasm: &[u8]) -> std::vec::Vec<std::string::String> {
    use xdr::{ScSpecEntry as E, ScSpecEventDataFormat as F, ScSpecEventParamLocationV0 as L, ScSpecUdtUnionCaseV0 as U};
    let entries = soroban_spec::read::from_wasm(wasm).expect("contractspecv0");
    let mut out: std::vec::Vec<std::string::String> = entries
        .iter()
        .map(|en| match en {
            E::FunctionV0(f) => {
                let args: std::vec::Vec<_> = f.inputs.iter().map(|i| format!("{}: {}", i.name.to_utf8_string_lossy(), spec_type(&i.type_))).collect();
                let ret: std::vec::Vec<_> = f.outputs.iter().map(spec_type).collect();
                format!("fn {}({}) -> {}", f.name.0.to_utf8_string_lossy(), args.join(", "), if ret.is_empty() { "()".into() } else { ret.join(", ") })
            }
            E::UdtStructV0(x) => {
                let fields: std::vec::Vec<_> = x.fields.iter().map(|f| format!("{}: {}", f.name.to_utf8_string_lossy(), spec_type(&f.type_))).collect();
                format!("struct {} {{ {} }}", x.name.to_utf8_string_lossy(), fields.join(", "))
            }
            E::UdtUnionV0(x) => {
                let cases: std::vec::Vec<_> = x
                    .cases
                    .iter()
                    .map(|c| match c {
                        U::VoidV0(v) => v.name.to_utf8_string_lossy(),
                        U::TupleV0(t) => format!("{}({})", t.name.to_utf8_string_lossy(), t.type_.iter().map(spec_type).collect::<std::vec::Vec<_>>().join(", ")),
                    })
                    .collect();
                format!("union {} {{ {} }}", x.name.to_utf8_string_lossy(), cases.join(" | "))
            }
            E::UdtEnumV0(x) => {
                let cases: std::vec::Vec<_> = x.cases.iter().map(|c| format!("{} = {}", c.name.to_utf8_string_lossy(), c.value)).collect();
                format!("enum {} {{ {} }}", x.name.to_utf8_string_lossy(), cases.join(", "))
            }
            E::UdtErrorEnumV0(x) => {
                let cases: std::vec::Vec<_> = x.cases.iter().map(|c| format!("{} = {}", c.name.to_utf8_string_lossy(), c.value)).collect();
                format!("error {} {{ {} }}", x.name.to_utf8_string_lossy(), cases.join(", "))
            }
            E::EventV0(x) => {
                let topics: std::vec::Vec<_> = x.prefix_topics.iter().map(|t| t.0.to_utf8_string_lossy()).collect();
                let params: std::vec::Vec<_> = x
                    .params
                    .iter()
                    .map(|p| {
                        let at = match p.location {
                            L::TopicList => "topic",
                            L::Data => "data",
                        };
                        format!("{}: {} @{at}", p.name.to_utf8_string_lossy(), spec_type(&p.type_))
                    })
                    .collect();
                let fmt = match x.data_format {
                    F::SingleValue => "single-value",
                    F::Vec => "vec",
                    F::Map => "map",
                };
                format!("event {} topics [{}] params [{}] data {fmt}", x.name.0.to_utf8_string_lossy(), topics.join(", "), params.join(", "))
            }
        })
        .collect();
    out.sort();
    out
}

// ================================================================ events (TASK-005, R1)

/// The only event payload schema version this consumer accepts (R1-03).
pub const SUPPORTED_EVENT_V: u32 = 1;

/// A Gate event decoded strictly from its XDR fields.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub enum GateEvent {
    Issued { id: u32, v: u32, expires: u32 },
    Revoked { id: u32, v: u32, seq: u32 },
    Executed { id: u32, v: u32, seq_after: u32, amount: i128 },
}
impl GateEvent {
    pub fn id(&self) -> u32 {
        match self {
            GateEvent::Issued { id, .. } | GateEvent::Revoked { id, .. } | GateEvent::Executed { id, .. } => *id,
        }
    }
    pub fn name(&self) -> &'static str {
        match self {
            GateEvent::Issued { .. } => "mandate_issued",
            GateEvent::Revoked { .. } => "mandate_revoked",
            GateEvent::Executed { .. } => "mandate_executed",
        }
    }
}

fn sym(v: &xdr::ScVal) -> Option<std::string::String> {
    match v {
        xdr::ScVal::Symbol(s) => Some(s.0.to_utf8_string_lossy()),
        _ => None,
    }
}

/// Strict decoder of a Gate event (R1-03): topics exactly
/// `[Symbol(known name), U32(id)]`; data a map with EXACTLY the keys of that
/// event, each with its exact type; `v == SUPPORTED_EVENT_V`. Anything else is
/// rejected with the reason (unknown version, name, shape or type).
pub fn decode_gate_event(topics: &[xdr::ScVal], data: &xdr::ScVal) -> Result<GateEvent, std::string::String> {
    if topics.len() != 2 {
        return Err(format!("tópicos: {} (esperado 2)", topics.len()));
    }
    let name = sym(&topics[0]).ok_or("tópico 0 não é Symbol")?;
    let id = match &topics[1] {
        xdr::ScVal::U32(x) => *x,
        t => return Err(format!("tópico 1 não é U32: {t:?}")),
    };
    let xdr::ScVal::Map(Some(m)) = data else { return Err("dados não são map".into()) };
    let mut fields: std::vec::Vec<(std::string::String, xdr::ScVal)> = std::vec::Vec::new();
    for en in m.iter() {
        fields.push((sym(&en.key).ok_or("chave do map não é Symbol")?, en.val.clone()));
    }
    let keys: std::vec::Vec<&str> = fields.iter().map(|(k, _)| k.as_str()).collect();
    let u32_of = |k: &str| -> Result<u32, std::string::String> {
        match fields.iter().find(|(n, _)| n == k).map(|(_, v)| v) {
            Some(xdr::ScVal::U32(x)) => Ok(*x),
            Some(v) => Err(format!("{k}: tipo {v:?} (esperado U32)")),
            None => Err(format!("{k} ausente")),
        }
    };
    let v = u32_of("v")?;
    if v != SUPPORTED_EVENT_V {
        return Err(format!("versão de esquema não suportada: v={v}"));
    }
    match name.as_str() {
        "mandate_issued" if keys == ["expires", "v"] => Ok(GateEvent::Issued { id, v, expires: u32_of("expires")? }),
        "mandate_revoked" if keys == ["seq", "v"] => Ok(GateEvent::Revoked { id, v, seq: u32_of("seq")? }),
        "mandate_executed" if keys == ["amount", "seq_after", "v"] => {
            let amount = match fields.iter().find(|(n, _)| n == "amount").map(|(_, v)| v) {
                Some(xdr::ScVal::I128(p)) => ((p.hi as i128) << 64) | (p.lo as i128),
                Some(v) => return Err(format!("amount: tipo {v:?} (esperado I128)")),
                None => return Err("amount ausente".into()),
            };
            Ok(GateEvent::Executed { id, v, seq_after: u32_of("seq_after")?, amount })
        }
        "mandate_issued" | "mandate_revoked" | "mandate_executed" => Err(format!("{name}: chaves {keys:?} fora do esquema")),
        other => Err(format!("evento desconhecido: {other}")),
    }
}

/// Position of an event in the confirmed stream: (ledger, order of the
/// transaction, ORIGINAL index of the event inside the transaction, counting
/// every contract event of that transaction, the token's included).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Cursor {
    pub ledger: u32,
    pub tx_order: u64,
    pub index: u32,
}

/// A confirmed contract event with its stream metadata. In the local host the
/// transaction hash is a LAB value (SHA-256 of network id, ledger and order):
/// unique and stable inside one run, not a network transaction hash.
#[derive(Debug, Clone, PartialEq)]
pub struct RawEvent {
    pub network: [u8; 32],
    pub cursor: Cursor,
    pub tx_hash: [u8; 32],
    pub contract: xdr::ScAddress,
    pub type_: xdr::ContractEventType,
    pub emitter: std::string::String,
    pub name: std::string::String,
    pub topics: std::vec::Vec<xdr::ScVal>,
    pub data: xdr::ScVal,
}
impl RawEvent {
    /// Data map keys in stored order, or empty if the data is not a map.
    pub fn keys(&self) -> std::vec::Vec<std::string::String> {
        match &self.data {
            xdr::ScVal::Map(Some(m)) => m.iter().map(|en| sym(&en.key).unwrap_or_else(|| format!("{:?}", en.key))).collect(),
            _ => std::vec::Vec::new(),
        }
    }
    /// Contains an address anywhere in topics or data (minimal-data check).
    pub fn has_address(&self) -> bool {
        fn any(v: &xdr::ScVal) -> bool {
            match v {
                xdr::ScVal::Address(_) => true,
                xdr::ScVal::Vec(Some(x)) => x.iter().any(any),
                xdr::ScVal::Map(Some(m)) => m.iter().any(|e| any(&e.key) || any(&e.val)),
                _ => false,
            }
        }
        self.topics.iter().any(any) || any(&self.data)
    }
    pub fn gate(&self) -> Result<GateEvent, std::string::String> {
        decode_gate_event(&self.topics, &self.data)
    }
}

pub fn sc_address(a: &Address) -> xdr::ScAddress {
    a.try_into().unwrap()
}

impl Demo {
    /// Network id of this host.
    pub fn network_id(&self) -> [u8; 32] {
        self.e.ledger().network_id().to_array()
    }

    /// Records the confirmed events of the root invocation that just ran,
    /// with a new unique order and the original index of each event.
    fn record_stream(&self) {
        let order = self.tx_order.get() + 1;
        self.tx_order.set(order);
        let network = self.network_id();
        let ledger = self.e.ledger().sequence();
        let mut h = Sha256::new();
        h.update(network);
        h.update(ledger.to_be_bytes());
        h.update(order.to_be_bytes());
        let tx_hash: [u8; 32] = h.finalize().into();
        let names = self.names();
        let rows: std::vec::Vec<RawEvent> = self
            .events
            .borrow()
            .iter()
            .enumerate()
            .filter_map(|(i, ev)| {
                let contract = xdr::ScAddress::Contract(ev.contract_id.clone()?);
                let emitter = names.iter().find(|(_, x)| sc_address(x) == contract).map(|(n, _)| n.clone()).unwrap_or_else(|| "?".into());
                let xdr::ContractEventBody::V0(b) = &ev.body;
                Some(RawEvent {
                    network,
                    cursor: Cursor { ledger, tx_order: order, index: i as u32 },
                    tx_hash,
                    contract,
                    type_: ev.type_,
                    emitter,
                    name: b.topics.first().and_then(sym).unwrap_or_else(|| "?".into()),
                    topics: b.topics.to_vec(),
                    data: b.data.clone(),
                })
            })
            .collect();
        self.feed.borrow_mut().extend(rows.iter().cloned());
        *self.last.borrow_mut() = rows;
    }

    /// Confirmed events of the last `with`, in emission order.
    pub fn raw_events(&self) -> std::vec::Vec<RawEvent> {
        self.last.borrow().clone()
    }

    /// Confirmed events of the last `with` emitted by THIS Demo's Gate (exact
    /// address, R1-03), strictly decoded. Panics on a schema violation.
    pub fn gate_events(&self) -> std::vec::Vec<GateEvent> {
        let gate = sc_address(&self.gate);
        self.raw_events()
            .into_iter()
            .filter(|r| r.contract == gate)
            .map(|r| r.gate().unwrap_or_else(|e| panic!("evento do Gate fora do esquema: {e}: {r:?}")))
            .collect()
    }

    /// Feed length, to delimit what one or more calls confirmed.
    pub fn feed_len(&self) -> usize {
        self.feed.borrow().len()
    }
}

/// Event source of the tests: pages of the confirmed stream of ALL contracts,
/// strictly after `after`, `limit` events per page (like a cursor-based event
/// query). A page boundary may split a transaction.
pub fn source_page(feed: &[RawEvent], after: Option<Cursor>, limit: usize) -> std::vec::Vec<RawEvent> {
    feed.iter().filter(|r| after.is_none_or(|c| r.cursor > c)).take(limit).cloned().collect()
}

/// Identity of an event, for deduplication: (network, exact contract,
/// transaction hash, original index in the transaction).
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct EventKey {
    pub network: [u8; 32],
    pub contract: std::vec::Vec<u8>,
    pub tx_hash: [u8; 32],
    pub index: u32,
}
impl EventKey {
    pub fn of(r: &RawEvent) -> Self {
        Self { network: r.network, contract: r.contract.to_xdr(xdr::Limits::none()).unwrap(), tx_hash: r.tx_hash, index: r.cursor.index }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Row {
    pub cursor: Cursor,
    pub key: EventKey,
    pub event: GateEvent,
}

/// LABORATORY indexer (R1-02). It validates the semantics a consumer needs
/// (binding to one network and one Gate address, per-event deduplication,
/// strict schema, cursor order, checkpoint and resume, reconciliation with the
/// views), over the local host stream. It is NOT a network indexer: no
/// persistence, no RPC, no reorg handling or retention policy. Operational
/// persistence on the network belongs to TASK-007.
#[derive(Debug, Clone)]
pub struct Indexer {
    pub network: [u8; 32],
    pub gate: xdr::ScAddress,
    pub rows: std::vec::Vec<Row>,
    /// Events from this network and Gate rejected by the schema.
    pub rejected: std::vec::Vec<(Cursor, std::string::String)>,
    /// Events of other networks or contracts (not indexed).
    pub ignored: usize,
    /// Highest cursor processed (resume point).
    pub checkpoint: Option<Cursor>,
}
impl Indexer {
    pub fn new(network: [u8; 32], gate: &Address) -> Self {
        Self { network, gate: sc_address(gate), rows: std::vec::Vec::new(), rejected: std::vec::Vec::new(), ignored: 0, checkpoint: None }
    }
    /// Ingests one batch (a page). Idempotent per event: the same key with the
    /// same content is a duplicate; the same key with different content is an
    /// inconsistency (error). Returns (added, duplicates).
    pub fn ingest(&mut self, batch: &[RawEvent]) -> Result<(usize, usize), std::string::String> {
        let (mut added, mut dup) = (0, 0);
        for r in batch {
            self.checkpoint = Some(self.checkpoint.map_or(r.cursor, |c| c.max(r.cursor)));
            if r.network != self.network || r.contract != self.gate || r.type_ != xdr::ContractEventType::Contract {
                self.ignored += 1;
                continue;
            }
            let event = match r.gate() {
                Ok(e) => e,
                Err(e) => {
                    self.rejected.push((r.cursor, e));
                    continue;
                }
            };
            let key = EventKey::of(r);
            if let Some(old) = self.rows.iter().find(|x| x.key == key) {
                if old.event == event && old.cursor == r.cursor {
                    dup += 1;
                    continue;
                }
                return Err(format!("duplicata inconsistente em {:?}: {:?} x {:?}", r.cursor, old.event, event));
            }
            self.rows.push(Row { cursor: r.cursor, key, event });
            added += 1;
        }
        self.rows.sort_by_key(|x| x.cursor);
        Ok((added, dup))
    }
    /// Pulls the whole source page by page from the checkpoint.
    pub fn sync(&mut self, feed: &[RawEvent], page: usize) -> Result<usize, std::string::String> {
        let mut pages = 0;
        loop {
            let batch = source_page(feed, self.checkpoint, page);
            if batch.is_empty() {
                return Ok(pages);
            }
            self.ingest(&batch)?;
            pages += 1;
        }
    }
    pub fn by_id(&self, id: u32) -> std::vec::Vec<GateEvent> {
        self.rows.iter().filter(|r| r.event.id() == id).map(|r| r.event.clone()).collect()
    }
    pub fn count(&self, name: &str) -> usize {
        self.rows.iter().filter(|r| r.event.name() == name).count()
    }
    /// Reconciliation of one mandate with the views (R1-03), in cursor order:
    /// exactly one `mandate_issued`, first, with `expires == Grant.expires`;
    /// then `mandate_executed` with `seq_after` = 1, 2, … without gaps, sum of
    /// amounts = `State.spent`, last `seq_after` = `State.seq`; at most one
    /// `mandate_revoked`, with `seq` = executions before it, terminal (nothing
    /// after it), present if and only if `State.revoked`.
    pub fn reconcile(&self, id: u32, grant: &Mandate, st: &State) -> Result<(), std::string::String> {
        reconcile_history(&self.by_id(id), id, grant, st)
    }
}

/// Reconciliation rules of `Indexer::reconcile`, on an explicit history.
pub fn reconcile_history(ev: &[GateEvent], id: u32, grant: &Mandate, st: &State) -> Result<(), std::string::String> {
    let mut it = ev.iter();
    match it.next() {
        Some(GateEvent::Issued { expires, .. }) if *expires == grant.expires => {}
        Some(GateEvent::Issued { expires, .. }) => return Err(format!("id {id}: expires {expires} != Grant.expires {}", grant.expires)),
        other => return Err(format!("id {id}: primeiro evento não é mandate_issued: {other:?}")),
    }
    let (mut seq, mut spent, mut revoked) = (0u32, 0i128, false);
    for e in it {
        if revoked {
            return Err(format!("id {id}: evento após a revogação terminal: {e:?}"));
        }
        match e {
            GateEvent::Issued { .. } => return Err(format!("id {id}: segundo mandate_issued")),
            GateEvent::Executed { seq_after, amount, .. } => {
                if *seq_after != seq + 1 {
                    return Err(format!("id {id}: seq_after {seq_after} após {seq} (lacuna ou repetição)"));
                }
                seq = *seq_after;
                spent += amount;
            }
            GateEvent::Revoked { seq: s, .. } => {
                if *s != seq {
                    return Err(format!("id {id}: mandate_revoked com seq {s}, execuções {seq}"));
                }
                revoked = true;
            }
        }
    }
    if (seq, spent, revoked) != (st.seq, st.spent, st.revoked) {
        return Err(format!("id {id}: eventos (seq {seq}, spent {spent}, revoked {revoked}) != State ({}, {}, {})", st.seq, st.spent, st.revoked));
    }
    Ok(())
}
