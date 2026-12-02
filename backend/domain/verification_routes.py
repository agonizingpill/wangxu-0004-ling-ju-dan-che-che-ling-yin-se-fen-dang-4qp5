from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import verification
from domain.verification_contracts import GroupCreate, GroupIntake, VerificationSubmit

router = APIRouter(tags=["车铃验档"])

write = allow("operator", "admin")
read = allow()


def _response(dto: dict) -> dict:
    """同时给出平铺字段与 verification 包裹，便于不同调用方取用。"""
    return {**dto, "verification": dto, "job": dto.get("job")}


# --------------------------------------------------------------- 录测组（测次）

@router.post("/bells/{serial}/test-groups", status_code=201)
@router.post("/bells/{serial}/recordings", status_code=201)
def add_group_for_bell(serial: str, body: GroupIntake, actor=Depends(write)):
    with transaction() as conn:
        result = verification.add_group(conn, serial, body, actor["id"])
    return {"group": result["group"], "revoked_grades": result["revoked_grades"]}


@router.get("/bells/{serial}/test-groups")
@router.get("/bells/{serial}/recordings")
def list_groups_for_bell(serial: str, _user=Depends(read)):
    with transaction() as conn:
        groups = verification.list_groups(conn, serial)
    return {"serial": serial, "groups": groups, "items": groups, "count": len(groups)}


@router.post("/bell-test-groups", status_code=201)
@router.post("/bell-recordings", status_code=201)
def add_group_top(body: GroupCreate, actor=Depends(write)):
    with transaction() as conn:
        result = verification.add_group(conn, body.serial, body, actor["id"])
    return {"group": result["group"], "revoked_grades": result["revoked_grades"]}


@router.get("/bell-test-groups")
@router.get("/bell-recordings")
def list_groups_top(serial: str = Query(min_length=3, max_length=32), _user=Depends(read)):
    with transaction() as conn:
        groups = verification.list_groups(conn, serial)
    return {"serial": serial, "groups": groups, "items": groups, "count": len(groups)}


# ------------------------------------------------- 补测 + 验档同时提交（主入口）

@router.post("/bells/{serial}/verifications", status_code=202)
@router.post("/bells/{serial}/rechecks", status_code=202)
def submit_for_bell(serial: str, body: VerificationSubmit, actor=Depends(write)):
    with transaction() as conn:
        created = verification.submit(conn, serial, body, actor["id"])
    dto = verification.process_now(created["verification_id"])
    return _response(dto)


@router.post("/verifications", status_code=202)
@router.post("/bell-verifications", status_code=202)
def submit_top(body: VerificationSubmit, actor=Depends(write)):
    if not body.serial:
        raise DomainError(400, "serial is required in the request body")
    with transaction() as conn:
        created = verification.submit(conn, body.serial, body, actor["id"])
    dto = verification.process_now(created["verification_id"])
    return _response(dto)


# --------------------------------------------------------------- 查询当前验档

@router.get("/bells/{serial}/verification")
def current_for_bell(serial: str, _user=Depends(read)):
    with transaction() as conn:
        dto = verification.current_for_bell(conn, serial)
    if dto is None:
        return {
            "serial": serial, "verification": None, "status": "none",
            "state": "none", "band": None, "grade": None, "grade_no": None,
            "grade_code": None, "groups": [], "group_ids": [],
            "session_ids": [], "test_session_ids": [],
        }
    return _response(dto)


@router.get("/bells/{serial}/grade")
@router.get("/bells/{serial}/current-grade")
def current_grade(serial: str, _user=Depends(read)):
    with transaction() as conn:
        grade = verification.current_grade(conn, serial)
    return {"serial": serial, "grade": grade, "band": grade["band"] if grade else None}


@router.get("/bells/{serial}/verifications")
def history_for_bell(serial: str, limit: int = Query(50, ge=1, le=500), _user=Depends(read)):
    with transaction() as conn:
        rows = verification.list_verifications(conn, serial=serial, limit=limit)
    return {"serial": serial, "verifications": rows, "items": rows, "count": len(rows)}


@router.get("/verifications")
@router.get("/bell-verifications")
def list_verifications(
    serial: str | None = Query(default=None, min_length=3, max_length=32),
    limit: int = Query(100, ge=1, le=500),
    _user=Depends(read),
):
    with transaction() as conn:
        rows = verification.list_verifications(conn, serial=serial, limit=limit)
    return {"verifications": rows, "items": rows, "count": len(rows)}


@router.get("/verifications/{vid}")
@router.get("/bell-verifications/{vid}")
def detail(vid: int, _user=Depends(read)):
    return _response(verification.describe(vid))


# --------------------------------------------------------------- 中断恢复 / 重验

@router.post("/verifications/recover")
@router.post("/bell-verifications/recover")
def recover(actor=Depends(write)):
    return verification.recover_queued()


@router.post("/verifications/{vid}/process")
@router.post("/verifications/{vid}/resume")
@router.post("/verifications/{vid}/retry")
def process_one(vid: int, _actor=Depends(write)):
    return _response(verification.process_now(vid))


@router.post("/bells/{serial}/verification/process")
@router.post("/bells/{serial}/verification/resume")
def process_latest_for_bell(serial: str, _actor=Depends(write)):
    return _response(verification.process_latest_for_bell(serial))
