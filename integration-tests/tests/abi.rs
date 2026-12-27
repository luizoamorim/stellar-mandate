//! ABI of the four REAL Wasm artifacts (Wasm only: reads `contractspecv0`).
//! Checks that every artifact exports exactly the declared functions, that no
//! setter / upgrade / experimental function survives, and that the error
//! enums carry the codes of `mandate-interfaces`.
use integration_tests::harness::*;
use soroban_sdk::xdr::{ScSpecEntry, ScSpecTypeDef as T};

fn ty(t: &T) -> String {
    match t {
        T::Val => "Val".into(),
        T::Bool => "bool".into(),
        T::Void => "()".into(),
        T::U32 => "u32".into(),
        T::I32 => "i32".into(),
        T::U64 => "u64".into(),
        T::I64 => "i64".into(),
        T::U128 => "u128".into(),
        T::I128 => "i128".into(),
        T::Bytes => "Bytes".into(),
        T::String => "String".into(),
        T::Symbol => "Symbol".into(),
        T::Address => "Address".into(),
        T::Option(o) => format!("Option<{}>", ty(&o.value_type)),
        T::Vec(v) => format!("Vec<{}>", ty(&v.element_type)),
        T::BytesN(b) => format!("BytesN<{}>", b.n),
        T::Udt(u) => u.name.to_utf8_string_lossy(),
        other => format!("{other:?}"),
    }
}

struct Spec {
    fns: Vec<String>,
    names: Vec<String>,
    errors: Vec<(String, Vec<(String, u32)>)>,
    types: Vec<String>,
}

fn spec(name: &str) -> (Artifact, Spec) {
    let a = artifact(name);
    let entries = soroban_spec::read::from_wasm(&a.bytes).expect("contractspecv0");
    let mut s = Spec { fns: vec![], names: vec![], errors: vec![], types: vec![] };
    for en in entries {
        match en {
            ScSpecEntry::FunctionV0(f) => {
                let args: Vec<String> = f.inputs.iter().map(|i| format!("{}: {}", i.name.to_utf8_string_lossy(), ty(&i.type_))).collect();
                let ret = f.outputs.first().map(|o| format!(" -> {}", ty(o))).unwrap_or_default();
                s.names.push(f.name.0.to_utf8_string_lossy());
                s.fns.push(format!("{}({}){ret}", f.name.0.to_utf8_string_lossy(), args.join(", ")));
            }
            ScSpecEntry::UdtErrorEnumV0(e) => s.errors.push((
                e.name.to_utf8_string_lossy(),
                e.cases.iter().map(|c| (c.name.to_utf8_string_lossy(), c.value)).collect(),
            )),
            ScSpecEntry::UdtStructV0(x) => s.types.push(format!("struct {}", x.name.to_utf8_string_lossy())),
            ScSpecEntry::UdtUnionV0(x) => s.types.push(format!("union {}", x.name.to_utf8_string_lossy())),
            ScSpecEntry::UdtEnumV0(x) => s.types.push(format!("enum {}", x.name.to_utf8_string_lossy())),
            ScSpecEntry::EventV0(x) => s.types.push(format!("event {}", x.name.to_utf8_string_lossy())),
        }
    }
    s.names.sort();
    (a, s)
}

fn sorted(v: &[&str]) -> Vec<String> {
    let mut x: Vec<String> = v.iter().map(|s| s.to_string()).collect();
    x.sort();
    x
}

