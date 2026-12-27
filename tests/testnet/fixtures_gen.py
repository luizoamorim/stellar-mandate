"""Generator of the committed SYNTHETIC examples (infra/testnet/examples).

Everything produced here is test data: fixture=true, ids starting with
FIXTURE-, run ids starting with "fixture", the all-zero deployer account and
the all-zero commit. Nothing here was observed on any network.

    python3 tests/testnet/fixtures_gen.py --write   # regenerate the examples
    (test_evidence.CommittedExamples asserts the committed files equal this output)
"""

import copy
import hashlib
import shutil
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "scripts" / "testnet"))

from mandate_testnet import evidence as ev  # noqa: E402
from mandate_testnet import manifest as mf  # noqa: E402
from mandate_testnet import scenarios as scn  # noqa: E402
from mandate_testnet import strkey  # noqa: E402
from mandate_testnet.config import TESTNET_PASSPHRASE  # noqa: E402

INFRA = REPO / "infra" / "testnet"
EXAMPLES = INFRA / "examples"
STAMP = "2026-12-24T00:00:00Z"
ZERO_ACCOUNT = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"
ZERO_COMMIT = "0" * 40
RUN = "fixture-run-c"
ROLES = ("demo_identity", "mandate_gate", "executor", "rwa_token")
EXPLORER = json.loads((INFRA / "network.testnet.json").read_text())["explorer"]


def h(label: str) -> str:
    return mf.sha256_text("fixture|" + label)


PLAN = json.loads((INFRA / "deploy-plan.json").read_text())
NAMESPACE = "v2-fixture"
ERROR_MAP = json.loads((INFRA / "error-map.v1.json").read_text())["map"]


def namespace_of(run_id: str) -> str:
    return NAMESPACE if run_id == RUN else NAMESPACE + "-" + run_id.replace("fixture-", "").replace("run-", "")


def contract_ids(run_id: str = RUN, namespace: str = None) -> dict:
    from mandate_testnet.pipeline import salt_for

    ns = namespace or namespace_of(run_id)
    return {r: strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, salt_for(PLAN, r, run_id, ns)) for r in ROLES}


def wasm_hashes() -> dict:
    """The real bytes of artifact set task-004 (the deployed code would be these)."""
    aset = json.loads((INFRA / "artifacts" / PLAN["artifact_set"] / "artifact-set.json").read_text())
    return {r: aset["artifacts"][r]["sha256"] for r in ROLES}


def deployment(roles=ROLES, run_id: str = RUN) -> dict:
    ids, wasm = contract_ids(run_id), wasm_hashes()
    return {"contracts": {r: {"contract_id": ids[r], "wasm_hash": wasm[r]} for r in roles}}


def base(evidence_id, cls, scenario, step, operation, result, *, attempt=1, method="rpc:getTransaction"):
    return {
        "schema_version": ev.EVIDENCE_SCHEMA,
        "evidence_id": "FIXTURE-" + evidence_id,
        "evidence_class": cls,
        "fixture": True,
        "generated_at": STAMP,
        "provenance": {"producer": "fixtures_gen", "method": method, "git_commit": ZERO_COMMIT, "git_dirty": False,
                       "run_id": RUN if cls != "local_simulation" else None},
        "network": {"name": "testnet", "passphrase_sha256": ev.TESTNET_PASSPHRASE_SHA256, "protocol_version": 23,
                    "rpc_host": "soroban-testnet.stellar.org"},
        "deployment": deployment(),
        "scenario": {"id": scenario, "step": step, "attempt": attempt},
        "operation": operation,
        "outcome": {"result": result, "rejection": None},
        "links": [],
        "sanitization": {"applied": True, "version": 1, "redactions": 0},
    }


RESPONSES = {}  # digest -> synthetic sanitized getTransaction result


def confirmed(doc, label, ledger, status):
    from mandate_testnet.collector import canonical_response

    tx = h("tx|" + label)
    resp = {"status": status, "txHash": tx, "ledger": ledger, "latestLedger": ledger + 20,
            "createdAt": "1766534400", "applicationOrder": 1, "_fixture": "synthetic response, never observed"}
    clean, digest = canonical_response(resp)
    RESPONSES[digest] = clean
    doc["transaction"] = {"hash": tx, "ledger": ledger, "confirmation": {
        "method": "rpc:getTransaction", "status": status, "ledger": ledger, "response_sha256": digest}}
    doc["links"] = ev.explorer_links(EXPLORER, tx, {"executor": doc["deployment"]["contracts"]["executor"]["contract_id"]})
    return doc


