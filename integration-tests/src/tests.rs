use super::*;
use soroban_sdk::testutils::{Address as _, Ledger, MockAuth, MockAuthInvoke};
struct Lab {
    e: Env,
    token: Address,
    gate: Address,
    exec: Address,
    identity: Address,
    owner: Address,
    payee: Address,
    a: Address,
    b: Address,
}
impl Lab {
    fn new() -> Self {
        let mut e = Env::default();
        e.set_config(soroban_sdk::testutils::EnvTestConfig {
            capture_snapshot_at_drop: false,
            ..Default::default()
        });
        let owner = Address::generate(&e);
        let payee = Address::generate(&e);
        let a = Address::generate(&e);
        let b = Address::generate(&e);
        let token = e.register(Shares, ());
        let identity = e.register(Identity, ());
        let issuer = Address::generate(&e);
        // TASK-002: Router -> Executor, ligado por construtores (sem set_gate).
        let (gate, exec) = deploy_pair(&e, &issuer, &issuer, &token);
        e.as_contract(&identity, || {
            for x in [&owner, &payee] {
                e.storage().instance().set(&IdKey::Eligible(x.clone()), &true);
            }
        });
        e.as_contract(&token, || {
            RWA::set_compliance(&e, &gate);
            RWA::set_identity_verifier(&e, &identity);
            Base::mint(&e, &owner, 1000);
            Base::set_allowance(&e, &owner, &exec, 400, 5000);
        });
        let g = GateClient::new(&e, &gate);
        for (id, agent) in [(1, &a), (2, &b)] {
            let m = Mandate {
                principal: owner.clone(),
                agent: agent.clone(),
                payee: payee.clone(),
                cap: 200,
                expires: 1000,
            };
            let call = MockAuthInvoke {
                contract: &gate,
                fn_name: "issue",
                args: (id as u32, m.clone()).into_val(&e),
                sub_invokes: &[],
            };
            g.mock_auths(&[
                MockAuth {
                    address: &owner,
                    invoke: &call,
                },
                MockAuth {
                    address: &issuer,
                    invoke: &call,
                },
            ])
            .issue(&(id as u32), &m);
        }
        Self {
            e,
            token,
            gate,
            exec,
            identity,
            owner,
            payee,
            a,
            b,
        }
    }
    fn gate(&self) -> GateClient<'_> {
        GateClient::new(&self.e, &self.gate)
    }
    fn state(&self) -> [i128; 7] {
        let s = SharesClient::new(&self.e, &self.token);
        let g = self.gate();
        // TASK-002: sem slot Pending global; nenhum contexto pode restar.
        assert!(g.ctx(&self.owner, &self.payee).is_none());
        let (s1, s2) = (g.state(&1).unwrap(), g.state(&2).unwrap());
        [
            s.balance(&self.owner),
            s.balance(&self.payee),
            s.allowance(&self.owner, &self.exec),
            s1.spent,
            s2.spent,
            s1.seq as i128,
            s2.seq as i128,
        ]
    }
    fn revoke(&self, id: u32) {
        self.gate()
            .mock_auths(&[MockAuth {
                address: &self.owner,
                invoke: &MockAuthInvoke {
                    contract: &self.gate,
                    fn_name: "revoke",
                    args: (id,).into_val(&self.e),
                    sub_invokes: &[],
                },
            }])
            .revoke(&id);
    }
    fn run(
        &self,
        id: u32,
        agent: &Address,
        seq: u32,
        to: &Address,
        n: i128,
        signed_n: i128,
    ) -> bool {
        let before = self.state();
        let args = (
            symbol_short!("move"),
            self.token.clone(),
            self.exec.clone(),
            id,
            seq,
            self.owner.clone(),
            to.clone(),
            signed_n,
        )
            .into_val(&self.e);
        let result = ExecutorClient::new(&self.e, &self.exec)
            .mock_auths(&[MockAuth {
                address: agent,
                invoke: &MockAuthInvoke {
                    contract: &self.gate,
                    fn_name: "transferred",
                    args,
                    sub_invokes: &[],
                },
            }])
            .try_execute(&id, &self.owner, to, &n);
        let Ok(Ok(corr)) = result else {
            assert_eq!(before, self.state(), "denial must roll back");
            return false;
        };
        // TASK-002: em vez de Seen(id)==router, a correlação consumida é a desta execução.
        assert_eq!(self.gate().state(&id).unwrap().last_corr, corr);
        assert!(self.gate().ctx(&self.owner, to).is_none());
        true
    }
}
#[test]
fn same_spender_two_agents_selective_revocation() {
    let f = Lab::new();
    assert!(f.run(1, &f.a, 0, &f.payee, 50, 50));
    assert!(f.run(2, &f.b, 0, &f.payee, 50, 50));
    // Spender compartilhado, conferido diretamente (F2-04): a Config do Gate nomeia
    // este Executor e os dois agentes consumiram a MESMA allowance (owner, exec).
    assert_eq!(f.gate().config().executor, f.exec);
    assert_eq!(f.state()[2], 300, "400 - 50 (agente a) - 50 (agente b) na mesma allowance");
    // Observação auxiliar: correlações distintas (não prova identidade do spender).
    assert_ne!(f.gate().state(&1).unwrap().last_corr, f.gate().state(&2).unwrap().last_corr);
    f.revoke(2);
    assert!(!f.run(2, &f.b, 1, &f.payee, 50, 50));
    assert!(f.run(1, &f.a, 1, &f.payee, 50, 50));
    assert_eq!(f.state(), [850, 150, 250, 100, 50, 2, 1]);
}
#[test]
fn wrong_agent() {
    let f = Lab::new();
    assert!(!f.run(1, &f.b, 0, &f.payee, 50, 50));
}
#[test]
fn amount_substitution() {
    let f = Lab::new();
    assert!(!f.run(1, &f.a, 0, &f.payee, 51, 50));
}
#[test]
fn stale_sequence() {
    let f = Lab::new();
    assert!(f.run(1, &f.a, 0, &f.payee, 50, 50));
    assert!(!f.run(1, &f.a, 0, &f.payee, 50, 50));
}
#[test]
fn eligible_but_out_of_scope() {
    let f = Lab::new();
    let x = Address::generate(&f.e);
    f.e.as_contract(&f.identity, || {
        f.e.storage()
            .instance()
            .set(&IdKey::Eligible(x.clone()), &true)
    });
    assert!(!f.run(1, &f.a, 0, &x, 50, 50));
}
#[test]
fn issuer_can_veto() {
    let f = Lab::new();
    f.e.as_contract(&f.identity, || {
        f.e.storage()
            .instance()
            .remove(&IdKey::Eligible(f.payee.clone()))
    });
    assert!(!f.run(1, &f.a, 0, &f.payee, 50, 50));
}
#[test]
fn expiry_while_allowance_is_live() {
    let f = Lab::new();
    f.e.ledger().set_sequence_number(1001);
    assert_eq!(f.state()[2], 400);
    assert!(!f.run(1, &f.a, 0, &f.payee, 50, 50));
}
#[test]
fn cap_across_transfers() {
    let f = Lab::new();
    assert!(f.run(2, &f.b, 0, &f.payee, 150, 150));
    assert!(!f.run(2, &f.b, 1, &f.payee, 51, 51));
    assert!(f.run(2, &f.b, 1, &f.payee, 50, 50));
}
#[test]
fn missing_agent_authorization() {
    let f = Lab::new();
    let before = f.state();
    f.e.set_auths(&[]);
    assert!(ExecutorClient::new(&f.e, &f.exec)
        .try_execute(&1, &f.owner, &f.payee, &50)
        .is_err());
    assert_eq!(before, f.state());
}
#[test]
fn alternate_spender_with_allowance() {
    let f = Lab::new();
    f.e.as_contract(&f.token, || {
        Base::set_allowance(&f.e, &f.owner, &f.a, 100, 5000)
    });
    let before = f.state();
    let s = SharesClient::new(&f.e, &f.token);
    assert!(s
        .mock_auths(&[MockAuth {
            address: &f.a,
            invoke: &MockAuthInvoke {
                contract: &f.token,
                fn_name: "transfer_from",
                args: (&f.a, &f.owner, &f.payee, 50i128).into_val(&f.e),
                sub_invokes: &[]
            }
        }])
        .try_transfer_from(&f.a, &f.owner, &f.payee, &50)
        .is_err());
    assert_eq!(s.allowance(&f.owner, &f.a), 100);
    assert_eq!(before, f.state());
}
