from core.errors import DomainError
from domain import tone_runs


def run(conn, kind, payload):
    if kind != tone_runs.JOB:
        raise DomainError(404, f"Unknown bell workshop job {kind}")
    return tone_runs.execute(conn, payload)
