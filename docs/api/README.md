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

## Stage 3 Endpoints (Secure Upload & Dataset Profiling)
- `GET /api/v1/workspaces/{workspace_id}/datasets`: List workspace datasets.
- `POST /api/v1/workspaces/{workspace_id}/datasets/{dataset_id}/uploads/initiate`: Validate quota/limits and issue short-lived single-purpose upload permission.
- `PUT /api/v1/uploads/{upload_token}`: Upload raw CSV/XLSX bytes to private quarantine storage.
- `POST /api/v1/dataset-versions/{version_id}/complete`: Trigger isolated validation, SHA-256 hashing, normalization, and profiling.
- `GET /api/v1/dataset-versions/{version_id}`: Retrieve dataset version metadata and processing status.
- `GET /api/v1/dataset-versions/{version_id}/profile`: Retrieve profiling summary associated with version and `content_sha256`.

## Stage 4 Endpoints (Claim Extraction, Decomposition & Human Review)
- `POST /api/v1/investigations/{investigation_id}/reports/extract`: Extract structured, span-preserving claims and atomic sub-claims from report text.
- `GET /api/v1/investigations/{investigation_id}/claims`: List extracted and manual claims for an investigation.
- `POST /api/v1/investigations/{investigation_id}/claims`: Manually add a missing claim.
- `PATCH /api/v1/claims/{claim_id}/review`: Accept, edit, reject, or confirm ambiguity resolution for a claim.
- `GET /api/v1/investigations/{investigation_id}/claims/readiness`: Verify accepted claims exist and no unresolved ambiguity remains.

## Stage 5 Endpoints (Independent Verification Engine & Evidence Graph)
- `POST /api/v1/investigations/{investigation_id}/verify`: Execute Modules 1–7 and deterministic decision engine; persist checks, evidence graph, and decisions.
- `GET /api/v1/verification-runs/{run_id}`: Retrieve verification run status, checks, and decisions.
- `GET /api/v1/investigations/{investigation_id}/evidence-graph`: Retrieve directed claim-to-evidence graph (`nodes` and `edges`).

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
