from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.schemas import HealthResponse, ReadinessResponse
from app.config.logging import get_logger
from app.config.settings import Settings, get_settings
from app.db.session import check_db_connection, get_db

router = APIRouter(tags=["health"])
logger = get_logger(__name__)


@router.get("/health", response_model=HealthResponse, summary="Liveness check")
def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        environment=settings.app_env,
        timestamp=datetime.now(UTC),
    )


@router.get("/ready", response_model=ReadinessResponse, summary="Readiness check")
def readiness_check(
    response: Response,
    db: Session = Depends(get_db),
) -> ReadinessResponse:
    try:
        check_db_connection(db)
        return ReadinessResponse(
            status="ready",
            database="ok",
            timestamp=datetime.now(UTC),
        )
    except SQLAlchemyError as exc:
        logger.error("readiness_db_check_failed", error=str(exc))
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return ReadinessResponse(
            status="not_ready",
            database="unavailable",
            timestamp=datetime.now(UTC),
        )
