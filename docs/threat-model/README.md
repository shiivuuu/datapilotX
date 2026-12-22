# DataPilot X — Threat Model & Security Baseline

## 1. Trust Boundaries
- **Untrusted Inputs**: All user inputs, API payloads, uploaded CSV/XLSX files, AI-generated reports, spreadsheet cell contents, and trace artifacts.
- **Tenant Boundary**: Strict isolation by `workspace_id`. No client-supplied workspace ID or role is ever trusted without server-side verification against `workspace_members`.
- **Execution Boundary**: The FastAPI API process must never parse untrusted spreadsheets directly or execute user-uploaded Python notebooks, spreadsheet macros, or arbitrary SQL.

## 2. Implemented Controls (Stage 2)
- **Authentication**: Argon2id password hashing (`argon2-cffi`), short-lived JWT access tokens (`15m`), opaque SHA-256 hashed refresh tokens with family-based rotation and replay detection/revocation, single-use hashed password-reset and email-verification tokens, MFA/passkey schema (`mfa_credentials`).
- **Authorization**: Server-side RBAC (`Owner`, `Admin`, `Analyst`, `Viewer`) in `workspaces/policies.py` and object-level `authorize_resource` checks deriving `workspace_id` from stored DB rows; privilege escalation blocked on member assignment.
- **HTTP & Session Controls**: Security headers middleware, double-submit CSRF validation for cookie auth, strict Pydantic `extra="forbid"` request schemas, sliding-window rate limiting on auth endpoints, structured audit logging (`audit_events`) with log secret scrubbing.

## 3. Honest Remaining Security Risks (To Be Addressed in Stages 3–8)
- **In-memory rate limiter**: Currently single-node in-memory (`InMemoryRateLimiter`); multi-replica deployments require Redis-backed distributed rate limiting (Stage 8).
- **Email delivery**: Password reset and email verification tokens are generated and stored hashed, but SMTP/transactional email delivery is not yet wired (no token is leaked in API responses).
- **PostgreSQL RLS**: Row-level security policies are planned for PostgreSQL deployment; local tests currently run against SQLite.
- **File ingestion & AI/LLM safety**: Quarantine storage, ZIP/XML bomb limits, isolated workers, and prompt-injection defenses are scheduled for Stages 3–5.

> **Note**: No claim of "unhackable" security is made.
