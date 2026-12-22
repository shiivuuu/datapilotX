from celery import Celery

from app.config.settings import get_settings

settings = get_settings()

celery_app = Celery(
    "datapilotx",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    worker_hijack_root_logger=False,
)


@celery_app.task(name="datapilotx.ping")  # type: ignore[misc]
def ping() -> str:
    """Simple worker liveness task."""
    return "pong"
