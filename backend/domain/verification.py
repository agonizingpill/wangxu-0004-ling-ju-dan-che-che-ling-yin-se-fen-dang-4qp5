"""生产铃验档（grade verification）。

规则落点：
- 同一枚铃的每个时段录测是一个「录测组（测次）」，每组台架、走廊各一次；
  封档原录测（bell_readings）幂等落成 source='original' 的组，原数据照存。
- 验档始终取该铃收下顺序最新的两组（seq 最大的两组），用同一个参考批拟合的
  模型分别判档；两组同档才 issued 出档号，缺组或异档为 pending（待复测）。
- 新补测一在事务内收下，该铃当前有效档号立即 revoked（撤下）；补测与验档
  在同一个提交请求里完成。
- 验档以 jobs 任务执行；中断后由 worker / process / recover 重新执行，
  execute 每次都按当时最新两组重算，不使用提交时快照。
"""

import logging

from psycopg.types.json import Jsonb

from core.db import transaction
from core.errors import DomainError
from core.jobs import enqueue
from domain.intake_service import batch_by_code
from domain.kmeans_model import classify
from domain.measurements import paired

log = logging.getLogger(__name__)

JOB = "verify-bell-grade"

STATUS_QUEUED = "queued"
STATUS_PENDING = "pending"        # 待复测：缺组或两组异档
STATUS_ISSUED = "issued"          # 两组同档，已出档号
STATUS_REVOKED = "revoked"        # 新补测收下，原档号撤下
STATUS_FAILED = "failed"

REASON_MISSING = "missing_groups"
REASON_MISMATCH = "band_mismatch"
REASON_ISSUED = "issued"
REASON_REVOKED = "new_supplement_received"

MESSAGES = {
    REASON_MISSING: "最新两组录测不齐，缺组，待复测",
    REASON_MISMATCH: "两组判档不一致，待复测",
    REASON_ISSUED: "两组同档，已出档号",
    REASON_REVOKED: "新补测已收下，原档号撤下",
    STATUS_QUEUED: "验档排队中",
    STATUS_FAILED: "验档处理失败",
}


# ---------------------------------------------------------------- 基础查询

def _field(value, name):
    if isinstance(value, dict):
        return value[name]
    return getattr(value, name)


def lock_bell(conn, serial):
    row = conn.execute(
        "SELECT serial, batch_code FROM bells WHERE serial=%s FOR UPDATE", (serial,)
    ).fetchone()
    if row is None:
        raise DomainError(404, "Bell serial not found")
    return row


def resolve_reference(conn, code=None):
    if code:
        batch = batch_by_code(conn, code)
        if batch["lane"] != "reference":
            raise DomainError(409, "Verification must use a reference batch")
        if batch["state"] != "sealed":
            raise DomainError(409, "The reference batch must be sealed before grading")
        return batch
    row = conn.execute(
        "SELECT * FROM bell_batches WHERE lane='reference' AND state='sealed' "
        "ORDER BY recorded_on DESC, code LIMIT 1"
    ).fetchone()
    if row is None:
        raise DomainError(409, "No sealed reference batch is available for verification")
    return row


def validate_pair(bench, corridor):
    """与封批同一套录测质量约束：衰减 4–34 dB、位置间基频差 <= 80 Hz。"""
    drop = _field(bench, "level_db") - _field(corridor, "level_db")
    pitch_delta = abs(_field(bench, "pitch_hz") - _field(corridor, "pitch_hz"))
    if not (4 <= drop <= 34):
        raise DomainError(
            409,
            "Repeat the bench/corridor readings: sound-pressure drop must be between 4 and 34 dB",
        )
    if pitch_delta > 80:
        raise DomainError(
            409,
            "Repeat the bench/corridor readings: position pitch difference must not exceed 80 Hz",
        )
    return {"drop_db": float(drop), "pitch_delta": float(pitch_delta)}