def nova(amount="50", seq=0):
    return {"kind": "agent_transfer", "actor": "nova", "contract_role": "executor", "amount": amount,
            "recipient": "atlas_fund", "mandate_id": "M-01", "sequence": seq}


def evidence_docs() -> dict:
    docs = {}
    # C.1 Nova transfer, confirmed SUCCESS
    d = confirmed(base("C-1-nova-success", "transaction_succeeded", "C", 1, nova(), "accepted"), "c1", 1001, "SUCCESS")
    d["state"] = {"observed_via": "contract_read",
                  "before": {"holder_balance": "1000", "allowance": "400", "recipients": {"atlas_fund": "0"},
                             "mandate": {"id": "M-01", "consumed": "0", "sequence": 0, "revoked": False}},
                  "after": {"holder_balance": "950", "allowance": "350", "recipients": {"atlas_fund": "50"},
                            "mandate": {"id": "M-01", "consumed": "50", "sequence": 1, "revoked": False}}}
    docs["evidence.transaction_succeeded.fixture.json"] = d
    # C.2 Ember transfer submitted, acknowledged, no terminal result yet
    op = dict(nova(), actor="ember", mandate_id="M-02")
    d = base("C-2-ember-pending", "pending_or_unknown", "C", 2, op, "unknown", method="rpc:sendTransaction")
    d["submission"] = {"status": "submitted_unconfirmed", "rpc_status": "PENDING", "tx_hash": h("tx|c2"),
                       "attempted_at": STAMP, "latest_ledger_at_submission": 1002}
    d["state"] = {"observed_via": "contract_read",
                  "before": {"holder_balance": "950", "allowance": "350",
                             "mandate": {"id": "M-02", "consumed": "0", "sequence": 0, "revoked": False}}}
    docs["evidence.pending_or_unknown.fixture.json"] = d
    # C.3 Ember pre-signs order 1 (sequence 1) off the network
    op = {"kind": "presign_order", "actor": "ember", "contract_role": "mandate_gate", "amount": "50",
          "recipient": "atlas_fund", "mandate_id": "M-02", "sequence": 1, "order": "ember-order-1"}
    d = base("C-3-ember-presign", "offchain_authorization", "C", 3, op, "signed_offchain", method="agent-signer:auth-entry")
    d["offchain_order"] = {"signer": "ember", "mandate_id": "M-02", "sequence": 1,
                           "signature_expiration_ledger": 1100, "payload_sha256": h("payload|ember-order-1")}
    docs["evidence.offchain_authorization.fixture.json"] = d
    # C.5 the pre-signed order, submitted after revocation: FAILED in a ledger
    op = {"kind": "submit_presigned", "actor": "ember", "contract_role": "executor", "amount": "50",
          "recipient": "atlas_fund", "mandate_id": "M-02", "sequence": 1, "order": "ember-order-1"}
    d = confirmed(base("C-5-ember-revoked", "transaction_failed", "C", 5, op, "rejected"), "c5", 1010, "FAILED")
    d["outcome"]["rejection"] = {"category": "mandate_revoked", "layer": "contract", "basis": "contract_error_code",
                                 "contract_error": {"contract_role": "mandate_gate", "code": 10},
                                 "message": "FIXTURE: GateError::Revoked (#10), per the TASK-004 error map"}
    snap = {"holder_balance": "900", "allowance": "300",
            "mandate": {"id": "M-02", "consumed": "50", "sequence": 1, "revoked": True}}
    d["state"] = {"observed_via": "contract_read", "before": snap, "after": copy.deepcopy(snap)}
    docs["evidence.transaction_failed.fixture.json"] = d
    # C.6 attempt 1: refused by the RPC before inclusion
    d = base("C-6-nova-refused", "submission_rejected", "C", 6, nova(seq=1), "rejected", method="rpc:sendTransaction")
    d["submission"] = {"status": "rejected_before_inclusion", "rpc_status": "ERROR", "tx_hash": h("tx|c6a"),
                       "attempted_at": STAMP, "error_result_xdr_sha256": h("err|c6a")}
    d["outcome"]["rejection"] = {"category": "inconclusive", "layer": "transaction", "basis": "rpc_status",
                                 "message": "FIXTURE: transaction-level refusal, no contract cause established"}
    docs["evidence.submission_rejected.fixture.json"] = d
    # C.6 attempt 2: simulation on Testnet only
    d = base("C-6-nova-simulated", "network_simulation", "C", 6, nova(seq=1), "accepted", attempt=2,
             method="rpc:simulateTransaction")
    d["simulation"] = {"latest_ledger": 1012, "min_resource_fee_stroops": "41000"}
    d["state"] = {"observed_via": "simulation_result",
                  "before": {"holder_balance": "900", "allowance": "300",
                             "mandate": {"id": "M-01", "consumed": "50", "sequence": 1, "revoked": False}},
                  "after": {"holder_balance": "850", "allowance": "250",
                            "mandate": {"id": "M-01", "consumed": "100", "sequence": 2, "revoked": False}}}
    d["links"] = ev.explorer_links(EXPLORER, None, {"executor": d["deployment"]["contracts"]["executor"]["contract_id"]})
    docs["evidence.network_simulation.fixture.json"] = d
    # B.1 browser simulator, local only
    d = base("B-1-nova-local", "local_simulation", "B", 1, {k: v for k, v in nova().items() if k != "contract_role"},
             "accepted", method="browser-simulator")
    d["network"] = {"name": "local"}
    d["deployment"] = None
    d["state"] = {"observed_via": "browser_simulator",
                  "before": {"holder_balance": "1000", "allowance": "400"},
                  "after": {"holder_balance": "950", "allowance": "350"}}
    docs["evidence.local_simulation.fixture.json"] = d
    return docs


