REFERENCE = "REF-TONE-09"
PRODUCTION = "NORTH-LOT-18"


def fixture_rows():
    for group, pitch in enumerate((1200, 2470, 4350), 1):
        for offset in range(5):
            yield REFERENCE, f"R-{group}-{offset}", pitch + 21 * offset, 175 + group * 98 + 7 * offset, 13 + group
        for offset in range(2):
            yield PRODUCTION, f"N-{group}-{offset}", pitch + 25 + offset * 19, 180 + group * 98 + 12 * offset, 13 + group


def seed(conn):
    conn.execute(
        """INSERT INTO bell_batches VALUES
           (%s,'南曲社区维修队','2026-11-23','reference','sealed'),
           (%s,'石阶骑行工坊','2026-11-24','production','sealed')
           ON CONFLICT DO NOTHING""", (REFERENCE, PRODUCTION),
    )
    for batch, serial, pitch, sustain, drop in fixture_rows():
        conn.execute("INSERT INTO bells VALUES (%s,%s,'spring','brass') ON CONFLICT DO NOTHING", (serial, batch))
        for position, level in (("bench", 86), ("corridor", 86 - drop)):
            conn.execute("INSERT INTO bell_readings VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                         (serial, position, pitch, sustain, level))
    # 封档原录测照存：把每枚铃的台架/走廊双测幂等登记为最早的 original 测次组，
    # 供验档取「最近两组」时与新补测配对判档。
    from domain.verification import ensure_original_groups

    for row in conn.execute("SELECT serial FROM bells ORDER BY serial").fetchall():
        ensure_original_groups(conn, row["serial"])
