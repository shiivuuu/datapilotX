from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.claims import router as claims_router
from app.api.v1.datasets import router as datasets_router
from app.api.v1.health import router as health_router
from app.api.v1.resources import router as resources_router
from app.api.v1.verification import router as verification_router
from app.api.v1.workspaces import router as workspaces_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(workspaces_router)
api_v1_router.include_router(datasets_router)
api_v1_router.include_router(claims_router)
api_v1_router.include_router(verification_router)
api_v1_router.include_router(resources_router)