def revoke_doc() -> dict:
    op = {"kind": "revoke_mandate", "actor": "holder", "contract_role": "mandate_gate", "mandate_id": "M-02"}
    d = confirmed(base("C-4-holder-revokes", "transaction_succeeded", "C", 4, op, "accepted"), "c4", 1005, "SUCCESS")
    return d


def fixture_manifest(plan: dict, run_id: str = RUN, namespace: str = None) -> dict:
    """A synthetic manifest whose upload/deploy/verification steps succeeded."""
    from mandate_testnet.config import NetworkConfig  # noqa: F401  (documentation of the shape only)

    from mandate_testnet import collector
    from mandate_testnet.pipeline import salt_label

    namespace = namespace or namespace_of(run_id)
    ids, wasm = contract_ids(run_id, namespace), wasm_hashes()
    m = {
        "schema_version": mf.SCHEMA, "run_id": run_id, "producer": "fixtures_gen", "created_at": STAMP, "updated_at": STAMP,
        "plan": {"path": "infra/testnet/deploy-plan.json", "sha256": h("plan"), "phase": plan.get("phase")},
        "network": {"name": "testnet", "passphrase_sha256": ev.TESTNET_PASSPHRASE_SHA256, "rpc_host": "soroban-testnet.stellar.org"},
        "git": {"commit": ZERO_COMMIT, "dirty": False},
        "deployer": {"address": ZERO_ACCOUNT, "confirmed_at": STAMP},
        "toolchain": {"stellar_bin_sha256": None},
        "salt_namespace": namespace,
        "parameters": {"live_until_ledger": "51000", "mandate_expires": "60000"},
        "artifacts": None,
        "contracts": {r: {"contract_id": ids[r], "wasm_hash": wasm[r], "expected_contract_id": ids[r],
                          "salt_label": salt_label(plan, r, namespace),
                          "salt": mf.sha256_text(salt_label(plan, r, namespace))} for r in ROLES},
        "steps": [], "history": [],
    }
    done_stages = ("build", "verify_artifacts", "predict", "identity", "upload", "deploy", "verify_deployment")
    for s in plan["steps"]:
        ok = s.get("stage") in done_stages
        outputs = {}
        for key in s.get("required_outputs", []):
            if key.endswith("contract_id"):
                outputs[key] = ids[s.get("constructs") or s.get("params", {}).get("role") or key.replace("_contract_id", "")]
            elif key == "wasm_hash":
                outputs[key] = wasm[s["id"].replace("upload_", "")]
            elif key == "address":
                outputs[key] = ZERO_ACCOUNT
            else:
                outputs[key] = h(s["id"] + key)
        attempt = {"attempt": 1, "started_at": STAMP, "finished_at": STAMP, "status": "succeeded",
                   "returncode": 0, "tx_hash": None}
        if ok and s.get("network") == "write":
            # Synthetic but strictly verifiable proof: a getTransaction SUCCESS that
            # names the hash printed for this attempt, bound by a confirmation record.
            tx = h(f"fixturetx|{run_id}|{s['id']}")
            ledger = 500 + len(m["steps"])
            resp = {"status": "SUCCESS", "txHash": tx, "ledger": ledger, "latestLedger": ledger + 5,
                    "_fixture": "synthetic response, never observed"}
            record = collector.build_record(run_id=run_id, step=s["id"], attempt=1, network=m["network"], tx_hash=tx,
                                            hash_source="cli_output", response=resp, bound_by="pipeline")
            attempt.update(tx_hash=tx, confirmation={
                "method": "rpc:getTransaction", "status": "SUCCESS", "ledger": ledger, "latest_ledger": ledger + 5,
                "response_sha256": record["response_sha256"], "record_sha256": record["record_sha256"], "record": record})
            outputs.update(tx_hash=tx, ledger=ledger)
        m["steps"].append({
            "id": s["id"], "kind": s["kind"], "network": s.get("network", "none"), "depends_on": list(s.get("depends_on", [])),
            "status": "succeeded" if ok else "pending", "blocked_by": [], "attempts": 1 if ok else 0,
            "attempts_log": [attempt] if ok else [],
            "started_at": STAMP if ok else None, "finished_at": STAMP if ok else None, "outputs": outputs if ok else {},
            "error": None, "command": None,
        })
    return m


