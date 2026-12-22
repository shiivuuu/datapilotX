import secrets

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config.settings import Settings

CSRF_COOKIE_NAME = "dp_csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
ACCESS_COOKIE_NAME = "dp_access_token"
REFRESH_COOKIE_NAME = "dp_refresh_token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline HTTP security headers to every response."""

    def __init__(self, app: object, settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        if request.url.path.startswith(f"{self._settings.api_v1_prefix}/auth"):
            response.headers["Cache-Control"] = "no-store"
        if self._settings.app_env in ("staging", "production"):
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains; preload"
            )
        return response


class CSRFMiddleware(BaseHTTPMiddleware):
    """Enforce double-submit CSRF validation when cookie auth is used."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in SAFE_METHODS:
            return await call_next(request)

        has_bearer = request.headers.get("Authorization", "").lower().startswith("bearer ")
        uses_auth_cookie = (
            ACCESS_COOKIE_NAME in request.cookies or REFRESH_COOKIE_NAME in request.cookies
        )

        if uses_auth_cookie and not has_bearer:
            cookie_token = request.cookies.get(CSRF_COOKIE_NAME, "")
            header_token = request.headers.get(CSRF_HEADER_NAME, "")
            if (
                not cookie_token
                or not header_token
                or not secrets.compare_digest(cookie_token, header_token)
            ):
                correlation_id = getattr(request.state, "correlation_id", None)
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "CSRF_VALIDATION_FAILED",
                            "message": "CSRF token missing or invalid.",
                            "correlation_id": correlation_id,
                            "details": None,
                        }
                    },
                )
        return await call_next(request)
