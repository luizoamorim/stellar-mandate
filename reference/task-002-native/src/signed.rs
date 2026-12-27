// Independent test fixture using ephemeral signing keys. No network or wallet.
use super::*;
use ed25519_dalek::{Signer, SigningKey};
use rand_core::OsRng;
use sha2::{Digest, Sha256};
use soroban_sdk::{
    auth::{Context, CustomAccountInterface},
    crypto::Hash,
    testutils::{Address as _, Ledger},
    xdr::{self, SorobanAuthorizationEntry as Entry, WriteXdr},
    BytesN, Val, Vec,
};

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
struct Actor {
    id: Address,
    key: SigningKey,
}
impl Actor {
    fn new(e: &Env) -> Self {
        let key = SigningKey::generate(&mut OsRng);
        let pk = BytesN::from_array(e, &key.verifying_key().to_bytes());
        Self {
            id: e.register(LocalAccount, (&pk,)),
            key,
        }
    }
    fn sign(&self, e: &Env, target: &Address, name: &str, args: Vec<Val>, nonce: i64) -> Entry {
        let address: xdr::ScAddress = (&self.id).try_into().unwrap();
        let invocation = xdr::SorobanAuthorizedInvocation {
            function: xdr::SorobanAuthorizedFunction::ContractFn(xdr::InvokeContractArgs {
                contract_address: target.try_into().unwrap(),
                function_name: name.try_into().unwrap(),
                args: args.try_into().unwrap(),
            }),
            sub_invocations: Default::default(),
        };
        let signature_expiration_ledger = 500;
        let preimage = xdr::HashIdPreimage::SorobanAuthorizationWithAddress(
            xdr::HashIdPreimageSorobanAuthorizationWithAddress {
                network_id: xdr::Hash(e.ledger().network_id().to_array()),
                address: address.clone(),
                nonce,
                signature_expiration_ledger,
                invocation: invocation.clone(),
            },
        );
        let bytes = preimage.to_xdr(xdr::Limits::none()).unwrap();
        let sig = self.key.sign(&Sha256::digest(bytes)).to_bytes();
        let signature = xdr::ScVal::Bytes(xdr::ScBytes(sig.to_vec().try_into().unwrap()));
        Entry {
            root_invocation: invocation,
            credentials: xdr::SorobanCredentials::AddressV2(xdr::SorobanAddressCredentials {
                address,
                nonce,
                signature_expiration_ledger,
                signature,
            }),
        }
    }
}
struct Trial {
    e: Env,
    owner: Actor,
    issuer: Actor,
    nova: Actor,
    ember: Actor,
    payee: Address,
    gate: Address,
    exec: Address,
    token: Address,
}
impl Trial {
    fn new() -> Self {
        let mut e = Env::default();
        e.set_config(soroban_sdk::testutils::EnvTestConfig {
            capture_snapshot_at_drop: false,
            ..Default::default()
        });
        e.ledger()
            .set_network_id(Sha256::digest(b"Mandate isolated host tests v1").into());
        e.ledger().set_sequence_number(10);
        let owner = Actor::new(&e);
        let issuer = Actor::new(&e);
        let nova = Actor::new(&e);
        let ember = Actor::new(&e);
        let payee = Address::generate(&e);
        let token = e.register(Shares, ());
        let identity = e.register(Identity, ());
        // TASK-002: Router -> Executor, ligado por construtores (sem set_gate).
        let (gate, exec) = deploy_pair(&e, &issuer.id, &issuer.id, &token);
        e.as_contract(&identity, || {
            for x in [&owner.id, &payee] {
                e.storage().instance().set(&IdKey::Eligible(x.clone()), &true);
            }
        });
        e.as_contract(&token, || {
            RWA::set_compliance(&e, &gate);
            RWA::set_identity_verifier(&e, &identity);
            Base::mint(&e, &owner.id, 1000);
            Base::set_allowance(&e, &owner.id, &exec, 400, 5000);
        });
        let lab = Self {
            e,
            owner,
            issuer,
            nova,
            ember,
            payee,
            gate,
            exec,
            token,
        };
        for id in [1, 2] {
            assert!(lab.issue(id, true, true));
        }
        lab
    }
    fn issue(&self, id: u32, holder: bool, issuer: bool) -> bool {
        let agent = if id == 2 { &self.ember } else { &self.nova };
        let m = Mandate {
            principal: self.owner.id.clone(),
            agent: agent.id.clone(),
            payee: self.payee.clone(),
            cap: 200,
            expires: 1000,
        };
        let mut entries = std::vec![];
        for (who, include) in [(&self.owner, holder), (&self.issuer, issuer)] {
            if include {
                entries.push(who.sign(
                    &self.e,
                    &self.gate,
                    "issue",
                    (id, &m).into_val(&self.e),
                    id as i64,
                ));
            }
        }
        self.e.set_auths(&entries);
        GateClient::new(&self.e, &self.gate)
            .try_issue(&id, &m)
            .is_ok()
    }
    fn revoke(&self, id: u32) {
        let entry = self
            .owner
            .sign(&self.e, &self.gate, "revoke", (id,).into_val(&self.e), 99);
        self.e.set_auths(&[entry]);
        GateClient::new(&self.e, &self.gate).revoke(&id);
    }
    fn action(&self, who: &Actor, id: u32, seq: u32, n: i128, nonce: i64) -> Entry {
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
                &self.owner.id,
                &self.payee,
                n,
            )
                .into_val(&self.e),
            nonce,
        )
    }
    fn state(&self) -> [i128; 7] {
        let s = SharesClient::new(&self.e, &self.token);
        let g = GateClient::new(&self.e, &self.gate);
        // TASK-002: sem slot Pending global; nenhum contexto pode restar.
        assert!(g.ctx(&self.owner.id, &self.payee).is_none());
        let (s1, s2) = (g.state(&1).unwrap(), g.state(&2).unwrap());
        [
            s.balance(&self.owner.id),
            s.balance(&self.payee),
            s.allowance(&self.owner.id, &self.exec),
            s1.spent,
            s2.spent,
            s1.seq as i128,
            s2.seq as i128,
        ]
    }
    fn attempt(&self, id: u32, n: i128, entries: &[Entry]) -> bool {
        let before = self.state();
        self.e.set_auths(entries);
        let r = ExecutorClient::new(&self.e, &self.exec)
            .try_execute(&id, &self.owner.id, &self.payee, &n);
        self.e.set_auths(&[]);
        let ok = matches!(r, Ok(Ok(_)));
        if !ok {
            assert_eq!(before, self.state());
        } else {
            // TASK-002: em vez de Seen(id)==router, a correlação consumida é a desta execução.
            assert_eq!(
                GateClient::new(&self.e, &self.gate).state(&id).unwrap().last_corr,
                r.unwrap().unwrap()
            );
        }
        ok
    }
}
#[test]
fn presigned_then_revoked_and_matched_control() {
    for rev in [false, true] {
        let f = Trial::new();
        assert!(f.attempt(1, 50, &[f.action(&f.nova, 1, 0, 50, 11)]));
        assert!(f.attempt(2, 50, &[f.action(&f.ember, 2, 0, 50, 12)]));
        let presigned = f.action(&f.ember, 2, 1, 50, 13);
        if rev {
            f.revoke(2);
        }
        assert_eq!(f.attempt(2, 50, &[presigned]), !rev);
        assert!(f.attempt(1, 50, &[f.action(&f.nova, 1, 1, 50, 14)]));
        assert_eq!(
            f.state(),
            if rev {
                [850, 150, 250, 100, 50, 2, 1]
            } else {
                [800, 200, 200, 100, 100, 2, 2]
            }
        );
        println!(
            "revoked={rev} holder={} allowance={}",
            f.state()[0],
            f.state()[2]
        );
    }
}
#[test]
fn issue_requires_both_parties() {
    let f = Trial::new();
    assert!(!f.issue(3, false, true));
    assert!(!f.issue(3, true, false));
    assert!(f.issue(3, true, true));
}
#[test]
fn absent_or_incorrect_agent() {
    let f = Trial::new();
    assert!(!f.attempt(1, 50, &[]));
    assert!(!f.attempt(1, 50, &[f.action(&f.ember, 1, 0, 50, 15)]));
    assert!(f.attempt(1, 50, &[f.action(&f.nova, 1, 0, 50, 16)]));
}
#[test]
fn signature_required_by_host() {
    let f = Trial::new();
    let good = f.action(&f.nova, 1, 0, 50, 20);
    let mut bad = good.clone();
    let xdr::SorobanCredentials::AddressV2(ref mut creds) = bad.credentials else {
        unreachable!()
    };
    creds.signature = xdr::ScVal::Bytes(xdr::ScBytes(vec![0u8; 64].try_into().unwrap()));
    assert!(!f.attempt(1, 50, &[bad]));
    assert!(f.attempt(1, 50, &[good]));
}
#[test]
fn amount_and_replay() {
    let f = Trial::new();
    let a = f.action(&f.nova, 1, 0, 50, 21);
    assert!(!f.attempt(1, 51, std::slice::from_ref(&a)));
    assert!(f.attempt(1, 50, std::slice::from_ref(&a)));
    assert!(!f.attempt(1, 50, &[a]));
    assert!(!f.attempt(1, 50, &[f.action(&f.nova, 1, 0, 50, 22)]));
    assert!(f.attempt(1, 50, &[f.action(&f.nova, 1, 1, 50, 23)]));
}
#[test]
fn expired_auth_before_mandate_expiry() {
    let f = Trial::new();
    let a = f.action(&f.nova, 1, 0, 50, 31);
    f.e.ledger().set_sequence_number(501);
    assert!(!f.attempt(1, 50, &[a]));
}
