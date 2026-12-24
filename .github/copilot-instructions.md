# Copilot Instructions For This Repository

## Agent skills

### Issue tracker

Track issues and specs in GitHub Issues. Follow [docs/agents/issue-tracker.md](../docs/agents/issue-tracker.md) before creating, updating, delivering, or closing issues.

### Triage labels

Map triage roles to repository labels via [docs/agents/triage-labels.md](../docs/agents/triage-labels.md).

### Domain docs

Use the root glossary and ADR workflow in [docs/agents/domain.md](../docs/agents/domain.md) and [GLOSSARY.md](../GLOSSARY.md).

## Read First

- [README.md](../README.md) — production, preview, and local run modes; quick start and hosted rollout prerequisites.
- [docs/architecture.md](../docs/architecture.md) — composition root, blueprints, static assets, persistence adapters, and core services; read before structural changes or adding modules.
- [docs/development.md](../docs/development.md) — local setup, cloud-like testing, and the full verification matrix; read before running targeted suites, PostgreSQL tests, live-server auth smoke, or Neon checks.
- [docs/authentication.md](../docs/authentication.md) — Clerk modes, Neon `app_users` roles, and origin rules; read before auth or role changes.
- [docs/data-safety.md](../docs/data-safety.md) — shelve backups, ordered SQL migrations, integrity checks, encrypted exports, and isolated restores; read before persistence, migration, or recovery changes.
- [docs/phone-api.md](../docs/phone-api.md) and [docs/phone-write-policy.md](../docs/phone-write-policy.md) — HTTP contracts, browser snapshots, write locking, idempotency, and admin corrections; read before request, UI state, or write-flow changes.

## Verification

- Canonical local Python check (smoke, discovered top-level `unittest` suites, Ruff, Black, and `mypy` over `app/services` and `app/blueprints`): `python scripts/check.py` (supports `regression` and `lint` modes).
- In Windows git worktrees (or unactivated shells), run Python commands through `.\scripts\py.ps1` (for example `.\scripts\py.ps1 scripts/check.py`); see [docs/development.md](../docs/development.md#windows-git-worktrees).
- JavaScript static check (`app/static/js/*.js` and `tests/*.js` via `eslint.config.mjs`): `npm run lint:js` (after `npm ci`).
- For targeted test commands, PostgreSQL integration (`test_neon_store.py`), live-server auth smoke, and Neon migration/integrity checks, see [docs/development.md](../docs/development.md).

## Hard Invariants

- **Production Neon isolation:** Use local shelve or an isolated preview/test Neon database for local development, Vercel Preview, migration tests, and restore drills; never connect them to production Neon.
- **Offense-first internal ordering:** Preserve `[offense, defense]` ordering in internal doubles, history, replay, and rating structures even though UI views display doubles as Defense + Offense.
- **Issue delivery gate:** Satisfy acceptance criteria, required verification, and actual merge to the target branch per [docs/agents/issue-tracker.md](../docs/agents/issue-tracker.md#implementation-and-spec-issue-delivery) before reporting work delivered or closing an implementation or spec issue.
