# DataPilot X — System Architecture

## 1. Architectural Overview

DataPilot X is built as a multi-surface platform sharing a single authoritative FastAPI backend and asynchronous verification worker tier. Both the Next.js web application and the native Android application consume the same `/api/v1` REST contracts and stored verification decisions.

```mermaid
flowchart LR
    Web["Web App (Next.js / TS)"] -->|HTTPS /api/v1| API["FastAPI Backend"]
    Android["Android App (Kotlin / Compose)"] -->|HTTPS /api/v1| API
    API --> Auth["Auth & RBAC Policy Layer"]
    API --> PG["PostgreSQL (Metadata, Claims, Evidence Graph, Decisions)"]
    API --> S3["Private S3-Compatible Object Storage (Quarantine & Normalized Artifacts)"]
    API --> Redis["Redis Broker / Rate Limits"]
    Redis --> Worker["Isolated Celery Parser & Verification Workers (Non-root)"]
    Worker --> S3
    Worker --> PG
```

## 2. Core Principles & Non-Negotiable Boundaries

1. **No LLM-Only Verification**: LLMs may assist with language interpretation during claim extraction (Stage 4), but never act as the sole verification judge. Every verification decision must reference stored checks and evidence.
2. **Safe Abstention**: The decision engine has four mandatory statuses:
   - `Supported`: Mandatory evidence is present and applicable checks pass.
   - `Contradicted`: A reproducible independent check conflicts with the claim.
   - `Review required`: Definitions, units, assumptions, or provenance require human clarification.
   - `Unverifiable`: Required evidence is unavailable or cannot be reproduced.
   Missing evidence must **never** become `Supported`.
3. **Strict Tenant Isolation**: All tenant-owned records carry `workspace_id`. Object-level authorization is enforced server-side on every request, backed by PostgreSQL row-level security (RLS) as defense in depth.
4. **Untrusted Input & Worker Isolation**: All uploaded CSV/XLSX files, reports, spreadsheet cells, and trace content are treated as untrusted. File parsing and verification execute in isolated non-root workers with strict byte/row/column/worksheet/time limits and no unrestricted network access. Uploaded Python notebooks, spreadsheet macros, or arbitrary SQL are never executed in the API process.
5. **No Raw File Blobs in Database Rows**: Raw uploaded files and normalized dataset artifacts reside in private S3-compatible object storage accessed via short-lived, single-purpose permissions.

## 3. Target Module Boundaries (Backend)

Under `backend/app/`:
- `config/`: Central typed configuration management and environment validation.
- `security/`: Password hashing (Argon2id), JWT/session lifecycle, CSRF/CORS, rate limiting, security headers, secret scrubbing.
- `auth/`: Registration, login, logout, refresh token rotation/revocation, account recovery, MFA/passkey-ready hooks.
- `workspaces/`: Workspace creation, membership, RBAC (`Owner`, `Admin`, `Analyst`, `Viewer`), reusable authorization policies.
- `datasets/`: Dataset & dataset version metadata, profiling results, content hashes.
- `ingestion/`: Short-lived upload initiation, quarantine storage, signature/ZIP/XML validation, isolated parsing, formula-injection neutralization.
- `claims/`: Report ingestion, span-preserving claim extraction, atomic decomposition, human review & ambiguity workflow.
- `verification/`: Independent verification modules (Source, Calculation, Semantic, Statistical, Provenance, Reproducibility).
- `evidence/`: Directed evidence graph (`evidence_nodes`, `evidence_edges`) persisted in PostgreSQL.
- `decisions/`: Deterministic decision engine combining checks and evidence into auditable decisions with reason codes and limitations.
- `reports/`: Report generation and export (HTML, PDF, JSON) from stored verification results.
- `workers/`: Celery task definitions and isolated execution entrypoints.
- `api/v1/`: Versioned FastAPI routers, request/response schemas, correlation IDs, consistent error envelopes.

## 4. Design System (Web & Android)

Both UI surfaces (Stages 6 and 7) adhere to the **Ivory & Forest** design system:
- **Canvas**: Warm Ivory (`#F5F3EC`), Cards: Pure White (`#FFFFFF`), Borders: Border Grey (`#E3E5DD`)
- **Primary Brand**: Deep Forest (`#183C32`), Secondary Accent: Muted Sage (`#789181`), Highlight: Soft Sage (`#D9E2D8`)
- **Typography**: Charcoal (`#252D29`), Muted Text (`#727A73`), Inter typeface
- **Semantic Status**: Success (`#287A50`), Warning (`#B77928`), Danger (`#B94A48`), Information (`#527B9B`)
