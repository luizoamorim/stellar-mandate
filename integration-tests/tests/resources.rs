//! Native versus Wasm resources for the same public operations, on the same
//! fixture (testutils metering, local host). Native contracts are not metered
//! like the VM: the comparison isolates the cost the Wasm artifacts add. None
//! of these numbers are network fees.
use integration_tests::harness::*;
use mandate_interfaces::*;

fn print(op: &str, label: &str, c: &Cost) {
    println!(
        "COST | {op:<15} | {label:<6} | instr={:>9} mem={:>9} read_entries={:>2} write_entries={:>2} read_bytes={:>6} write_bytes={:>5} events_bytes={:>4} fee_estimado={}",
        c.instr, c.mem, c.read_entries, c.write_entries, c.read_bytes, c.write_bytes, c.events_bytes, c.fee
    );
}

/// Runs the same sequence and returns the resources of each operation.
fn sequence(k: Kind) -> Vec<(&'static str, Cost)> {
    let d = Demo::deploy(k, Opts { bootstrap: false, ..Opts::default() });
    let mut out = Vec::new();
    let mut step = |op: &'static str, o: Out| {
        assert_eq!(o, Out::Ok, "{op}");
        out.push((op, d.cost()));
    };
    step("set_eligible", d.set_eligible(&d.issuer, &d.holder.id, true));
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    step("mint", d.mint(&d.issuer, &d.holder.id, SUPPLY));
    step("approve", d.approve(&d.holder, &d.exec, ALLOWANCE, d.allow_until()));
    step("issue", d.issue(1, &d.nova, &d.payee, CAP, EXPIRES));
    assert_eq!(d.issue(2, &d.ember, &d.payee, CAP, EXPIRES), Out::Ok);
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    step("execute", d.exec(&[a], 1, &d.payee, 50));
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    step("execute(2nd id)", d.exec(&[b], 2, &d.payee, 50));
    step("revoke", d.revoke(2, &d.holder));
    out
}

#[test]
fn costs_native_vs_wasm() {
    let n = sequence(Kind::Native);
    let w = sequence(Kind::Wasm);
    for ((op, cn), (_, cw)) in n.iter().zip(&w) {
        print(op, "native", cn);
        print(op, "wasm", cw);
        println!(
            "RATIO | {op:<15} | wasm/native instr={:.2}x mem={:.2}x write_entries {}->{} write_bytes {}->{}",
            cw.instr as f64 / cn.instr as f64,
            cw.mem as f64 / cn.mem as f64,
            cn.write_entries,
            cw.write_entries,
            cn.write_bytes,
            cw.write_bytes
        );
        assert_eq!((cn.write_entries, cn.write_bytes), (cw.write_entries, cw.write_bytes), "{op}: mesmas escritas");
    }
    // Wasm creation of each contract (root = test relay `Launcher`, which adds a native frame).
    let d = Demo::predict(Kind::Wasm, Opts::default());
    for (c, label, args) in [
        (Code::Identity, SALT_IDENTITY, soroban_sdk::IntoVal::into_val(&(d.issuer.id.clone(),), &d.e)),
        (Code::Gate, SALT_GATE, soroban_sdk::IntoVal::into_val(&(d.config(),), &d.e)),
        (Code::Executor, SALT_EXECUTOR, soroban_sdk::IntoVal::into_val(&(d.gate.clone(),), &d.e)),
        (Code::Token, SALT_TOKEN, d.token_args(&d.issuer.id, &d.gate, &d.identity)),
    ] {
        assert!(d.create(c, label, args).is_ok());
        print(&format!("create {}", c.wasm()), "wasm", &d.cost());
    }
}
