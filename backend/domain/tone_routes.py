from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from core.access import allow
from core.db import transaction
from domain import tone_runs

router = APIRouter(tags=["音色分档"])


class ToneRequest(BaseModel):
    reference: str = Field(min_length=3, max_length=32)
    production: str = Field(min_length=3, max_length=32)


@router.post("/tone-runs", status_code=202)
def submit(body: ToneRequest, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return tone_runs.submit(conn, body.reference, body.production, actor["id"])


@router.get("/tone-runs/{run_id}")
def detail(run_id: int, _=Depends(allow())):
    with transaction() as conn:
        return tone_runs.describe(conn, run_id)
