#[soroban_sdk::contractargs(name = "Args")]
#[soroban_sdk::contractclient(name = "Client")]
pub trait Contract {
    fn ctx(
        env: soroban_sdk::Env,
        from: soroban_sdk::Address,
        to: soroban_sdk::Address,
    ) -> Option<Ctx>;
    fn grant(env: soroban_sdk::Env, id: u32) -> Option<Mandate>;
    fn issue(env: soroban_sdk::Env, id: u32, m: Mandate);
    fn stage(
        env: soroban_sdk::Env,
        id: u32,
        from: soroban_sdk::Address,
        to: soroban_sdk::Address,
        amount: i128,
        corr: u64,
    );
    fn state(env: soroban_sdk::Env, id: u32) -> Option<State>;
    fn config(env: soroban_sdk::Env) -> Config;
    fn revoke(env: soroban_sdk::Env, id: u32);
    fn created(
        env: soroban_sdk::Env,
        to: AccountSnapshot,
        amount: i128,
        token: soroban_sdk::Address,
    );
    fn transferred(
        env: soroban_sdk::Env,
        from: AccountSnapshot,
        to: AccountSnapshot,
        amount: i128,
        kind: TransferKind,
        token: soroban_sdk::Address,
    );
    fn __constructor(env: soroban_sdk::Env, cfg: Config);
}
#[soroban_sdk::contracttype]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct Ctx {
    pub amount: i128,
    pub corr: u64,
    pub id: u32,
    pub ledger: u32,
}
#[soroban_sdk::contracttype]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct State {
    pub last_corr: u64,
    pub revoked: bool,
    pub seq: u32,
    pub spent: i128,
}
#[soroban_sdk::contracttype]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct Config {
    pub executor: soroban_sdk::Address,
    pub issuer: soroban_sdk::Address,
    pub token: soroban_sdk::Address,
}
#[soroban_sdk::contracttype]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct Mandate {
    pub agent: soroban_sdk::Address,
    pub cap: i128,
    pub expires: u32,
    pub payee: soroban_sdk::Address,
    pub principal: soroban_sdk::Address,
}
#[soroban_sdk::contracttype]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct AccountSnapshot {
    pub address: soroban_sdk::Address,
    pub balance: i128,
    pub frozen: i128,
}
#[soroban_sdk::contracttype]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum TransferKind {
    Standard,
    Delegated(soroban_sdk::Address),
    Forced,
    Recovery,
}
#[soroban_sdk::contracterror]
#[derive(Debug, Copy, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum GateError {
    WrongToken = 1,
    UnsupportedKind = 2,
    WrongSpender = 3,
    NoContext = 4,
    StaleContext = 5,
    ContextMismatch = 6,
    UnknownMandate = 7,
    NoState = 8,
    PairMismatch = 9,
    Revoked = 10,
    Expired = 11,
    CapExceeded = 12,
    InvalidAmount = 13,
    Overflow = 14,
    AlreadyIssued = 15,
    InvalidMandate = 16,
    StateExists = 17,
    InvalidConfig = 18,
}
#[soroban_sdk::contractevent(topics = ["mandate_issued"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct MandateIssued {
    #[topic]
    pub id: u32,
    pub v: u32,
    pub expires: u32,
}
#[soroban_sdk::contractevent(topics = ["mandate_revoked"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct MandateRevoked {
    #[topic]
    pub id: u32,
    pub v: u32,
    pub seq: u32,
}
#[soroban_sdk::contractevent(topics = ["mandate_executed"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct MandateExecuted {
    #[topic]
    pub id: u32,
    pub v: u32,
    pub seq_after: u32,
    pub amount: i128,
}

