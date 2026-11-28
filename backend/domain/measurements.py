from core.errors import DomainError


def paired(conn, batch_code):
    return conn.execute(
        """SELECT b.serial, near.pitch_hz, near.sustain_ms, near.level_db-far.level_db AS drop_db,
                  abs(near.pitch_hz-far.pitch_hz) AS pitch_delta
           FROM bells b
           JOIN bell_readings near ON near.serial=b.serial AND near.position='bench'
           JOIN bell_readings far ON far.serial=b.serial AND far.position='corridor'
           WHERE b.batch_code=%s ORDER BY b.serial""",
        (batch_code,),
    ).fetchall()


def check_measurements(conn, batch):
    rows = paired(conn, batch["code"])
    total = conn.execute("SELECT count(*) AS n FROM bells WHERE batch_code=%s", (batch["code"],)).fetchone()["n"]
    minimum = 9 if batch["lane"] == "reference" else 2
    if len(rows) < minimum or len(rows) != total:
        raise DomainError(409, f"At least {minimum} bells with paired readings are required and every bell must be measured")
    if any(not 4 <= row["drop_db"] <= 34 or row["pitch_delta"] > 80 for row in rows):
        raise DomainError(409, "Repeat the bench/corridor readings: pitch or distance drop is inconsistent")
    if batch["lane"] == "reference" and len({(r["pitch_hz"], r["sustain_ms"], r["drop_db"]) for r in rows}) < 3:
        raise DomainError(409, "The reference batch must cover three distinct tone signatures")
