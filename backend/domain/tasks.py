from core.errors import DomainError
from domain import tone_runs, verification


def run(conn, kind, payload):
    if kind == tone_runs.JOB:
        return tone_runs.execute(conn, payload)
    if kind == verification.JOB:
        return verification.execute(conn, payload)
    raise DomainError(404, f"Unknown bell workshop job {kind}")