#[test]
fn wasm_artifacts_export_exactly_the_declared_abi() {
    let expected: [(&str, &[&str]); 4] = [
        ("mandate_gate", &["__constructor", "issue", "revoke", "stage", "transferred", "created", "config", "grant", "state", "ctx"]),
        ("executor", &["__constructor", "execute"]),
        ("rwa_token", &["__constructor", "mint", "approve", "transfer_from", "balance", "allowance", "total_supply", "decimals", "name", "symbol", "compliance", "identity_verifier", "issuer"]),
        ("demo_identity", &["__constructor", "set_eligible", "verify_identity", "is_eligible", "admin"]),
    ];
    let forbidden_prefix = ["set_", "upgrade", "x_", "forced", "recover", "burn", "pause", "unpause", "freeze", "unrevoke", "reset", "clear", "attest"];
    let forbidden_exact = ["transfer", "init", "initialize", "stage_only", "approve_for"];
    for (name, want) in expected {
        let (a, s) = spec(name);
        println!("ART | {:<18} | {:>6} bytes | sha256 {}", a.file, a.bytes.len(), a.sha256);
        for f in &s.fns {
            println!("ABI | {name:<13} | fn {f}");
        }
        for (e, cases) in &s.errors {
            let c: Vec<String> = cases.iter().map(|(n, v)| format!("{n}={v}")).collect();
            println!("ABI | {name:<13} | error {e} {{ {} }}", c.join(", "));
        }
        println!("ABI | {name:<13} | types: {}", s.types.join(", "));
        assert_eq!(s.names, sorted(want), "{name}: funções exportadas = interface declarada + construtor");
        for n in &s.names {
            assert!(!forbidden_exact.contains(&n.as_str()), "{name} exporta {n}");
            if n == "set_eligible" {
                continue; // administração de elegibilidade da identidade de demonstração (ID-01/02)
            }
            for bad in forbidden_prefix {
                assert!(!n.starts_with(bad), "{name} exporta {n}");
            }
        }
    }
    // Error codes = mandate-interfaces.
    let (_, g) = spec("mandate_gate");
    let ge = &g.errors.iter().find(|(n, _)| n == "GateError").unwrap().1;
    assert_eq!(ge.len(), 18);
    assert!(ge.iter().any(|(n, v)| n == "InvalidConfig" && *v == 18) && ge.iter().any(|(n, v)| n == "WrongToken" && *v == 1));
    let (_, x) = spec("executor");
    assert_eq!(x.errors, vec![("ExecError".to_string(), vec![("NotConsumed".to_string(), 901), ("WrongWiring".to_string(), 902)])]);
    assert!(x.types.is_empty(), "o Executor não carrega tipos do Gate na ABI: {:?}", x.types);
    let (_, t) = spec("rwa_token");
    assert!(t.errors.iter().any(|(n, c)| n == "TokenError" && c == &vec![("InvalidAmount".to_string(), 4001), ("InvalidConfig".to_string(), 4002)]));
    let (_, i) = spec("demo_identity");
    assert!(i.errors.iter().any(|(n, c)| n == "IdentityError" && c == &vec![("NotEligible".to_string(), 1)]));
    println!("ROW | ABI       | wasm           | {:<66} | Ok", "4 artefatos: funções = interfaces declaradas; sem setter/upgrade/x_*");
}

/// ABI version of the artifacts under test (MANDATE_WASM_DIR). The reference
/// files live in integration-tests/abi/<version>/<contract>.abi.
const CURRENT_ABI: &str = "v2";

fn expected_dir(version: &str) -> std::path::PathBuf {
    repo_root().join("integration-tests/abi").join(version)
}

/// W-03: the COMPLETE canonical ABI (functions with argument names and types
/// and returns, structs with fields, unions, enums, error codes and events) of
/// each artifact must equal the committed reference file, line by line.
/// `MANDATE_ABI_WRITE=1` regenerates the reference files (review the diff!).
fn compare_abi(dir: &std::path::Path, version: &str) {
    for name in ["mandate_gate", "executor", "rwa_token", "demo_identity"] {
        let a = artifact_in(dir, name);
        let got = abi_canonical(&a.bytes).join("\n") + "\n";
        let path = expected_dir(version).join(format!("{name}.abi"));
        if std::env::var("MANDATE_ABI_WRITE").is_ok() {
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(&path, &got).unwrap();
        }
        let want = std::fs::read_to_string(&path).unwrap_or_else(|_| panic!("referência ausente: {}", path.display()));
        if got != want {
            panic!("{name}: ABI difere de {}\n--- esperado\n{want}--- obtido\n{got}", path.display());
        }
        println!("ABIREF | {version} | {:<18} | {} entradas = {}", a.file, got.lines().count(), path.strip_prefix(repo_root()).unwrap_or(&path).display());
    }
}

#[test]
fn wasm_abi_matches_reference_files() {
    compare_abi(&wasm_dir(), CURRENT_ABI);
}

/// The frozen v1 package (TASK-004) keeps matching its own reference.
#[test]
fn v1_package_abi_matches_v1_reference() {
    compare_abi(&repo_root().join("dist/mandate-interfaces/v1/wasm"), "v1");
}
