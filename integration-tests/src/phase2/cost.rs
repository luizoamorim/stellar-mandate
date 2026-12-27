//! T19 / N-02 — custo comparado de `execute` honesto (testutils, contratos nativos).
//!
//! Variantes (mesma fixture, mesmo token OZ, mesma assinatura do agente):
//! - A0          97a9c6a (Pending global em instance storage);
//! - A3+A9/base  sem emissão NEM verificação da atestação (baseline N-02);
//! - A3+A9/emit  com emissão, sem verificação (= modo "A3+A9" do spike);
//! - A9-H        definitivo (emissão + verificação).
//! Decomposição: emissão = emit − base; verificação = A9-H − emit; total = A9-H − base.
use super::a0lab::A0Lab;
use super::*;

#[derive(Clone, Copy, Debug)]
struct M {
    instr: i64,
    mem: i64,
    mem_read: u32,
    write: u32,
    write_bytes: u32,
    fee: i64,
}

fn measure(e: &Env) -> M {
    let r = e.cost_estimate().resources();
    let fee = e.cost_estimate().fee();
    M {
        instr: r.instructions,
        mem: r.mem_bytes,
        mem_read: r.memory_read_entries,
        write: r.write_entries,
        write_bytes: r.write_bytes,
        fee: fee.total,
    }
}

fn print(label: &str, mandates: u32, junk: u32, m: &M) {
    println!(
        "COST | {label:<10} | mandatos={mandates:>2} nao_relacionadas={junk:>3} | instr={:>8} mem={:>7} mem_read_entries={:>2} write_entries={} write_bytes={:>4} fee_estimado={}",
        m.instr, m.mem, m.mem_read, m.write, m.write_bytes, m.fee
    );
}

fn lab_run(setup: Setup, extra: u32, junk: u32) -> M {
    let f = Lab::new(setup);
    for i in 0..extra {
        assert_eq!(f.issue(100 + i, &f.nova, &f.payee, 200, 1000), Out::Ok);
    }
    f.e.as_contract(&f.identity, || {
        for i in 0..junk {
            f.e.storage().persistent().set(&(symbol_short!("junk"), i), &i);
        }
    });
    let a = f.agent(&f.nova, 1, 0, &f.payee, 50);
    assert_eq!(f.exec(&[a], 1, &f.payee, 50), Out::Ok);
    measure(&f.e)
}

fn a0_run(extra: u32, junk: u32) -> M {
    let a = A0Lab::new();
    for i in 0..extra {
        assert_eq!(a.issue(100 + i, true), Out::Ok);
    }
    a.e.as_contract(&a.identity, || {
        for i in 0..junk {
            a.e.storage().persistent().set(&(symbol_short!("junk"), i), &i);
        }
    });
    assert_eq!(a.exec(&[a.agent(&a.nova, 1, 0, 50)], 1, 50), Out::Ok);
    measure(&a.e)
}

#[test]
fn t19_cost_comparison() {
    for (extra, junk) in [(0u32, 0u32), (50, 0), (0, 100)] {
        let n = 2 + extra;
        let a0 = a0_run(extra, junk);
        print("A0", n, junk, &a0);
        let base = lab_run(A3_BASE, extra, junk);
        print(A3_BASE.label, n, junk, &base);
        let emit = lab_run(A3_EMIT, extra, junk);
        print(A3_EMIT.label, n, junk, &emit);
        let a9h = lab_run(A9H, extra, junk);
        print(A9H.label, n, junk, &a9h);
        let pct = |d: i64| 100.0 * d as f64 / base.instr as f64;
        println!(
            "DELTA | mandatos={n:>2} nao_relacionadas={junk:>3} | emissão={:+} ({:+.2}%) verificação={:+} ({:+.2}%) atestação_completa={:+} ({:+.2}%) mem={:+} write_entries={:+} write_bytes={:+} fee={:+}",
            emit.instr - base.instr, pct(emit.instr - base.instr),
            a9h.instr - emit.instr, pct(a9h.instr - emit.instr),
            a9h.instr - base.instr, pct(a9h.instr - base.instr),
            a9h.mem - base.mem, a9h.write as i64 - base.write as i64,
            a9h.write_bytes as i64 - base.write_bytes as i64, a9h.fee - base.fee
        );
        assert_eq!((a9h.write, a9h.write_bytes), (base.write, base.write_bytes), "atestação não escreve");
        assert!(a9h.instr > emit.instr && emit.instr > base.instr);
    }
}

#[test]
fn t19_issue_and_revoke_cost() {
    let f = Lab::new(A9H);
    assert_eq!(f.issue(3, &f.nova, &f.payee, 200, 1000), Out::Ok);
    print("A9-H issue", 3, 0, &measure(&f.e));
    assert_eq!(f.revoke(3), Out::Ok);
    print("A9-H revok", 3, 0, &measure(&f.e));
    let a = A0Lab::new();
    assert_eq!(a.issue(3, true), Out::Ok);
    print("A0 issue", 3, 0, &measure(&a.e));
}
