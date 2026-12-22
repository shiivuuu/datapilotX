# DataPilot X API Documentation (`/api/v1`)

Interactive OpenAPI documentation is served by FastAPI at `/docs` and `/redoc` (schema at `/openapi.json`).

## Stage 1 Endpoints
- `GET /api/v1/health` (and `GET /health`): Liveness check returning service name, environment, and UTC timestamp.
- `GET /api/v1/ready` (and `GET /ready`): Readiness check verifying database connectivity (`503` if unavailable).

## Cross-Cutting HTTP Conventions
- **Correlation IDs**: Every request accepts `X-Correlation-ID` (or generates a UUIDv4) and returns `X-Correlation-ID` in the response headers.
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
