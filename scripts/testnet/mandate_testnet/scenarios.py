"""Reference model for the demonstration scenarios (A-G).

This is NOT the contract. It encodes the intended A9-H semantics in plain
Python so the scenario specification (infra/testnet/scenarios.v1.json) can be
checked for internal consistency offline, and so Testnet observations can
later be compared step by step against an independent expectation.

Operations are abstract on purpose; their binding to concrete contract
functions is pending Claude A (A-04/A-06).

R1: every model step also yields the operation it expects to observe
(actor, amount, recipient, mandate, sequence, contract role), so evidence
can be correlated with the exact step it claims to prove. `presign_order`
is an off-chain preparation (result `signed_offchain`), never an execution.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .errors import ConfigError

SCHEMA = "mandate.testnet.scenarios/v1"
OPS = (
    "agent_transfer",
    "presign_order",
    "submit_presigned",
    "revoke_mandate",
    "set_allowance",
    "set_eligibility",
)
REJECTION_CATEGORIES = (
    "mandate_revoked",
    "recipient_out_of_scope",
    "recipient_ineligible",
    "cap_exceeded",
    "allowance_insufficient",
    "balance_insufficient",
    "sequence_stale",
    "authorization_missing",
    "authorization_expired",
    "other",
    "inconclusive",
)
RESULTS = ("accepted", "rejected", "signed_offchain")
OFFCHAIN_OPS = ("presign_order",)
# Contract that must carry each abstract operation (role names of the plan).
CONTRACT_ROLE_FOR_OP = {
    "agent_transfer": "executor",
    "submit_presigned": "executor",
    "presign_order": "mandate_gate",  # the agent authorises Gate.transferred
    "revoke_mandate": "mandate_gate",
    "set_allowance": "rwa_token",
    "set_eligibility": "demo_identity",
}
BASELINE_ROLE_FOR_OP = {"agent_transfer": "baseline_spender", "set_allowance": "rwa_token"}


@dataclass
class Mandate:
    id: str
    agent: str
    cap: int
    payee: str
    spent: int = 0
    seq: int = 0
    revoked: bool = False


@dataclass
class World:
    balance: int
    allowance: int
    gated: bool
    eligible: set
    mandates: Dict[str, Mandate]
    recipients: Dict[str, int] = field(default_factory=dict)
    orders: Dict[str, dict] = field(default_factory=dict)

    def mandate_of(self, agent: str) -> Optional[Mandate]:
        return next((m for m in self.mandates.values() if m.agent == agent), None)

    def snapshot(self) -> dict:
        snap = {
            "holder_balance": self.balance,
            "allowance": self.allowance,
            "recipients": dict(sorted(self.recipients.items())),
        }
        if self.gated:
            snap["mandates"] = {
                m.id: {"consumed": m.spent, "sequence": m.seq, "revoked": m.revoked}
                for m in sorted(self.mandates.values(), key=lambda m: m.id)
            }
        return snap

    # checks -------------------------------------------------------------
    def transfer_violations(self, agent: str, amount: int, recipient: str, seq: Optional[int]) -> List[str]:
        v = []
        if self.gated:
            m = self.mandate_of(agent)
            if m is None:
                return ["authorization_missing"]
            if m.revoked:
                v.append("mandate_revoked")
            if recipient != m.payee:
                v.append("recipient_out_of_scope")
            if m.spent + amount > m.cap:
                v.append("cap_exceeded")
            if seq is not None and seq != m.seq:
                v.append("sequence_stale")
        if recipient not in self.eligible:
            v.append("recipient_ineligible")
        if amount > self.allowance:
            v.append("allowance_insufficient")
        if amount > self.balance:
            v.append("balance_insufficient")
        return v

    def _transfer(self, agent: str, amount: int, recipient: str, seq: Optional[int]) -> List[str]:
        v = self.transfer_violations(agent, amount, recipient, seq)
        if v:
            return v  # atomic: no partial effects
        self.balance -= amount
        self.allowance -= amount
        self.recipients[recipient] = self.recipients.get(recipient, 0) + amount
        if self.gated:
            m = self.mandate_of(agent)
            m.spent += amount
            m.seq += 1
        return []

    def expected_operation(self, step: dict) -> dict:
        """What evidence for this step must show (before the step is applied)."""
        op = step["op"]
        roles = CONTRACT_ROLE_FOR_OP if self.gated else BASELINE_ROLE_FOR_OP
        desc = {"kind": op, "contract_role": roles.get(op)}
        if op == "submit_presigned":
            o = self.orders.get(step["order"], {})
            desc.update(actor=o.get("agent"), amount=str(o.get("amount")), recipient=o.get("recipient"),
                        order=step["order"], sequence=o.get("seq"))
            m = self.mandate_of(o.get("agent")) if self.gated and o else None
            desc["mandate_id"] = m.id if m else None
        elif op in ("agent_transfer", "presign_order"):
            m = self.mandate_of(step["actor"]) if self.gated else None
            desc.update(actor=step["actor"], amount=str(step.get("amount")), recipient=step["recipient"],
                        mandate_id=m.id if m else None, sequence=m.seq if m else None)
            if op == "presign_order":
                desc["order"] = step["order"]
        elif op == "revoke_mandate":
            desc.update(actor=step.get("actor"), mandate_id=step["mandate"])
        elif op == "set_allowance":
            desc.update(actor=step.get("actor"), amount=str(step.get("amount")))
        elif op == "set_eligibility":
            desc.update(actor=step.get("actor"), recipient=step["subject"], eligible=step["eligible"])
        return desc

    def apply(self, step: dict) -> dict:
        op = step["op"]
        expected_op = self.expected_operation(step)
        before = self.snapshot()
        amount = int(step.get("amount", 0))
        violations: List[str] = []
        result = "accepted"
        if op == "agent_transfer":
            m = self.mandate_of(step["actor"]) if self.gated else None
            violations = self._transfer(step["actor"], amount, step["recipient"], m.seq if m else None)
        elif op == "presign_order":
            m = self.mandate_of(step["actor"]) if self.gated else None
            self.orders[step["order"]] = {
                "agent": step["actor"],
                "amount": amount,
                "recipient": step["recipient"],
                "seq": m.seq if m else None,
            }
            result = "signed_offchain"
        elif op == "submit_presigned":
            o = self.orders[step["order"]]
            violations = self._transfer(o["agent"], o["amount"], o["recipient"], o["seq"])
        elif op == "revoke_mandate":
            self.mandates[step["mandate"]].revoked = True
        elif op == "set_allowance":
            self.allowance = amount
        elif op == "set_eligibility":
            (self.eligible.add if step["eligible"] else self.eligible.discard)(step["subject"])
        else:
            raise ConfigError(f"unknown op {op}")
        if violations:
            result = "rejected"
        return {"result": result, "violations": violations, "before": before, "after": self.snapshot(),
                "operation": expected_op}


def load_spec(path: Path) -> dict:
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    if spec.get("schema_version") != SCHEMA:
        raise ConfigError(f"scenario spec schema_version must be {SCHEMA}")
    return spec


def fresh_world(spec: dict, gated: bool) -> World:
    p = spec["parameters"]
    fx = spec["fixture"]
    mandates = {
        m["id"]: Mandate(m["id"], m["agent"], int(m["cap"]), m["payee"]) for m in fx["mandates"]
    } if gated else {}
    return World(
        balance=int(p["initial_holder_balance"]),
        allowance=int(p["shared_allowance"]),
        gated=gated,
        eligible=set(fx["eligible"]),
        mandates=mandates,
    )


def run_scenario(spec: dict, scenario: dict) -> dict:
    world = fresh_world(spec, scenario.get("gated", True))
    trace = []
    for step in scenario["steps"]:
        outcome = world.apply(step)
        trace.append({"n": step["n"], "op": step["op"], **outcome})
    return {"id": scenario["id"], "trace": trace, "final": world.snapshot()}


def check_spec(spec: dict) -> List[str]:
    """Every expectation in the spec must match the reference model, and every
    expected rejection must have exactly one violated condition, so the
    scenario does not depend on the order in which the contract checks."""
    problems: List[str] = []
    ids = [s["id"] for s in spec["scenarios"]]
    if len(ids) != len(set(ids)):
        problems.append("duplicate scenario ids")
    for scenario in spec["scenarios"]:
        sid = scenario["id"]
        try:
            run = run_scenario(spec, copy.deepcopy(scenario))
        except (KeyError, ConfigError) as exc:
            problems.append(f"{sid}: cannot execute model ({exc})")
            continue
        for step, got in zip(scenario["steps"], run["trace"]):
            label = f"{sid}.{step['n']}"
            if step["op"] not in OPS:
                problems.append(f"{label}: unknown op")
            if (step["op"] in OFFCHAIN_OPS) != (step["expect"] == "signed_offchain"):
                problems.append(f"{label}: signed_offchain is the expectation of off-chain preparation only")
            if got["result"] != step["expect"]:
                problems.append(f"{label}: expected {step['expect']}, model says {got['result']} {got['violations']}")
            if step["expect"] == "rejected":
                if step.get("reason") not in REJECTION_CATEGORIES:
                    problems.append(f"{label}: rejection reason missing or unknown")
                if got["violations"] != [step.get("reason")]:
                    problems.append(f"{label}: expected sole violation {step.get('reason')}, model found {got['violations']}")
                if got["before"] != got["after"]:
                    problems.append(f"{label}: rejected step changed state")
        final = scenario.get("expected_final", {})
        required = {"holder_balance", "allowance", "recipients"} | ({"mandates"} if scenario.get("gated", True) else set())
        missing = sorted(required - set(final))
        if missing:
            problems.append(f"{sid}: expected_final must state the complete vector (missing {', '.join(missing)})")
        problems += [f"{sid}: final {p}" for p in vector_differences(final, normalize(run["final"]))]
        if scenario.get("profile", "testnet") not in ("testnet", "local_only"):
            problems.append(f"{sid}: profile must be testnet or local_only")
        for step in scenario["steps"]:
            for ref in step.get("after", []):
                if ref >= step["n"] or ref not in [s["n"] for s in scenario["steps"]]:
                    problems.append(f"{sid}.{step['n']}: 'after' must reference an earlier step")
    return problems


def normalize(value):
    """Model snapshot -> feed representation: amounts as decimal strings,
    sequences as integers, flags as booleans."""
    if isinstance(value, dict):
        return {k: (v if k == "sequence" or isinstance(v, bool) else normalize(v)) for k, v in value.items()}
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    return value


def vector_differences(expected, actual, path="") -> List[str]:
    diffs = []
    if isinstance(expected, dict) or isinstance(actual, dict):
        if not isinstance(expected, dict) or not isinstance(actual, dict):
            return [f"{path or 'value'} expected {expected!r}, model {actual!r}"]
        for key in sorted(set(expected) | set(actual)):
            sub = f"{path}.{key}" if path else key
            if key not in actual:
                diffs.append(f"{sub} expected {expected[key]!r}, model has none")
            elif key not in expected:
                diffs.append(f"{sub} missing from expected_final (model {actual[key]!r})")
            else:
                diffs += vector_differences(expected[key], actual[key], sub)
        return diffs
    if type(expected) is not type(actual) or expected != actual:
        return [f"{path} expected {expected!r}, model {actual!r}"]
    return []
