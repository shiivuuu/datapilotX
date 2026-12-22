# Milestone-Based Development Plan

Each stage must pass linting, type checking, automated tests, and a security/code-quality review before proceeding to the next stage.

| Stage | Name | Key Deliverables | Exit Gate |
| :--- | :--- | :--- | :--- |
| **0** | Master Instructions & Setup | Monorepo structure, architecture docs, dependency plan, threat model baseline, milestone plan | Docs complete; workspace initialized |
| **1** | Foundation & Database | FastAPI `/api/v1`, config, logging, correlation IDs, PostgreSQL schema & migrations (15 core tables), Docker Compose, initial tests | Backend starts, migrations run, health responds, workspace-owned record test passes |
| **2** | Auth, AuthZ & Security | Argon2id auth, JWT + refresh token rotation/revocation, RBAC (`Owner`, `Admin`, `Analyst`, `Viewer`), object-level auth, rate limits, CORS/CSRF, audit logs | Auth endpoints work; cross-tenant/IDOR/replay tests pass; no secrets in logs |
| **3** | Secure Upload & Profiling | Short-lived upload URLs, quarantine storage, signature & ZIP/XML bomb checks, isolated non-root worker, CSV/XLSX profiling | Real CSV/XLSX uploaded & profiled; invalid/malformed rejected; tenant isolation verified |
| **4** | AI Claim Extraction | Span-preserving claim extraction, classification, atomic decomposition, Pydantic validation, human review & ambiguity workflow | Extraction & review tests pass (compound, ambiguous, prompt-injection cases) |
| **5** | Verification Engine | 7 verification modules (Source, Calculation, Semantic, Statistical, Provenance, Reproducibility, Evidence Graph) + 4-status Decision Engine | Unit tests pass for all modules & known incorrect analytical cases; no LLM-only approvals |
| **6** | Web Application | Complete Next.js app using Ivory & Forest design system, real backend integration, interactive evidence graph + table view, HTML/PDF/JSON exports | Full E2E browser flow (`Sign in -> upload -> profile -> extract -> review -> verify -> inspect -> export`) passes |
| **7** | Native Android App | Kotlin/Compose/MVVM app using Ivory & Forest design system, SAF upload, WorkManager tracking, Keystore token protection, debug APK | App authenticates, uploads dataset, monitors investigation, displays real results |
| **8** | Integration, Security & Release | Cross-client E2E tests, security test suite (SQLi, XSS, IDOR, ZIP bomb, prompt injection), GitHub Actions CI/CD, ops/privacy/Android release prep | Final release-readiness report with all critical security & functional gates passing |
