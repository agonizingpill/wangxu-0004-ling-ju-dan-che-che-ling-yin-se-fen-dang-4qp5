from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from core.access import allow
from core.db import transaction
from domain import kits

router = APIRouter(tags=["教学铃盒"])


class TeachingKit(BaseModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,31}$")
    run_id: int = Field(gt=0)
    receiving_shop: str = Field(min_length=2, max_length=100)
    lead: str = Field(min_length=3, max_length=32)
    echo: str = Field(min_length=3, max_length=32)


@router.post("/teaching-kits", status_code=201)
def pack(body: TeachingKit, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return kits.pack(conn, body.run_id, body.code, body.receiving_shop, body.lead, body.echo, actor["id"])


@router.get("/teaching-kits/{code}")
def read(code: str, _=Depends(allow())):
    with transaction() as conn:
        return kits.read(conn, code)


@router.post("/teaching-kits/{code}/dispatch")
def dispatch(code: str, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return kits.dispatch(conn, code, actor["id"])
