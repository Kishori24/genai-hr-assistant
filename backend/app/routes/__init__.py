from fastapi import APIRouter

from .auth import router as auth_router
from .candidates import router as candidates_router
from .interviews import router as interviews_router

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth_router)
api_router.include_router(candidates_router)
api_router.include_router(interviews_router)

__all__ = ["api_router"]