CODES = {"mandate_revoked": ("mandate_gate", 10), "cap_exceeded": ("mandate_gate", 12),
         "recipient_out_of_scope": ("mandate_gate", 9), "recipient_ineligible": ("demo_identity", 1),
         "allowance_insufficient": ("rwa_token", 101)}


def _snap(snapshot: dict, mandate_id) -> dict:
    out = {"holder_balance": str(snapshot["holder_balance"]), "allowance": str(snapshot["allowance"]),
           "recipients": {k: str(v) for k, v in snapshot["recipients"].items()}}
    m = (snapshot.get("mandates") or {}).get(mandate_id)
    if m is not None:
        out["mandate"] = {"id": mandate_id, "consumed": str(m["consumed"]), "sequence": m["sequence"], "revoked": m["revoked"]}
    return out


def complete_docs(scenario_id: str, run_id: str, base_ledger: int) -> list:
    """Synthetic COMPLETE history of one scenario, derived from the reference
    model: every executable step is a terminal confirmation (SUCCESS or FAILED
    with its contract error code) and every pre-signature stays an off-chain
    authorisation. For interoperability tests only (fixture=true)."""
    spec = scn.load_spec(INFRA / "scenarios.v1.json")
    sc = next(x for x in spec["scenarios"] if x["id"] == scenario_id)
    trace = scn.run_scenario(spec, copy.deepcopy(sc))["trace"]
    letter = scenario_id.lower()
    docs = []
    for step, t in zip(sc["steps"], trace):
        op = {k: v for k, v in t["operation"].items() if v is not None and k != "eligible"}
        label = f"{scenario_id}-{step['n']}-complete"
        ledger = base_ledger + 10 * step["n"]
        if step["op"] == "presign_order":
            d = base(label, "offchain_authorization", scenario_id, step["n"], op, "signed_offchain",
                     method="agent-signer:auth-entry")
            d["offchain_order"] = {"signer": op["actor"], "mandate_id": op["mandate_id"], "sequence": op["sequence"],
                                   "signature_expiration_ledger": base_ledger + 1000, "payload_sha256": h("payload|" + label)}
        else:
            cls = "transaction_succeeded" if t["result"] == "accepted" else "transaction_failed"
            d = base(label, cls, scenario_id, step["n"], op, t["result"])
            confirmed(d, label, ledger, "SUCCESS" if cls == "transaction_succeeded" else "FAILED")
            if cls == "transaction_failed":
                role, code = CODES[step["reason"]]
                d["outcome"]["rejection"] = {"category": step["reason"], "layer": "contract", "basis": "contract_error_code",
                                             "contract_error": {"contract_role": role, "code": code},
                                             "message": "FIXTURE: complete synthetic history"}
            if op["kind"] in ("agent_transfer", "submit_presigned"):
                d["state"] = {"observed_via": "contract_read", "before": _snap(t["before"], op.get("mandate_id")),
                              "after": _snap(t["after"], op.get("mandate_id"))}
        d["provenance"]["run_id"] = run_id
        d["deployment"] = deployment(run_id=run_id)
        if d.get("links"):
            d["links"] = ev.explorer_links(EXPLORER, d["transaction"]["hash"],
                                           {"executor": d["deployment"]["contracts"]["executor"]["contract_id"]})
        docs.append(d)
    return docs


