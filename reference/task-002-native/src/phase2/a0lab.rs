//! Fixture da baseline A0 (97a9c6a): mesma fixture assinada da Fase 2, com o
//! Gate e o Router originais. Usada só em regressão (T04) e custo (T19).
use super::*;
use crate::phase2::a0::{ConfigA0, GateA0, GateA0Client, RouterA0, RouterA0Client};

pub struct A0Lab {
    pub e: Env,
    pub holder: Actor,
    pub issuer: Actor,
    pub nova: Actor,
    pub ember: Actor,
    pub payee: Address,
    pub token: Address,
    pub gate: Address,
    pub router: Address,
    pub identity: Address,
    nonce: Cell<i64>,
}

impl A0Lab {
    pub fn new() -> Self {
        let mut e = Env::default();
        e.set_config(soroban_sdk::testutils::EnvTestConfig { capture_snapshot_at_drop: false, ..Default::default() });
        e.ledger().set_network_id(Sha256::digest(b"Mandate TASK-002 phase 2").into());
        e.ledger().set_sequence_number(10);
        let holder = Actor::new(&e);
        let issuer = Actor::new(&e);
        let nova = Actor::new(&e);
        let ember = Actor::new(&e);
        let payee = Address::generate(&e);
        let token = e.register(Shares, ());
        let identity = e.register(Identity, ());
        let router = e.register(RouterA0, (&token,));
        let gate = e.register(
            GateA0,
            (ConfigA0 { issuer: issuer.id.clone(), token: token.clone(), router: router.clone() },),
        );
        // Ligação original de 97a9c6a (feita pelo teste via storage).
        e.as_contract(&router, || e.storage().instance().set(&symbol_short!("gate"), &gate));
        e.as_contract(&identity, || {
            for x in [&holder.id, &payee] {
                e.storage().instance().set(&IdKey::Eligible(x.clone()), &true);
            }
        });
        e.as_contract(&token, || {
            RWA::set_compliance(&e, &gate);
            RWA::set_identity_verifier(&e, &identity);
            Base::mint(&e, &holder.id, 1000);
            Base::set_allowance(&e, &holder.id, &router, 400, 50_000);
        });
        for c in [&token, &router, &identity, &gate, &holder.id, &issuer.id, &nova.id, &ember.id] {
            e.as_contract(c, || e.storage().instance().extend_ttl(100_000, 100_000));
        }
        let lab = Self { e, holder, issuer, nova, ember, payee, token, gate, router, identity, nonce: Cell::new(1000) };
        assert_eq!(lab.issue(1, true), Out::Ok);
        assert_eq!(lab.issue(2, false), Out::Ok);
        lab
    }
    fn n(&self) -> i64 {
        let v = self.nonce.get();
        self.nonce.set(v + 1);
        v
    }
    pub fn names(&self) -> std::vec::Vec<(String, Address)> {
        [
            ("identity", &self.identity),
            ("router", &self.router),
            ("nova", &self.nova.id),
            ("ember", &self.ember.id),
            ("holder", &self.holder.id),
            ("issuer", &self.issuer.id),
            ("token", &self.token),
            ("gate", &self.gate),
            ("payee", &self.payee),
        ]
        .iter()
        .map(|(n, a)| (n.to_string(), (*a).clone()))
        .collect()
    }
    pub fn g(&self) -> GateA0Client<'_> {
        GateA0Client::new(&self.e, &self.gate)
    }
    pub fn r(&self) -> RouterA0Client<'_> {
        RouterA0Client::new(&self.e, &self.router)
    }
    /// Emite o mandato `id` (Nova se `nova`, senão Ember), cap 200, expira em 1000.
    pub fn issue(&self, id: u32, nova: bool) -> Out {
        let agent = if nova { &self.nova } else { &self.ember };
        let m = Mandate { principal: self.holder.id.clone(), agent: agent.id.clone(), payee: self.payee.clone(), cap: 200, expires: 1000 };
        let exp = self.e.ledger().sequence() + 400;
        let entries = [
            self.holder.sign(&self.e, &self.gate, "issue", (id, &m).into_val(&self.e), self.n(), exp),
            self.issuer.sign(&self.e, &self.gate, "issue", (id, &m).into_val(&self.e), self.n(), exp),
        ];
        self.with(&entries, || self.g().try_issue(&id, &m))
    }
    pub fn agent(&self, who: &Actor, id: u32, seq: u32, amount: i128) -> Entry {
        let exp = self.e.ledger().sequence() + 400;
        who.sign(
            &self.e,
            &self.gate,
            "transferred",
            agent_args(&self.e, &self.token, &self.router, id, seq, &self.holder.id, &self.payee, amount),
            self.n(),
            exp,
        )
    }
    /// [saldo holder, saldo payee, allowance, spent1, spent2, seq1, seq2, pending]
    pub fn state(&self) -> [i128; 8] {
        let s = SharesClient::new(&self.e, &self.token);
        let g = self.g();
        [
            s.balance(&self.holder.id),
            s.balance(&self.payee),
            s.allowance(&self.holder.id, &self.router),
            g.spent(&1),
            g.spent(&2),
            g.seq(&1) as i128,
            g.seq(&2) as i128,
            g.pending() as i128,
        ]
    }
    pub fn with<T, C: Debug, I: Debug>(
        &self,
        entries: &[Entry],
        f: impl FnOnce() -> Result<Result<T, C>, Result<Error, I>>,
    ) -> Out {
        let before = self.state();
        self.e.set_auths(entries);
        let r = f();
        self.e.set_auths(&[]);
        let out = match r {
            Ok(Ok(_)) => Out::Ok,
            Ok(Err(c)) => Out::Other(format!("conversion {c:?}")),
            Err(Err(i)) => Out::Other(format!("invoke {i:?}")),
            Err(Ok(_)) => root_cause_in(&self.e, &self.names()),
        };
        if out != Out::Ok {
            assert_eq!(before, self.state(), "rejeição deve restaurar o estado anterior");
        }
        out
    }
    pub fn exec(&self, entries: &[Entry], id: u32, amount: i128) -> Out {
        self.with(entries, || self.r().try_execute(&id, &self.holder.id, &self.payee, &amount))
    }
}
