"""Typed failures. Each maps to a stable process exit code (docs/TASK-007-RUNBOOK.md)."""


class MT7Error(Exception):
    exit_code = 1


class ConfigError(MT7Error):
    exit_code = 2


class PreflightFailed(MT7Error):
    exit_code = 3


class Blocked(MT7Error):
    """A step depends on something not yet available (e.g. Claude A interfaces)."""

    exit_code = 4


class ManifestError(MT7Error):
    exit_code = 5


class CommandFailed(MT7Error):
    exit_code = 6

    def __init__(self, message, returncode=None, stderr_tail=""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr_tail = stderr_tail


class ReconcileRequired(MT7Error):
    """A network-writing step may or may not have reached the ledger."""

    exit_code = 7


class NetworkWriteRefused(MT7Error):
    exit_code = 8


class EvidenceError(MT7Error):
    exit_code = 9


class ArtifactError(MT7Error):
    exit_code = 10


class TransactionFailed(MT7Error):
    """getTransaction confirmed the write FAILED in a ledger (terminal)."""

    exit_code = 11


EXIT_CODES = {
    0: "ok",
    1: "unexpected error",
    2: "configuration error",
    3: "preflight failed",
    4: "blocked by pending dependency",
    5: "manifest inconsistent",
    6: "external command failed",
    7: "reconciliation required (outcome of a network write unknown)",
    8: "network write refused by guard",
    9: "evidence invalid",
    10: "artifact missing or invalid",
    11: "network write confirmed FAILED in a ledger (terminal)",
}
