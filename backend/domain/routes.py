from fastapi import APIRouter

from domain import intake_routes, kit_routes, tone_routes, verification_routes

router = APIRouter()
for module in (intake_routes, tone_routes, kit_routes, verification_routes):
    router.include_router(module.router)