def complete_feeds() -> dict:
    spec = scn.load_spec(INFRA / "scenarios.v1.json")
    identities = json.loads((INFRA / "identities.json").read_text())
    plan = json.loads((INFRA / "deploy-plan.json").read_text())
    docs = complete_docs("C", "fixture-run-c", 2000) + complete_docs("D", "fixture-run-d", 3000)
    tech = ev.build_feed(spec, docs, identities, [fixture_manifest(plan, "fixture-run-c"), fixture_manifest(plan, "fixture-run-d")],
                         plan, EXPLORER, allow_fixtures=True, generated_at=STAMP, error_map=ERROR_MAP)
    return {"feed.complete.fixture.json": tech, "feed.public.complete.fixture.json": ev.public_projection(tech)}


def feeds() -> dict:
    spec = scn.load_spec(INFRA / "scenarios.v1.json")
    identities = json.loads((INFRA / "identities.json").read_text())
    plan = json.loads((INFRA / "deploy-plan.json").read_text())
    empty = ev.build_feed(spec, [], identities, [], plan, EXPLORER, generated_at=STAMP)
    docs = list(evidence_docs().values()) + [revoke_doc()]
    fixture = ev.build_feed(spec, docs, identities, [fixture_manifest(plan)], plan, EXPLORER,
                            allow_fixtures=True, generated_at=STAMP, error_map=ERROR_MAP)
    return {"feed.empty.json": empty, "feed.fixture.json": fixture, "feed.public.fixture.json": ev.public_projection(fixture)}


DELIVERY_NOTE = ("C-01 shared vectors (synthetic). Each case is a delivery directory exactly as it would be served "
                 "under public/testnet/: current.json + feeds/feed.v1.<sha256>.json. A consumer must reach the same verdict "
                 "as `mt7 feed check-delivery` (Python: evidence.check_delivery). `category` is the first problem class; "
                 "bytes are exact (see .gitattributes: -text).")


def _pointer(raw: bytes, doc: dict, **over) -> dict:
    digest = hashlib.sha256(raw).hexdigest()
    p = {"schema": ev.POINTER_SCHEMA, "feed": f"feeds/feed.v1.{digest}.json", "sha256": digest, "bytes": len(raw),
         "feed_kind": doc.get("feed_kind"), "projection": doc.get("projection"), "generated_at": doc.get("generated_at")}
    p.update(over)
    return p