def ensure_original_groups(conn, serial):
    """把封档批次里的原台架/走廊双测幂等登记为该铃最早的 original 组（seq=0）。"""
    existing = conn.execute(
        "SELECT id FROM bell_test_groups WHERE serial=%s AND source='original' LIMIT 1",
        (serial,),
    ).fetchone()
    if existing is not None:
        return existing["id"]
    pair = conn.execute(
        """
        SELECT bb.recorded_on AS recorded_on,
               near.pitch_hz AS bench_pitch, near.sustain_ms AS bench_sustain,
               near.level_db AS bench_level,
               far.pitch_hz AS corridor_pitch, far.sustain_ms AS corridor_sustain,
               far.level_db AS corridor_level
        FROM bells b
        JOIN bell_batches bb ON bb.code = b.batch_code
        JOIN bell_readings near ON near.serial = b.serial AND near.position = 'bench'
        JOIN bell_readings far  ON far.serial = b.serial  AND far.position = 'corridor'
        WHERE b.serial = %s
        """,
        (serial,),
    ).fetchone()
    if pair is None:
        return None
    inserted = conn.execute(
        """
        INSERT INTO bell_test_groups(serial, seq, source, note, received_at)
        VALUES (%s, 0, 'original', '封档原录测', %s)
        ON CONFLICT (serial, seq) DO NOTHING
        RETURNING id
        """,
        (serial, pair["recorded_on"]),
    ).fetchone()
    if inserted is None:
        return conn.execute(
            "SELECT id FROM bell_test_groups WHERE serial=%s AND source='original' LIMIT 1",
            (serial,),
        ).fetchone()["id"]
    gid = inserted["id"]
    for position, pitch, sustain, level in (
        ("bench", pair["bench_pitch"], pair["bench_sustain"], pair["bench_level"]),
        ("corridor", pair["corridor_pitch"], pair["corridor_sustain"], pair["corridor_level"]),
    ):
        conn.execute(
            """
            INSERT INTO bell_test_group_readings(group_id, position, pitch_hz, sustain_ms, level_db)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (gid, position, pitch, sustain, level),
        )
    return gid


def insert_group(conn, serial, pair, *, source="supplement", actor=None, note=None):
    """调用方须已持有该铃的行锁；seq 按收下顺序递增。"""
    bench, corridor = pair
    validate_pair(bench, corridor)
    next_seq = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM bell_test_groups WHERE serial=%s",
        (serial,),
    ).fetchone()["next_seq"]
    gid = conn.execute(
        """
        INSERT INTO bell_test_groups(serial, seq, source, note, created_by)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (serial, next_seq, source, note, actor),
    ).fetchone()["id"]
    for position, reading in (("bench", bench), ("corridor", corridor)):
        conn.execute(
            """
            INSERT INTO bell_test_group_readings(group_id, position, pitch_hz, sustain_ms, level_db)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (gid, position, _field(reading, "pitch_hz"),
             _field(reading, "sustain_ms"), _field(reading, "level_db")),
        )
    return gid


def revoke_live_grades(conn, serial, reason=REASON_REVOKED):
    """新补测一收下：立即撤下该铃所有仍有效的档号。"""
    rows = conn.execute(
        """
        UPDATE bell_verifications
           SET status = %s, revoked_at = now(), revoke_reason = %s
         WHERE serial = %s AND status = %s AND revoked_at IS NULL
        RETURNING id, band
        """,
        (STATUS_REVOKED, reason, serial, STATUS_ISSUED),
    ).fetchall()
    return [dict(row) for row in rows]


def load_groups(conn, serial, limit=None):
    sql = "SELECT * FROM bell_test_groups WHERE serial=%s ORDER BY seq DESC, id DESC"
    if limit is not None:
        sql += f" LIMIT {int(limit)}"
    groups = conn.execute(sql, (serial,)).fetchall()
    result = []
    for group in groups:
        readings = {
            row["position"]: dict(row)
            for row in conn.execute(
                """
                SELECT position, pitch_hz, sustain_ms, level_db
                  FROM bell_test_group_readings WHERE group_id = %s
                """,
                (group["id"],),
            ).fetchall()
        }
        result.append({**dict(group), "readings": readings})
    return result


def group_feature(group):
    bench = group["readings"]["bench"]
    corridor = group["readings"]["corridor"]
    return {
        "serial": f"g{group['id']}",
        "pitch_hz": float(bench["pitch_hz"]),
        "sustain_ms": float(bench["sustain_ms"]),
        "drop_db": float(bench["level_db"] - corridor["level_db"]),
    }


# ---------------------------------------------------------------- 判档与执行

def _classify_two(conn, reference_code, older, newer):
    reference = paired(conn, reference_code)
    if len(reference) < 9:
        raise DomainError(409, "Reference batch has no usable sealed recordings")
    features = [group_feature(older), group_feature(newer)]
    grades, diagnostics = classify(reference, features)
    by_group = {}
    for grade in grades:
        gid = int(grade["serial"][1:])
        by_group[gid] = grade
    return reference, by_group, diagnostics


def evaluate(conn, verification, newest):
    """按给定的最新两组（[最新, 次新]）计算并落库验档结果。返回可 JSON 化摘要。"""
    vid = verification["id"]
    serial = verification["serial"]
    ref_code = verification["reference_code"]
    already_revoked = verification["status"] == STATUS_REVOKED

    if len(newest) < 2 or any("bench" not in g["readings"] or "corridor" not in g["readings"]
                              for g in newest):
        only = newest[0] if newest else None
        detail = {"group_count": len(newest), "reason": REASON_MISSING}
        conn.execute(
            """
            UPDATE bell_verifications
               SET status = %s, reason = %s, band = NULL,
                   group_a_id = NULL, group_b_id = %s,
                   band_a = NULL, band_b = NULL, detail = %s, processed_at = now()
             WHERE id = %s
            """,
            (STATUS_PENDING, REASON_MISSING, only["id"] if only else None,
             Jsonb(detail), vid),
        )
        return {
            "verification_id": vid, "serial": serial, "status": STATUS_PENDING,
            "reason": REASON_MISSING,
            "group_ids": [g["id"] for g in newest],
            "message": MESSAGES[REASON_MISSING],
        }

    newer, older = newest[0], newest[1]  # newest 按 seq 降序
    _reference, by_group, diagnostics = _classify_two(conn, ref_code, older, newer)
    grade_a = by_group[older["id"]]
    grade_b = by_group[newer["id"]]
    band_a, band_b = int(grade_a["band"]), int(grade_b["band"])

    detail = {
        "reference": diagnostics,
        "groups": [
            {"group_id": older["id"], "role": "older", "band": band_a,
             "distance": grade_a["distance"], **group_feature(older)},
            {"group_id": newer["id"], "role": "newer", "band": band_b,
             "distance": grade_b["distance"], **group_feature(newer)},
        ],
    }

    if band_a != band_b:
        conn.execute(
            """
            UPDATE bell_verifications
               SET status = %s, reason = %s, band = NULL,
                   group_a_id = %s, group_b_id = %s,
                   band_a = %s, band_b = %s, detail = %s,
                   processed_at = now(), issued_at = NULL
             WHERE id = %s
            """,
            (STATUS_PENDING, REASON_MISMATCH, older["id"], newer["id"],
             band_a, band_b, Jsonb(detail), vid),
        )
        return {
            "verification_id": vid, "serial": serial, "status": STATUS_PENDING,
            "reason": REASON_MISMATCH, "band_a": band_a, "band_b": band_b,
            "group_ids": [older["id"], newer["id"]],
            "message": f"{MESSAGES[REASON_MISMATCH]}（第{band_a}档 / 第{band_b}档）",
        }

    # 两组同档 -> 出档号。若这张单已被新补测撤下，重算只留痕，不再发档号。
    if already_revoked:
        conn.execute(
            """
            UPDATE bell_verifications
               SET reason = %s, group_a_id = %s, group_b_id = %s,
                   band_a = %s, band_b = %s, band = %s, detail = %s,
                   processed_at = now()
             WHERE id = %s
            """,
            (REASON_REVOKED, older["id"], newer["id"], band_a, band_b, band_a,
             Jsonb(detail), vid),
        )
        return {
            "verification_id": vid, "serial": serial, "status": STATUS_REVOKED,
            "reason": REASON_REVOKED, "band": band_a,
            "group_ids": [older["id"], newer["id"]],
            "message": MESSAGES[REASON_REVOKED],
        }

    # 并发/重跑兜底：同一枚铃只保留一张有效档号。
    conn.execute(
        """
        UPDATE bell_verifications
           SET status = %s, revoked_at = COALESCE(revoked_at, now()),
               revoke_reason = COALESCE(revoke_reason, 'superseded_by_latest_verification')
         WHERE serial = %s AND status = %s AND id <> %s
        """,
        (STATUS_REVOKED, serial, STATUS_ISSUED, vid),
    )
    conn.execute(
        """
        UPDATE bell_verifications
           SET status = %s, reason = %s, band = %s,
               group_a_id = %s, group_b_id = %s,
               band_a = %s, band_b = %s, detail = %s,
               processed_at = now(), issued_at = COALESCE(issued_at, now()),
               revoked_at = NULL, revoke_reason = NULL
         WHERE id = %s
        """,
        (STATUS_ISSUED, REASON_ISSUED, band_a, older["id"], newer["id"],
         band_a, band_b, Jsonb(detail), vid),
    )
    return {
        "verification_id": vid, "serial": serial, "status": STATUS_ISSUED,
        "reason": REASON_ISSUED, "band": band_a,
        "group_ids": [older["id"], newer["id"]],
        "message": f"两组同属第{band_a}档，档号 {band_a} 已发出",
    }


def execute(conn, payload):
    """worker / 恢复入口：按收下的最新两组接着验。"""
    vid = payload["verification_id"]
    bare = conn.execute(
        "SELECT id, serial, status FROM bell_verifications WHERE id=%s", (vid,)
    ).fetchone()
    if bare is None:
        raise DomainError(404, "Bell verification not found")
    lock_bell(conn, bare["serial"])
    verification = conn.execute(
        "SELECT * FROM bell_verifications WHERE id=%s FOR UPDATE", (vid,)
    ).fetchone()
    ensure_original_groups(conn, verification["serial"])
    newest = load_groups(conn, verification["serial"], limit=2)
    return evaluate(conn, verification, newest)


# ---------------------------------------------------------------- 提交用例

def add_group(conn, serial, body, actor):
    lock_bell(conn, serial)
    if hasattr(body, "pair"):
        try:
            pair = body.pair()
        except ValueError as exc:
            raise DomainError(422, str(exc)) from None
    else:
        pair = body
    gid = insert_group(conn, serial, pair, source="supplement", actor=actor, note=getattr(body, "note", None))
    revoked = revoke_live_grades(conn, serial)
    group = get_group_dto(conn, gid)
    return {"group": group, "revoked_grades": revoked}


def submit(conn, serial, body, actor):
    """补测 + 验档同一事务提交：收下新组（若有）-> 撤旧档号 -> 建验档单 -> 入队。"""
    lock_bell(conn, serial)
    new_group_id = None
    if body.has_supplement():
        new_group_id = insert_group(
            conn, serial, body.pair(), source="supplement", actor=actor, note=body.note
        )
    revoked = revoke_live_grades(conn, serial)
    reference = resolve_reference(conn, body.reference)
    verification = conn.execute(
        """
        INSERT INTO bell_verifications(serial, reference_code, status, requested_by)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (serial, reference["code"], STATUS_QUEUED, actor),
    ).fetchone()
    vid = verification["id"]
    job = enqueue(conn, JOB, {"verification_id": vid})
    conn.execute(
        "UPDATE bell_verifications SET job_id=%s WHERE id=%s", (job["id"], vid)
    )
    return {
        "verification_id": vid,
        "job_id": job["id"],
        "group_id": new_group_id,
        "revoked_grades": revoked,
    }


