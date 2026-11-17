"""Exception types mapped onto CLI exit codes (plan 1.12)."""


class ProofAuditError(Exception):
    exit_code = 2

    def __init__(self, message, **detail):
        super().__init__(message)
        self.message = message
        self.detail = detail


class UsageError(ProofAuditError):
    exit_code = 2


class SchemaError(ProofAuditError):
    exit_code = 2

    def __init__(self, message, errors=None, **detail):
        super().__init__(message, errors=errors or [], **detail)
        self.errors = errors or []


class GateError(ProofAuditError):
    """A deterministic finding or a failed gate: exit 1."""
    exit_code = 1


class StaleError(ProofAuditError):
    exit_code = 3


class LockError(ProofAuditError):
    exit_code = 4


class WaitError(ProofAuditError):
    exit_code = 5


class IntegrityError(ProofAuditError):
    """The authority store no longer matches its hash chain / recorded artifact hashes, or a journal was
    quarantined. Every mutation is refused (exit 3) until a human runs `recover` / `repair-integrity`."""
    exit_code = 3
