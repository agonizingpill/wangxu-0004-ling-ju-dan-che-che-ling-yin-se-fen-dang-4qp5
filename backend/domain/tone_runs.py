from core.errors import DomainError
from core.jobs import enqueue
from domain.intake_service import batch_by_code
from domain.kmeans_model import classify
from domain.measurements import paired

JOB = "assign-bell-tone-bands"


def submit(conn, reference, production, actor):
    ref, live = (batch_by_code(conn, code) for code in (reference, production))
    if (ref["lane"], live["lane"], ref["state"], live["state"]) != ("reference", "production", "sealed", "sealed"):
        raise DomainError(409, "A sealed reference batch and a sealed production batch are required")
    job = enqueue(conn, JOB, {"reference_code": reference, "production_code": production})
    run = conn.execute(
        """INSERT INTO tone_runs(reference_code, production_code, job_id, requested_by)
           VALUES (%s,%s,%s,%s) RETURNING *""",
        (reference, production, job["id"], actor),
    ).fetchone()
    return {"run": run, "job": job}


def describe(conn, run_id):
    item = conn.execute(
        """SELECT tone_runs.*, jobs.status, jobs.result, jobs.error
           FROM tone_runs JOIN jobs ON jobs.id=tone_runs.job_id WHERE tone_runs.id=%s""", (run_id,),
    ).fetchone()
    if not item:
        raise DomainError(404, "Tone run not found")
    grades = conn.execute("SELECT * FROM tone_grades WHERE run_id=%s ORDER BY serial", (run_id,)).fetchall()
    return {"run": item, "grades": grades}


def execute(conn, payload):
    reference = paired(conn, payload["reference_code"])
    production = paired(conn, payload["production_code"])
    run = conn.execute(
        "SELECT id FROM tone_runs WHERE reference_code=%s AND production_code=%s",
        (payload["reference_code"], payload["production_code"]),
    ).fetchone()
    if not run or len(reference) < 9 or len(production) < 2:
        raise DomainError(409, "Tone run has no usable recordings")
    grades, diagnostics = classify(reference, production)
    for grade in grades:
        conn.execute(
            """INSERT INTO tone_grades VALUES
               (%(run_id)s,%(serial)s,%(band)s,%(pitch_hz)s,%(sustain_ms)s,%(drop_db)s,%(distance)s)""",
            {"run_id": run["id"], **grade},
        )
    return {"graded": len(grades), **diagnostics}
