from typing import Literal

from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import intake_service
from domain.intake_contracts import BatchIntake, BellIntake, Reading
from domain.measurements import paired

router = APIRouter(tags=["录测批次"])
write = Depends(allow("operator", "admin"))


@router.get("/bell-batches")
def batches(_=Depends(allow())):
    with transaction() as conn:
        rows = conn.execute("SELECT * FROM bell_batches ORDER BY recorded_on DESC,code LIMIT 100").fetchall()
    return {"batches": rows}


@router.post("/bell-batches", status_code=201)
def create(body: BatchIntake, _=write):
    with transaction() as conn:
        return intake_service.create_batch(conn, body)


@router.get("/bell-batches/{code}")
def detail(code: str, _=Depends(allow())):
    with transaction() as conn:
        batch = intake_service.batch_by_code(conn, code)
        return {"batch": batch, "paired_measurements": paired(conn, code)[:100]}


@router.post("/bell-batches/{code}/bells", status_code=201)
def register(code: str, body: BellIntake, _=write):
    with transaction() as conn:
        return intake_service.register(conn, code, body)


@router.put("/bells/{serial}/readings/{position}")
def read(serial: str, position: Literal["bench", "corridor"], body: Reading, _=write):
    with transaction() as conn:
        return intake_service.record(conn, serial, position, body)


@router.post("/bell-batches/{code}/seal")
def seal(code: str, _=write):
    with transaction() as conn:
        return intake_service.seal(conn, code)
