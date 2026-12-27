ℹ️  Loading contract spec from file...
#[soroban_sdk::contractargs(name = "Args")]
#[soroban_sdk::contractclient(name = "Client")]
pub trait Contract {
    fn execute(
        env: soroban_sdk::Env,
        id: u32,
        from: soroban_sdk::Address,
        to: soroban_sdk::Address,
        amount: i128,
    ) -> u64;
    fn __constructor(env: soroban_sdk::Env, gate: soroban_sdk::Address);
}
#[soroban_sdk::contracterror]
#[derive(Debug, Copy, Clone, Eq, PartialEq, Ord, PartialOrd)]
pub enum ExecError {
    NotConsumed = 901,
    WrongWiring = 902,
}

