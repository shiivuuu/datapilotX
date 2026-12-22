# Dependencies & Version Decisions

All dependencies will be pinned in lock files (`requirements.lock` / `poetry.lock` or `uv.lock` for Python, `package-lock.json` for Web, `gradle/libs.versions.toml` for Android) as each stage is implemented.

## 1. Backend & Verification Engine (`backend/`)
- **Runtime**: Python 3.11+ (verified local: `Python 3.11.9`)
- **Web Framework**: `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`
- **Database & Migrations**: `sqlalchemy` (2.x async/sync), `alembic`, `psycopg[binary]` / `asyncpg`
- **Auth & Security**: `argon2-cffi` (Argon2id), `pyjwt` / `python-jose` (with `cryptography`), `python-multipart`
- **Async Workers & Cache**: `celery`, `redis`
- **Object Storage**: `boto3` (private S3-compatible storage)
- **Data & Verification**: `polars`, `pandas`, `numpy`, `scipy`, `statsmodels`, `scikit-learn`, `sqlglot`, `openpyxl` (read-only/safe mode), `defusedxml` (XML bomb protection)
- **Observability**: `structlog`, `opentelemetry-api`, `opentelemetry-sdk`, `prometheus-client`, `sentry-sdk`
- **Testing & Quality**: `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy`

## 2. Web Application (`apps/web/`)
- **Runtime**: Node.js 24.x (`v24.19.0`), npm 11.x (`11.17.0`)
- **Framework**: Next.js (App Router), React, TypeScript (strict mode)
- **Styling**: Tailwind CSS (configured with Ivory & Forest design tokens)
- **Data & Visualization**: Accessible charting/graph libraries (e.g., Recharts or custom SVG/Canvas with accessible table/list fallback)
- **Testing & Quality**: ESLint, TypeScript (`tsc --noEmit`), Playwright / Vitest

## 3. Native Android Application (`apps/android/`)
- **Language & UI**: Kotlin, Jetpack Compose (Material 3 customized with Ivory & Forest tokens)
- **Architecture**: MVVM + Clean Architecture layers
- **DI & Networking**: Hilt, Retrofit, OkHttp (standard TLS certificate validation), Kotlinx Serialization
- **Local Storage & Background**: Room, WorkManager, Android Keystore (`EncryptedSharedPreferences` / Keystore-backed keys)
- **Testing**: JUnit, MockK / Turbine, Compose UI tests

## 4. Infrastructure & CI/CD (`infra/`)
- **Containers**: Docker & Docker Compose (PostgreSQL 16, Redis 7, MinIO/S3-compatible local storage, FastAPI API, Celery Worker)
- **CI/CD**: GitHub Actions (linting, type checks, unit/integration tests, secret scanning, dependency scanning, SAST, container scanning, SBOM generation)
- **Monitoring**: OpenTelemetry, Prometheus, Grafana, Sentry (with PII/secret scrubbing)
