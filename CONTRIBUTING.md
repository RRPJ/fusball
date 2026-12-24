# Contributing

## Development Flow

1. Create a branch and follow [docs/development.md](docs/development.md).
2. Choose the correct mode: local shelve, explicitly configured cloud-like Neon/Clerk, or isolated Vercel Preview.
3. Keep changes small and behavior-preserving unless gameplay or an API contract is intentionally changing.
4. Run the smallest relevant checks, then the CI-equivalent matrix before opening a high-risk PR.

## Communication Expectation

- Explain what changed, why, validation performed, and known trade-offs.
- For issue work, report the branch, target merge status, and outstanding verification or rollout. Follow the [issue delivery and closure gate](docs/agents/issue-tracker.md#implementation-and-spec-issue-delivery) for PR and non-PR workflows.
- Describe production behavior as Vercel + Neon + strict Clerk; label shelve and legacy PIN/token paths as local or rollback compatibility.
- Update maintainers' documentation when configuration, auth, write, migration, deployment, or recovery behavior changes.

## Coding Standards

- Follow [CODING_STANDARDS.md](CODING_STANDARDS.md) for review-stage judgement calls (async UI state coherence, browser JS helper boundaries, shared replay/**Rating system** helpers, doc-sync triggers, domain vocabulary, and comment restraint).
- Use [docs/development.md](docs/development.md) as the single source of truth for setup, lint, format, and pre-commit commands.

## Data Safety Requirements

Never point local experiments, Vercel Preview, migration tests, or restore drills at production Neon.

Follow [docs/data-safety.md](docs/data-safety.md) as the single source of truth for local shelve backups, ordered Neon SQL migrations, integrity checks, encrypted exports, isolated restore drills, and rollout gates.

## Automated Checks

Run `python scripts/check.py` locally to execute the full smoke, discovered
regression, Ruff, Black, and `mypy` checks, and `npm run lint:js` (after
`npm ci`) to lint standalone browser and browser-test JavaScript files; see
[docs/development.md](docs/development.md) for targeted checks and operational
verification.

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs:

- `python scripts/check.py lint` (Ruff, Black, and `mypy`) on Python 3.11 and `npm run lint:js` (ESLint) on Node 22 LTS under the `lint` job.
- `python scripts/check.py regression` (smoke check and all discovered top-level `test_*.py` suites) on Python 3.11 and 3.14.
- `test_neon_store.py` against PostgreSQL 17 on Python 3.11 to verify transaction rollback behavior.

## Pull Request Checklist

- [ ] Relevant targeted tests pass.
- [ ] Full smoke/regression matrix passes for cross-cutting changes.
- [ ] Ruff, Black, `mypy`, and `npm run lint:js` checks pass.
- [ ] Auth, role, locking, idempotency, replay, presence, and readiness behavior remain correct where affected.
- [ ] Local shelve changes have a backup and compatibility/rollback notes.
- [ ] Neon changes use ordered migrations and include integrity plus isolated restore-readiness evidence.
- [ ] README/docs reflect behavior, configuration, deployment, or recovery changes.
