//! T18 — ausência de superfície experimental no código definitivo.
//! (1) estática: funções exportadas e trechos proibidos em gate.rs/executor.rs;
//! (2) dinâmica: nomes experimentais ou de reconfiguração não existem nos
//!     contratos implantados e o construtor não pode ser reinvocado.
use super::*;
use soroban_sdk::{vec, Symbol};

// TASK-004: fontes dos contratos extraídos.
const GATE_SRC: &str = include_str!("../../../contracts/mandate-gate/src/lib.rs");
const EXEC_SRC: &str = include_str!("../../../contracts/executor/src/lib.rs");

/// `pub fn` dentro de blocos `#[contractimpl]` (ignora comentários).
fn exported(src: &str) -> std::vec::Vec<String> {
    let mut out = std::vec::Vec::new();
    let mut inside = false;
    for line in src.lines() {
        let l = line.trim();
        if l.starts_with("//") {
            continue;
        }
        if l == "#[contractimpl]" {
            inside = true;
            continue;
        }
        if inside && line == "}" {
            inside = false;
        }
        if inside {
            // TASK-004: funções de `impl <Interface> for <Contrato>` não levam `pub`.
            if let Some(rest) = l.strip_prefix("pub fn ").or_else(|| l.strip_prefix("fn ")) {
                out.push(rest[..rest.find('(').unwrap()].to_string());
            }
        }
    }
    out
}

fn code_only(src: &str) -> String {
    src.lines().filter(|l| !l.trim().starts_with("//")).collect::<std::vec::Vec<_>>().join("\n")
}

#[test]
fn t18_static_surface() {
    let g = exported(GATE_SRC);
    let x = exported(EXEC_SRC);
    println!("ROW | T18       | A9-H       | {:<62} | {}", "Gate: funções exportadas", g.join(", "));
    println!("ROW | T18       | A9-H       | {:<62} | {}", "Executor: funções exportadas", x.join(", "));
    // TASK-004: + `created` (mint pelo RWA::mint com callback autenticado).
    assert_eq!(g, ["__constructor", "issue", "revoke", "stage", "transferred", "created", "config", "grant", "state", "ctx"]);
    assert_eq!(x, ["__constructor", "execute"]);
    for (file, src) in [("mandate-gate/src/lib.rs", GATE_SRC), ("executor/src/lib.rs", EXEC_SRC)] {
        let code = code_only(src);
        for bad in [
            "fn x_", "attest:", "set_gate", "update_current_contract_wasm", "try_", "mock", "as_contract",
            "cfg(test)", "unrevoke", "set_config", "Pending",
        ] {
            assert!(!code.contains(bad), "{file} contém {bad}");
        }
        println!("ROW | T18       | A9-H       | {:<62} | ausentes", format!("{file}: x_*, attest:, set_gate, upgrade, try_, mock"));
    }
    // A atestação é incondicional no hook definitivo.
    let hook = &GATE_SRC[GATE_SRC.find("    fn transferred(").unwrap()..];
    let body = &hook[..hook.find("    fn created(").unwrap()];
    assert!(body.contains("require_attestation(&e,") && !body.contains("if "));
}

#[test]
fn t18_runtime_surface() {
    let f = Lab::new(A9H);
    let names_x = ["x_stage_only", "x_swallow", "x_custom", "x_move_peek", "x_move_unstaged", "set_gate", "init", "initialize", "upgrade", "attest", "set_token"];
    let names_g = ["set_config", "set_executor", "pending", "clear", "unrevoke", "reset", "upgrade", "init", "extend"];
    for (who, addr, names) in [("executor", &f.exec, &names_x[..]), ("gate", &f.gate, &names_g[..])] {
        let mut errs = std::collections::BTreeSet::new();
        for n in names {
            let before = f.snap();
            let r = f.e.try_invoke_contract::<Val, Error>(addr, &Symbol::new(&f.e, n), vec![&f.e]);
            assert!(r.is_err(), "{who}.{n} existe");
            let cause = f.root_cause().to_string();
            assert_eq!(cause, "Error(Context, MissingValue)", "{who}.{n}: causa deve ser função ausente");
            errs.insert(cause);
            assert_eq!(before, f.snap());
        }
        let errs: std::vec::Vec<String> = errs.into_iter().collect();
        println!("ROW | T18       | A9-H       | {:<62} | todos rejeitados: {}", format!("{who}: {}", names.join(",")), errs.join(" | "));
    }
    // Construtores não são reinvocáveis.
    let cfg = f.g().config();
    let r = f.e.try_invoke_contract::<Val, Error>(&f.gate, &Symbol::new(&f.e, "__constructor"), vec![&f.e, cfg.into_val(&f.e)]);
    assert!(r.is_err());
    let r = f.e.try_invoke_contract::<Val, Error>(&f.exec, &Symbol::new(&f.e, "__constructor"), vec![&f.e, f.gate.into_val(&f.e)]);
    assert!(r.is_err());
    println!("ROW | T18       | A9-H       | {:<62} | rejeitado", "reinvocar __constructor do Gate e do Executor");
}
