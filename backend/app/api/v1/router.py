"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1 import health
from app.auth import router as auth_router
from app.catalog import router as catalog_router
from app.users import router as users_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth_router.router)
api_router.include_router(users_router.router)
api_router.include_router(catalog_router.router)
