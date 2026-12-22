from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import register_exception_handlers
from app.api.middleware import CorrelationIdMiddleware
from app.api.v1.health import router as health_router
from app.api.v1.router import api_v1_router
from app.config.logging import configure_logging
from app.config.settings import get_settings
from app.security.middleware import CSRFMiddleware, SecurityHeadersMiddleware


def create_app() -> FastAPI:
    """Create and configure the DataPilot X FastAPI application."""
    settings = get_settings()
    configure_logging(log_level=settings.log_level, log_format=settings.log_format)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    app.add_middleware(CSRFMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID", "X-CSRF-Token"],
    )

    register_exception_handlers(app)

    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    app.include_router(health_router)

    return app


app = create_app()