def process_now(verification_id):
    """在独立事务里立即执行一张验档单（无 worker 环境 / 中断恢复 / 同步提交用）。"""
    with transaction() as conn:
        target = conn.execute(
            "SELECT job_id FROM bell_verifications WHERE id=%s", (verification_id,)
        ).fetchone()
        if target is None:
            raise DomainError(404, "Bell verification not found")
        job_id = target["job_id"]
        if job_id is not None:
            job = conn.execute(
                "SELECT id, status FROM jobs WHERE id=%s FOR UPDATE", (job_id,)
            ).fetchone()
            if job is not None and job["status"] == "queued":
                result = execute(conn, {"verification_id": verification_id})
                conn.execute(
                    "UPDATE jobs SET status='succeeded', result=%s, completed_at=now() WHERE id=%s",
                    (Jsonb(result), job_id),
                )
            else:
                execute(conn, {"verification_id": verification_id})
        else:
            execute(conn, {"verification_id": verification_id})
    return describe(verification_id)


def recover_queued():
    """中断恢复：把所有仍排队的验档单按最新两组重跑一遍。"""
    with transaction() as conn:
        ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM bell_verifications WHERE status=%s ORDER BY id",
                (STATUS_QUEUED,),
            ).fetchall()
        ]
    recovered = []
    for vid in ids:
        try:
            dto = process_now(vid)
            recovered.append({"verification_id": vid, "status": dto["status"]})
        except Exception:
            log.exception("Recovered verification %s failed", vid)
            recovered.append({"verification_id": vid, "status": STATUS_FAILED})
    return {"recovered": len(recovered), "items": recovered}


