from core.errors import DomainError
from domain.measurements import check_measurements


def batch_by_code(conn, code, *, lock=False):
    query = "SELECT * FROM bell_batches WHERE code=%s"
    if lock:
        query += " FOR UPDATE"
    row = conn.execute(query, (code,)).fetchone()
    if not row:
        raise DomainError(404, "Recording batch not found")
    return row


def open_batch(conn, code):
    row = batch_by_code(conn, code, lock=True)
    if row["state"] != "open":
        raise DomainError(409, "Measurements in a sealed batch are immutable")
    return row


def create_batch(conn, body):
    return conn.execute(
        "INSERT INTO bell_batches(code,sponsor,recorded_on,lane) VALUES (%s,%s,%s,%s) RETURNING *",
        (body.code, body.sponsor.strip(), body.recorded_on, body.lane),
    ).fetchone()


def register(conn, code, body):
    open_batch(conn, code)
    return conn.execute(
        "INSERT INTO bells(serial,batch_code,striker,material) VALUES (%s,%s,%s,%s) RETURNING *",
        (body.serial, code, body.striker, body.material),
    ).fetchone()


def record(conn, serial, position, body):
    owner = conn.execute("SELECT batch_code FROM bells WHERE serial=%s", (serial,)).fetchone()
    if not owner:
        raise DomainError(404, "Bell serial not found")
    open_batch(conn, owner["batch_code"])
    return conn.execute(
        """INSERT INTO bell_readings VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT (serial,position) DO UPDATE SET pitch_hz=excluded.pitch_hz,
           sustain_ms=excluded.sustain_ms,level_db=excluded.level_db RETURNING *""",
        (serial, position, body.pitch_hz, body.sustain_ms, body.level_db),
    ).fetchone()


def seal(conn, code):
    batch = open_batch(conn, code)
    check_measurements(conn, batch)
    return conn.execute("UPDATE bell_batches SET state='sealed' WHERE code=%s RETURNING *", (code,)).fetchone()
