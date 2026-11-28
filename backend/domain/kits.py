from core.errors import DomainError
from domain.pairing_policy import match


def read(conn, code):
    kit = conn.execute("SELECT * FROM teaching_kits WHERE code=%s", (code,)).fetchone()
    if not kit:
        raise DomainError(404, "Teaching kit not found")
    items = conn.execute(
        """SELECT kb.side, g.* FROM kit_bells kb JOIN tone_grades g USING (run_id,serial)
           WHERE kit_code=%s ORDER BY side DESC""", (code,),
    ).fetchall()
    return {"kit": kit, "bells": items}


def pack(conn, run_id, code, shop, lead, echo, actor):
    if lead == echo:
        raise DomainError(409, "A kit requires two distinct bells")
    selected = conn.execute(
        "SELECT * FROM tone_grades WHERE run_id=%s AND serial=ANY(%s) ORDER BY serial FOR UPDATE",
        (run_id, [lead, echo]),
    ).fetchall()
    if len(selected) != 2:
        raise DomainError(409, "Both bells need grades in the same completed run")
    match(*selected)
    taken = conn.execute("SELECT serial FROM kit_bells WHERE serial=ANY(%s)", ([lead, echo],)).fetchone()
    if taken:
        raise DomainError(409, "A selected bell is already reserved in a kit")
    conn.execute(
        "INSERT INTO teaching_kits(code,run_id,receiving_shop,packed_by) VALUES (%s,%s,%s,%s)",
        (code, run_id, shop.strip(), actor),
    )
    conn.execute("INSERT INTO kit_bells VALUES (%s,%s,%s,'lead'),(%s,%s,%s,'echo')",
                 (code, run_id, lead, code, run_id, echo))
    return read(conn, code)


def dispatch(conn, code, actor):
    kit = conn.execute("SELECT * FROM teaching_kits WHERE code=%s FOR UPDATE", (code,)).fetchone()
    if not kit:
        raise DomainError(404, "Teaching kit not found")
    if kit["sealed_at"] is not None:
        raise DomainError(409, "The kit is already sealed for dispatch")
    if kit["packed_by"] == actor:
        raise DomainError(409, "A second staff member must seal the teaching kit")
    conn.execute("UPDATE teaching_kits SET sealed_at=now(),sealed_by=%s WHERE code=%s", (actor, code))
    return read(conn, code)
