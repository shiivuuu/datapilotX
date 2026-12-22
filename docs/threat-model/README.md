# DataPilot X — Threat Model & Security Baseline

## 1. Trust Boundaries
- **Untrusted Inputs**: All user inputs, API payloads, uploaded CSV/XLSX files, AI-generated reports, spreadsheet cell contents, and trace artifacts.
- **Tenant Boundary**: Strict isolation by `workspace_id`. No client-supplied workspace ID or role is ever trusted without server-side verification against `workspace_members`.
- **Execution Boundary**: The FastAPI API process must never parse untrusted spreadsheets directly or execute user-uploaded Python notebooks, spreadsheet macros, or arbitrary SQL.

## 2. Core Security Controls (Planned Across Stages)
- **Authentication & Sessions (Stage 2)**: Argon2id password hashing, short-lived access tokens, rotating & revocable refresh tokens, MFA/passkey-ready design.
- **Authorization (Stage 2)**: Server-side RBAC (`Owner`, `Admin`, `Analyst`, `Viewer`) + object-level authorization + PostgreSQL RLS defense-in-depth.
- **File Ingestion (Stage 3)**: Short-lived upload permissions, quarantine bucket, magic-byte/signature verification, ZIP/XML bomb limits, non-root network-restricted parser workers, formula-injection neutralization on exports.
- **AI/LLM Safety (Stage 4 & 5)**: Prompt-injection resilience in report text, strict Pydantic output schemas, deterministic verification modules required for every decision.
- **Client Security (Stage 6 & 7)**: No privileged secrets in browser bundles or APKs; standard TLS validation; Android Keystore for token protection; CSRF protection where cookies are used; secure headers & CORS.
- **Observability & Compliance (Stage 1, 2, 8)**: Audit logging, sensitive-data scrubbing in logs/Sentry, account and data deletion workflows, dependency and secret scanning in CI.

> **Note**: Security controls are implemented incrementally and verified at each stage gate. No claim of "unhackable" security is made.