def process_latest_for_bell(serial):
    with transaction() as conn:
        lock_bell(conn, serial)
        row = conn.execute(
            "SELECT id FROM bell_verifications WHERE serial=%s ORDER BY id DESC LIMIT 1",
            (serial,),
        ).fetchone()
    if row is None:
        raise DomainError(404, "No verification exists for this bell")
    return process_now(row["id"])


# ---------------------------------------------------------------- 读取 / DTO

def reading_dict(row):
    return {
        "pitch_hz": row["pitch_hz"],
        "sustain_ms": row["sustain_ms"],
        "level_db": row["level_db"],
    }


def get_group_dto(conn, group_id, band=None, distance=None):
    group = conn.execute(
        "SELECT * FROM bell_test_groups WHERE id=%s", (group_id,)
    ).fetchone()
    if group is None:
        return None
    readings = {
        row["position"]: reading_dict(row)
        for row in conn.execute(
            "SELECT position, pitch_hz, sustain_ms, level_db "
            "FROM bell_test_group_readings WHERE group_id=%s",
            (group_id,),
        ).fetchall()
    }
    bench, corridor = readings.get("bench"), readings.get("corridor")
    dto = dict(group)
    dto.update(
        {
            "group_id": group["id"],
            "session_id": group["id"],
            "test_session_id": group["id"],
            "readings": readings,
            "bench": bench,
            "corridor": corridor,
            "band": band,
            "grade": band,
            "distance": distance,
        }
    )
    if bench and corridor:
        dto["features"] = {
            "pitch_hz": bench["pitch_hz"],
            "sustain_ms": bench["sustain_ms"],
            "drop_db": bench["level_db"] - corridor["level_db"],
        }
    return dto


