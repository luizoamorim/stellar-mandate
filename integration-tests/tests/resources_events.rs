//! TASK-005: cost of the Gate events, before (v1 = TASK-004 package) and after
//! (v2 = current artifacts), on the same fixture and sequence, plus the native
//! build of the current code. Includes the first, second (same expiry) and
//! third (expiry + 1000) `issue`, to separate initial rent from recurring cost
//! (TASK-004 review §5). testutils metering, local: not network fees.
use integration_tests::harness::*;


fn sequence(k: Kind, dir: Option<&'static str>) -> Vec<(&'static str, Cost)> {
    let d = Demo::deploy(k, Opts { bootstrap: false, wasm_dir: dir, ..Opts::default() });
    let mut out = Vec::new();
    let mut step = |op: &'static str, o: Out| {
        assert_eq!(o, Out::Ok, "{op}");
        out.push((op, d.cost()));
    };
    step("set_eligible", d.set_eligible(&d.issuer, &d.holder.id, true));
    assert_eq!(d.set_eligible(&d.issuer, &d.payee, true), Out::Ok);
    step("mint", d.mint(&d.issuer, &d.holder.id, SUPPLY));
    step("approve", d.approve(&d.holder, &d.exec, ALLOWANCE, d.allow_until()));
    step("issue#1", d.issue(1, &d.nova, &d.payee, CAP, EXPIRES));
    step("issue#2 same exp", d.issue(2, &d.ember, &d.payee, CAP, EXPIRES));
    step("issue#3 exp+1000", d.issue(3, &d.nova, &d.payee, CAP, EXPIRES + 1000));
    let a = d.agent(&d.nova, 1, 0, &d.payee, 50);
    step("execute", d.exec(&[a], 1, &d.payee, 50));
    let b = d.agent(&d.ember, 2, 0, &d.payee, 50);
    step("execute(2nd id)", d.exec(&[b], 2, &d.payee, 50));
    step("revoke", d.revoke(2, &d.holder));
    out
}

fn print(op: &str, label: &str, c: &Cost) {
    println!(
        "COST | {op:<16} | {label:<9} | instr={:>9} mem={:>9} write_entries={:>2} write_bytes={:>5} events_bytes={:>4} fee_estimado={}",
        c.instr, c.mem, c.write_entries, c.write_bytes, c.events_bytes, c.fee
    );
}

#[test]
fn event_costs_v1_vs_v2() {
    let v1 = sequence(Kind::Wasm, Some("dist/mandate-interfaces/v1/wasm"));
    let v2 = sequence(Kind::Wasm, None);
    let n2 = sequence(Kind::Native, None);
    for (((op, a), (_, b)), (_, n)) in v1.iter().zip(&v2).zip(&n2) {
        print(op, "v1-wasm", a);
        print(op, "v2-wasm", b);
        print(op, "v2-native", n);
        println!(
            "DELTA | {op:<16} | v2-v1 wasm | instr={:+} ({:+.2}%) mem={:+} events_bytes={:+} write_bytes={:+} fee={:+}",
            b.instr - a.instr,
            100.0 * (b.instr - a.instr) as f64 / a.instr as f64,
            b.mem - a.mem,
            b.events_bytes as i64 - a.events_bytes as i64,
            b.write_bytes as i64 - a.write_bytes as i64,
            b.fee - a.fee
        );
        assert_eq!((a.write_entries, a.write_bytes), (b.write_entries, b.write_bytes), "{op}: eventos não alteram escritas");
    }
    let s1 = artifact_in(&repo_root().join("dist/mandate-interfaces/v1/wasm"), "mandate_gate").bytes.len();
    let s2 = artifact("mandate_gate").bytes.len();
    println!("SIZE | mandate_gate.wasm | v1={s1} v2={s2} delta={:+} bytes", s2 as i64 - s1 as i64);
    for n in ["executor", "rwa_token", "demo_identity"] {
        let (a, b) = (artifact_in(&repo_root().join("dist/mandate-interfaces/v1/wasm"), n), artifact(n));
        assert_eq!(a.sha256, b.sha256, "{n}: inalterado entre v1 e v2");
        println!("SIZE | {n}.wasm | v1=v2={} bytes sha256 {}", a.bytes.len(), a.sha256);
    }
}
