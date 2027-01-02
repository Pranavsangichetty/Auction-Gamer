"""Version 1 API router."""

from fastapi import APIRouter

from app.analytics_api import router as analytics_router
from app.api.v1 import health
from app.auctions import realtime as auction_realtime
from app.auctions import router as auctions_router
from app.auth import router as auth_router
from app.catalog import router as catalog_router
from app.cfai import router as cfai_router
from app.seasons import router as seasons_router
from app.simulation import router as simulation_router
from app.tournaments import router as tournaments_router
from app.users import router as users_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth_router.router)
api_router.include_router(users_router.router)
api_router.include_router(catalog_router.router)
api_router.include_router(seasons_router.router)
api_router.include_router(auctions_router.router)
api_router.include_router(cfai_router.router)
api_router.include_router(simulation_router.router)
api_router.include_router(tournaments_router.router)
api_router.include_router(analytics_router.router)
api_router.include_router(auction_realtime.ws_router)