def describe(verification_id):
    """在独立事务里返回一张验档单的完整视图（含实际使用的两个测次）。"""
    with transaction() as conn:
        return _describe(conn, verification_id)


def _describe(conn, vid):
    v = conn.execute("SELECT * FROM bell_verifications WHERE id=%s", (vid,)).fetchone()
    if v is None:
        raise DomainError(404, "Bell verification not found")
    job = None
    if v["job_id"] is not None:
        job = conn.execute(
            "SELECT id, kind, status, result, error, created_at, completed_at "
            "FROM jobs WHERE id=%s",
            (v["job_id"],),
        ).fetchone()
        if job is not None:
            job = dict(job)

    band_by_group = {}
    for item in (v["detail"] or {}).get("groups", []):
        band_by_group[item["group_id"]] = item

    groups = []
    for gid, fallback_band in ((v["group_a_id"], v["band_a"]), (v["group_b_id"], v["band_b"])):
        if gid is None:
            continue
        meta = band_by_group.get(gid, {})
        groups.append(
            get_group_dto(
                conn, gid,
                band=meta.get("band", fallback_band),
                distance=meta.get("distance"),
            )
        )

    group_ids = [g["id"] for g in groups]
    band = v["band"]
    dto = dict(v)
    dto.update(
        {
            "verification_id": v["id"],
            "reference": v["reference_code"],
            "state": v["status"],
            "message": MESSAGES.get(v["reason"], MESSAGES.get(v["status"], "")),
            "band": band,
            "grade": band,
            "grade_no": band,
            "grade_code": str(band) if band is not None else None,
            "groups": groups,
            "group_ids": group_ids,
            "used_group_ids": group_ids,
            "session_ids": group_ids,
            "test_session_ids": group_ids,
            "job": job,
        }
    )
    return dto


