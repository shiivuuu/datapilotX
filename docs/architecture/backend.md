# Backend Architecture, Migrations & Local Startup

## 1. Module Structure (`backend/app/`)
- `config/`: Typed settings (`pydantic-settings`) and `structlog` JSON logging with sensitive-key redaction.
- `db/`: SQLAlchemy 2.0 `Base`, mixins (`UUIDPrimaryKeyMixin`, `TimestampMixin`, `WorkspaceOwnedMixin`), session management, and 15 core models.
- `api/`: Correlation ID middleware (`X-Correlation-ID`), consistent `ErrorEnvelope` handlers, and `/api/v1` versioned routers.
- `workers/`: Celery application (`app.workers.celery_app`).
- Domain modules (`auth`, `workspaces`, `datasets`, `ingestion`, `claims`, `verification`, `evidence`, `decisions`, `reports`, `security`): Scaffolded for Stages 2–5.

## 2. Database Design & PostgreSQL RLS Plan
- **15 Core Tables**: `users`, `workspaces`, `workspace_members`, `datasets`, `dataset_versions`, `investigations`, `analysis_artifacts`, `claims`, `evidence_nodes`, `evidence_edges`, `verification_runs`, `verification_checks`, `decisions`, `audit_events`, `deletion_requests`.
- **Tenant Ownership**: Every tenant-owned table includes `workspace_id` (indexed FK to `workspaces.id`).
- **No Raw File Blobs**: `dataset_versions` and `analysis_artifacts` store `object_key` and `content_sha256` pointing to private S3-compatible storage.
- **PostgreSQL Row-Level Security (RLS) Plan**: In Stage 2/8 production PostgreSQL setup, `ENABLE ROW LEVEL SECURITY` will be applied on all `workspace_id` tables with policies checking `current_setting('app.current_workspace_id', true)::uuid = workspace_id` as defense in depth behind FastAPI object-level authorization.

## 3. Local Startup Instructions

### Option A: Docker Compose (PostgreSQL + Redis + API + Worker)
```bash
cp .env.example .env
docker compose -f infra/docker/docker-compose.yml up --build -d
docker compose -f infra/docker/docker-compose.yml exec api alembic upgrade head
```

### Option B: Local Python Virtual Environment
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

## 4. Running Tests, Linting & Type Checks
```powershell
cd backend
.\.venv\Scripts\pytest.exe
.\.venv\Scripts\ruff.exe check app tests migrations
.\.venv\Scripts\mypy.exe app
```
