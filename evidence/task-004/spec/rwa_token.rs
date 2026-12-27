ℹ️  Loading contract spec from file...
#[soroban_sdk::contractargs(name = "Args")]
#[soroban_sdk::contractclient(name = "Client")]
pub trait Contract {
    fn mint(env: soroban_sdk::Env, to: soroban_sdk::Address, amount: i128);
    fn name(env: soroban_sdk::Env) -> soroban_sdk::String;
    fn issuer(env: soroban_sdk::Env) -> soroban_sdk::Address;
    fn symbol(env: soroban_sdk::Env) -> soroban_sdk::String;
    fn approve(
        env: soroban_sdk::Env,
        owner: soroban_sdk::Address,
        spender: soroban_sdk::Address,
        amount: i128,
        live_until_ledger: u32,
    );
    fn balance(env: soroban_sdk::Env, owner: soroban_sdk::Address) -> i128;
    fn decimals(env: soroban_sdk::Env) -> u32;
    fn allowance(
        env: soroban_sdk::Env,
        owner: soroban_sdk::Address,
        spender: soroban_sdk::Address,
    ) -> i128;
    fn compliance(env: soroban_sdk::Env) -> soroban_sdk::Address;
    fn total_supply(env: soroban_sdk::Env) -> i128;
    fn __constructor(
        env: soroban_sdk::Env,
        issuer: soroban_sdk::Address,
        compliance: soroban_sdk::Address,
        identity: soroban_sdk::Address,
        decimals: u32,
        name: soroban_sdk::String,
        symbol: soroban_sdk::String,
    );
    fn transfer_from(
        env: soroban_sdk::Env,
        spender: soroban_sdk::Address,
        from: soroban_sdk::Address,
        to: soroban_sdk::Address,
        amount: i128,
    );
    fn identity_verifier(env: soroban_sdk::Env) -> soroban_sdk::Address;
}
#[soroban_sdk::contracterror]
#[derive(Debug, Copy, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum TokenError {
    InvalidAmount = 4001,
    InvalidConfig = 4002,
}
#[soroban_sdk::contracterror]
#[derive(Debug, Copy, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum PausableError {
    EnforcedPause = 1000,
    ExpectedPause = 1001,
}
#[soroban_sdk::contracterror]
#[derive(Debug, Copy, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum RWAError {
    InsufficientBalance = 300,
    LessThanZero = 301,
    AddressFrozen = 302,
    InsufficientFreeTokens = 303,
    IdentityVerificationFailed = 304,
    ComplianceNotSet = 307,
    OnchainIdNotSet = 308,
    VersionNotSet = 309,
    ClaimTopicsAndIssuersNotSet = 310,
    IdentityRegistryStorageNotSet = 311,
    IdentityVerifierNotSet = 312,
    IdentityMismatch = 313,
    BatchSizeMismatch = 314,
}
#[soroban_sdk::contracterror]
#[derive(Debug, Copy, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum FungibleTokenError {
    InsufficientBalance = 100,
    InsufficientAllowance = 101,
    InvalidLiveUntilLedger = 102,
    LessThanZero = 103,
    MathOverflow = 104,
    UnsetMetadata = 105,
    ExceededCap = 106,
    InvalidCap = 107,
    CapNotSet = 108,
    SACNotSet = 109,
    SACAddressMismatch = 110,
    SACMissingFnParam = 111,
    SACInvalidFnParam = 112,
    UserNotAllowed = 113,
    UserBlocked = 114,
}
#[soroban_sdk::contractevent(topics = ["mint"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct Mint {
    #[topic]
    pub to: soroban_sdk::Address,
    pub amount: i128,
}
#[soroban_sdk::contractevent(topics = ["compliance_set"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct ComplianceSet {
    #[topic]
    pub compliance: soroban_sdk::Address,
}
#[soroban_sdk::contractevent(topics = ["identity_verifier_set"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct IdentityVerifierSet {
    #[topic]
    pub identity_verifier: soroban_sdk::Address,
}
#[soroban_sdk::contractevent(topics = ["approve"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct Approve {
    #[topic]
    pub owner: soroban_sdk::Address,
    #[topic]
    pub spender: soroban_sdk::Address,
    pub amount: i128,
    pub live_until_ledger: u32,
}
#[soroban_sdk::contractevent(topics = ["transfer"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct Transfer {
    #[topic]
    pub from: soroban_sdk::Address,
    #[topic]
    pub to: soroban_sdk::Address,
    pub amount: i128,
}