def current_for_bell(conn, serial):
    bell = conn.execute("SELECT serial FROM bells WHERE serial=%s", (serial,)).fetchone()
    if bell is None:
        raise DomainError(404, "Bell serial not found")
    v = conn.execute(
        "SELECT id FROM bell_verifications WHERE serial=%s ORDER BY id DESC LIMIT 1",
        (serial,),
    ).fetchone()
    if v is None:
        return None
    return _describe(conn, v["id"])


def current_grade(conn, serial):
    row = conn.execute(
        """
        SELECT v.* FROM bell_verifications v
        WHERE v.serial=%s AND v.status=%s
        ORDER BY v.id DESC LIMIT 1
        """,
        (serial, STATUS_ISSUED),
    ).fetchone()
    if row is None:
        return None
    return {
        "serial": serial,
        "verification_id": row["id"],
        "band": row["band"],
        "grade": row["band"],
        "grade_no": row["band"],
        "grade_code": str(row["band"]),
        "issued_at": row["issued_at"],
        "group_ids": [gid for gid in (row["group_a_id"], row["group_b_id"]) if gid is not None],
    }


def list_verifications(conn, serial=None, limit=100):
    limit = max(1, min(int(limit), 500))
    if serial:
        rows = conn.execute(
            """
            SELECT v.*, j.status AS job_status, j.error AS job_error
              FROM bell_verifications v
              LEFT JOIN jobs j ON j.id = v.job_id
             WHERE v.serial=%s
             ORDER BY v.id DESC LIMIT %s
            """,
            (serial, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT v.*, j.status AS job_status, j.error AS job_error
              FROM bell_verifications v
              LEFT JOIN jobs j ON j.id = v.job_id
             ORDER BY v.id DESC LIMIT %s
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def list_groups(conn, serial):
    if conn.execute("SELECT 1 FROM bells WHERE serial=%s", (serial,)).fetchone() is None:
        raise DomainError(404, "Bell serial not found")
    ensure_original_groups(conn, serial)
    return [get_group_dto(conn, g["id"]) for g in load_groups(conn, serial)]