def delivery_cases() -> dict:
    """{case: (files {relpath: bytes}, expectation)} for the C-01 consumer."""
    pub_empty = ev.public_projection(feeds()["feed.empty.json"])
    empty = (json.dumps(pub_empty, indent=2) + "\n").encode("utf-8")
    complete_doc = complete_feeds()["feed.public.complete.fixture.json"]
    complete = (json.dumps(complete_doc, indent=2) + "\n").encode("utf-8")
    technical_doc = feeds()["feed.fixture.json"]
    technical = (json.dumps(technical_doc, indent=2) + "\n").encode("utf-8")
    cases = {}

    def case(name, feed_bytes, pointer, expect, category, fixtures_expect=None, write_feed=True, feed_name=None):
        files = {}
        if pointer is not None:
            files["current.json"] = (json.dumps(pointer, indent=2) + "\n").encode("utf-8")
        if write_feed:
            files[feed_name or f"feeds/feed.v1.{hashlib.sha256(feed_bytes).hexdigest()}.json"] = feed_bytes
        cases[name] = (files, {"case": name, "production": expect, "with_fixtures": fixtures_expect or expect,
                               "category": category})

    case("ok-empty", empty, _pointer(empty, pub_empty), "accept", None)
    case("ok-complete-fixture", complete, _pointer(complete, complete_doc), "refuse", "fixture", "accept")
    crlf = empty.replace(b"\n", b"\r\n")
    case("crlf", crlf, _pointer(empty, pub_empty), "refuse", "size", feed_name=_pointer(empty, pub_empty)["feed"])
    case("truncated", empty[: len(empty) // 2], _pointer(empty, pub_empty), "refuse", "size",
         feed_name=_pointer(empty, pub_empty)["feed"])
    same_len = empty.replace(b'"empty"', b'"EMPTY"', 1)
    case("digest-mismatch", same_len, _pointer(empty, pub_empty), "refuse", "digest", feed_name=_pointer(empty, pub_empty)["feed"])
    for name, bad in (("invalid-json", b'{"schema_version": "mandate.testnet.feed/v1", '),
                      ("invalid-utf8", b'{"x": "\xff\xfe"}\n'),
                      ("utf8-bom", b"\xef\xbb\xbf" + empty)):
        case(name, bad, _pointer(bad, {}, feed_kind=pub_empty["feed_kind"], projection=pub_empty["projection"],
                                  generated_at=pub_empty["generated_at"]), "refuse", "utf8_json")
    for key, value in (("generated_at", "2026-01-01T00:00:00Z"), ("feed_kind", "real"), ("projection", "technical")):
        case(f"meta-{key.replace('_', '-')}", empty, _pointer(empty, pub_empty, **{key: value}), "refuse", "metadata")
    case("meta-generated-at-type", empty, _pointer(empty, pub_empty, generated_at=None), "refuse", "metadata")
    case("pointer-missing", empty, None, "refuse", "pointer")
    case("pointer-not-json", empty, None, "refuse", "pointer")
    cases["pointer-not-json"][0]["current.json"] = b"{schema: v1}\n"
    case("pointer-extra-field", empty, _pointer(empty, pub_empty, cache="max-age=60"), "refuse", "pointer")
    case("pointer-escape", empty, _pointer(empty, pub_empty, feed="../current.json"), "refuse", "path")
    case("pointer-name-sha-mismatch", empty, _pointer(empty, pub_empty, sha256="0" * 64), "refuse", "pointer")
    up = _pointer(empty, pub_empty)
    up["sha256"] = up["sha256"].upper()
    case("pointer-uppercase-sha", empty, up, "refuse", "pointer")
    case("pointer-bytes-bool", empty, _pointer(empty, pub_empty, bytes=True), "refuse", "pointer")
    case("pointer-bytes-wrong", empty, _pointer(empty, pub_empty, bytes=len(empty) + 1), "refuse", "size")
    case("feed-missing", empty, _pointer(empty, pub_empty), "refuse", "missing", write_feed=False)
    case("technical-projection", technical, _pointer(technical, technical_doc), "refuse", "public_validation",
         "refuse")
    return cases


def delivery_rendered() -> dict:
    out = {".gitattributes": b"* -text\n"}
    index = []
    for name, (files, expect) in sorted(delivery_cases().items()):
        for rel, data in files.items():
            out[f"{name}/{rel}"] = data
        index.append(expect)
    out["cases.json"] = (json.dumps({"note": DELIVERY_NOTE, "cases": index}, indent=2) + "\n").encode("utf-8")
    return out


def rendered() -> dict:
    out = {name: json.dumps(doc, indent=2) + "\n" for name, doc in evidence_docs().items()}
    out.update({name: json.dumps(doc, indent=2) + "\n" for name, doc in feeds().items()})
    out.update({name: json.dumps(doc, indent=2) + "\n" for name, doc in complete_feeds().items()})
    for digest, resp in sorted(RESPONSES.items()):
        out[f"responses/{digest}.json"] = json.dumps(resp, sort_keys=True, separators=(",", ":"))
    return out


if __name__ == "__main__":
    if "--write" in sys.argv:
        for old in list(EXAMPLES.glob("*.json")) + list(EXAMPLES.glob("responses/*.json")):
            old.unlink()
        (EXAMPLES / "responses").mkdir(exist_ok=True)
        for name, text in rendered().items():
            (EXAMPLES / name).write_text(text, encoding="utf-8")
        delivery = EXAMPLES / "delivery"
        if delivery.exists():
            shutil.rmtree(delivery)
        for rel, data in delivery_rendered().items():
            (delivery / rel).parent.mkdir(parents=True, exist_ok=True)
            (delivery / rel).write_bytes(data)
        print(f"wrote {len(rendered())} synthetic examples and {len(delivery_cases())} delivery cases")
    else:
        print("\n".join(sorted(rendered())))
