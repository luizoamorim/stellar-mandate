ℹ️  Loading contract spec from file...
#[soroban_sdk::contractargs(name = "Args")]
#[soroban_sdk::contractclient(name = "Client")]
pub trait Contract {
    fn admin(env: soroban_sdk::Env) -> soroban_sdk::Address;
    fn is_eligible(env: soroban_sdk::Env, account: soroban_sdk::Address) -> bool;
    fn set_eligible(
        env: soroban_sdk::Env,
        account: soroban_sdk::Address,
        eligible: bool,
    );
    fn __constructor(env: soroban_sdk::Env, admin: soroban_sdk::Address);
    fn verify_identity(env: soroban_sdk::Env, account: soroban_sdk::Address);
}
#[soroban_sdk::contracterror]
#[derive(Debug, Copy, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum IdentityError {
    NotEligible = 1,
}
#[soroban_sdk::contractevent(topics = ["eligibility_changed"])]
#[derive(Debug, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub struct EligibilityChanged {
    #[topic]
    pub account: soroban_sdk::Address,
    pub eligible: bool,
}

