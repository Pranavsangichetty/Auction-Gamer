"""FastAPI application factory and ASGI entry point."""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1.router import api_router
from app.auctions.realtime import EventListener, clock_loop, hub
from app.auth.dependencies import CSRF_HEADER
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware, SecurityHeadersMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    is_prod = settings.environment == "production"

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        hub.bind(asyncio.get_running_loop())
        listener = EventListener() if settings.auction_realtime_listen else None
        if listener is not None:
            listener.start()
        stop = asyncio.Event()
        clock = (
            asyncio.create_task(clock_loop(stop, settings.auction_clock_interval_seconds))
            if settings.auction_clock_enabled
            else None
        )
        try:
            yield
        finally:
            stop.set()
            if clock is not None:
                await clock
            if listener is not None:
                await asyncio.to_thread(listener.stop)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url=None if is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/openapi.json",
        lifespan=lifespan,
    )
    register_error_handlers(app)

    # Starlette applies middleware in reverse order of registration: the last added runs first.
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", CSRF_HEADER, "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(RequestContextMiddleware)

    app.include_router(api_router)
    return app


app = create_app()
