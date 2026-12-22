# DataPilot X API Documentation (`/api/v1`)

Interactive OpenAPI documentation is served by FastAPI at `/docs` and `/redoc` (schema at `/openapi.json`).

## Stage 1 Endpoints
- `GET /api/v1/health` (and `GET /health`): Liveness check returning service name, environment, and UTC timestamp.
- `GET /api/v1/ready` (and `GET /ready`): Readiness check verifying database connectivity (`503` if unavailable).

## Stage 2 Endpoints (Auth, Workspaces & Object-Level AuthZ)
- `POST /api/v1/auth/register`: Register user (Argon2id), create default workspace (`Owner`), return token pair.
- `POST /api/v1/auth/login`: Authenticate user; supports Bearer tokens and optional HttpOnly cookie mode (`use_cookies: true`).
- `POST /api/v1/auth/refresh`: Rotate refresh token; detects replay and revokes entire token family.
- `POST /api/v1/auth/logout`: Revoke refresh token and clear auth cookies.
- `GET /api/v1/auth/me`: Return authenticated user profile.
- `POST /api/v1/auth/password-reset/request` & `/confirm`: Single-use hashed reset token flow.
- `POST /api/v1/auth/verify-email/request` & `/confirm`: Single-use hashed email verification flow.
- `GET /api/v1/auth/mfa/methods`: List enrolled MFA/passkey credentials.
- `GET /api/v1/workspaces`, `POST /api/v1/workspaces`, `DELETE /api/v1/workspaces/{workspace_id}`
- `POST /api/v1/workspaces/{workspace_id}/members`
- `POST /api/v1/workspaces/{workspace_id}/datasets`, `GET /api/v1/datasets/{dataset_id}`
- `POST /api/v1/workspaces/{workspace_id}/investigations`, `GET /api/v1/investigations/{investigation_id}`, `GET /api/v1/investigations/{investigation_id}/report`
- `GET /api/v1/claims/{claim_id}`

## Cross-Cutting HTTP Conventions
- **Correlation IDs**: Every request accepts `X-Correlation-ID` (or generates a UUIDv4) and returns `X-Correlation-ID` in the response headers.
- **Security Headers**: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` on `/auth/*`.
- **CSRF**: Double-submit `X-CSRF-Token` header required on state-changing cookie-authenticated requests.
- **Consistent Error Envelope**:
  ```json
  {
    "error": {
      "code": "HTTP_404",
      "message": "Not Found",
      "correlation_id": "...",
      "details": null
    }
  }
  ```
