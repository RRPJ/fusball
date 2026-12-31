# Development Setup

Production is the Vercel-hosted Flask app with Neon-authoritative persistence
and strict Clerk authentication. This guide also keeps the shelve and shared
credential paths available for local development and rollback compatibility.
For production-like development and manual testing, use Vercel Preview with
isolated Neon and Clerk configurations. The future of shelve compatibility is
discussed in `architecture.md`; it remains supported until explicitly retired.

## Supported Baseline

- Python 3.11 and 3.14 are exercised by CI.
- Node 22 LTS (22.18+) is exercised by CI for JavaScript linting (`npm run lint:js`);
  it is optional for Python-only local checks (`python scripts/check.py`).
- Windows 11 and Ubuntu 22.04+ are supported development environments.
- `api/index.py` is the Vercel entrypoint; `app/phone_api.py` is the direct
  local entrypoint.

## Install

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

In linked Windows git worktrees without a local `.venv`, use `.\scripts\py.ps1`
to reuse the primary checkout's `.venv` automatically (or create a worktree-local
`.venv` to override it); see [Windows Git Worktrees](#windows-git-worktrees).

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

For JavaScript linting (`npm run lint:js`) and the local `eslint` pre-commit
hook, install the dev-only Node packages with Node 22 LTS:

```powershell
npm ci
```

`package.json` is `"private": true` with `devDependencies` only and no `build`
script, so Python-only Vercel deployments remain unaffected.

## Local Shelve Workflow

The smallest local workflow uses shelve state and `legacy` auth:

```powershell
$env:FUSBALL_AUTH_MODE = "legacy"
python scripts\smoke_check.py
python app\phone_api.py
```

With no `WRITE_PIN_HASH` or `FUSBALL_PHONE_API_TOKEN`, this direct launch
allows open legacy reads but returns `503` for writes.

By default, direct local execution reads `app/playerdb*`,
`app/recentplayers*`, and `app/match_history*`. Set
`FUSBALL_PHONE_API_DB_DIR` to use another directory.

For an isolated sandbox and prompted credentials:

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\run_phone_api_dev.ps1 -PromptPins
```

Explicit local PINs:

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\run_phone_api_dev.ps1 `
  -ReadPin "read1234" -WritePin "write5678"
```

`run_phone_api_dev.bat` calls the same PowerShell script and writes to
`sandbox/dev-data`. If no split PIN hashes are present, the launcher can fall
back to `FUSBALL_PHONE_API_TOKEN`.

Use a fresh sandbox when replacing a snapshot that contains tournaments.
Tournament definitions, match history, and lifecycle shelves must come from
the same snapshot.

## Cloud-Like Local Workflow

Use a disposable Neon database and a Clerk test/development instance. Never
point local cloud-like testing at production Neon.

```powershell
$env:DATABASE_URL = "<isolated-neon-url>"
$env:FUSBALL_AUTH_MODE = "clerk"
$env:CLERK_SECRET_KEY = "<clerk-secret>"
$env:CLERK_PUBLISHABLE_KEY = "<clerk-publishable-key>"
$env:CLERK_AUTHORIZED_PARTIES = "http://127.0.0.1:8080"
# Optional only when origin derivation from the publishable key is unsuitable:
$env:CLERK_FRONTEND_API_URL = "https://<clerk-frontend-origin>"

python scripts\migrate_neon_schema.py --apply
python scripts\check_neon_integrity.py
python app\phone_api.py
```

Open `http://127.0.0.1:8080/phone`. Provision the Clerk subject in that
database's `app_users` table as described in `authentication.md`.

`DATABASE_URL` selects the Neon adapter. Without it, the runtime selects
shelve. Strict Clerk also requires a valid publishable key, secret key,
authorized party, and Neon database.

## Vercel Preview And Production

`vercel.json` sends all routes to `api/index.py`. Configure variables in the
matching Vercel environment rather than committing an env file.

| Variable | Preview | Production |
| --- | --- | --- |
| `DATABASE_URL` | Isolated Neon preview branch/project | Dedicated Neon production database |
| `FUSBALL_AUTH_MODE` | `clerk` (matches Production `/login` flow) | `clerk` |
| `CLERK_SECRET_KEY` | Preview/test Clerk key | Production Clerk key |
| `CLERK_PUBLISHABLE_KEY` | Matching preview/test key | Matching production key |
| `CLERK_AUTHORIZED_PARTIES` | Optional for stable preview origin(s); `VERCEL_URL` / `VERCEL_BRANCH_URL` auto-resolve when `VERCEL_ENV=preview` | Required explicit stable production origin(s); `VERCEL_URL` / `VERCEL_BRANCH_URL` are ignored |
| `CLERK_FRONTEND_API_URL` | Optional derivation fallback | Optional derivation fallback |

Operational-only secrets:

- `FUSBALL_BACKUP_KEY`: encryption key for hosted exports/restores
- `RESTORE_DATABASE_URL`: empty isolated restore target

These belong in the approved environment used to run recovery commands; they
do not need to be exposed to the Vercel application runtime.

Local/rollback compatibility variables:

- `FUSBALL_PHONE_API_DB_DIR`
- `READ_PIN_HASH`
- `WRITE_PIN_HASH`
- `FUSBALL_PHONE_API_TOKEN`

Do not use local shelve as a hosted failover store. Do not give Preview the
Production `DATABASE_URL`, Clerk secret, or backup target.

## Database Setup And Verification

List migrations without applying them:

```powershell
python scripts\migrate_neon_schema.py
```

Apply ordered migrations:

```powershell
python scripts\migrate_neon_schema.py --database-url "<database-url>" --apply
```

Applied versions and checksums are recorded in `schema_migrations`. Never edit
an applied migration; add the next numbered file under
`scripts/sql/migrations/`.

Dry-run a shelve import, then apply only to the intended empty or controlled
target:

```powershell
python scripts\migrate_shelve_to_neon.py --db-dir app
python scripts\migrate_shelve_to_neon.py --db-dir app `
  --database-url "<database-url>" --apply
```

The current importer reads `playerdb*`, `recentplayers*`, and
`match_history*`. It derives baselines and synthetic submit events, but it
does not import local `match_events*` or `rating_baselines*`, and imported
lifecycle columns are reset to active version 1. Do not use it to cut over a
local history containing void/restore state or lifecycle/idempotency
provenance that must be preserved; see `data-safety.md`.

Run exact parity when migrating known shelve state:

```powershell
python scripts\smoke_neon_parity.py --db-dir app `
  --database-url "<database-url>" --mode strict
```

`--mode counts` is a faster diagnostic, not a cutover substitute. Strict mode
compares exact ratings, recent ordering, match payloads, lifecycle state, and
replay/audit integrity.

Run hosted integrity independently:

```powershell
python scripts\check_neon_integrity.py --database-url "<database-url>"
```

`GET /api/health` is a readiness check. Neon mode returns `503` if the
connection or exact ordered schema is unavailable/incompatible.

## Authentication Verification

The compatibility smoke script exercises PIN/token behavior; it does not
obtain a Clerk browser session:

```powershell
python scripts\smoke_phone_api_auth.py `
  --base-url http://127.0.0.1:8080 `
  --expect-auth --read-pin "<read-pin>" --write-pin "<write-pin>"
```

For strict Clerk, validate through `/login` and `/phone`, then use
`GET /api/auth/me` to confirm the active subject and role. Verify:

- anonymous public leaderboard, stats, and profiles work; other strict-mode
  reads and writes are rejected;
- `reader` cannot write;
- `operator` can perform normal writes but not admin corrections;
- `admin` can list and correct matches;
- disabled or unprovisioned Clerk subjects are rejected;
- PIN/token headers do not bypass strict mode.

Perform mutating checks only against isolated preview/test data.

On an isolated dev or preview deployment, check `/` anonymously and while
signed in; exercise every metric and period, including bounded-only Improved,
and verify profiles, lineups, scores, rating changes, and no H2H action. Check
that the phone link signs in to `/phone`. In browser developer tools simulate
offline and service failures with and without a saved selection: verify the
stale metric/period, disabled alternatives, unavailable profiles, error message,
and unavailable state without a snapshot. Inspect public JSON for absence of
rating means and uncertainties, and verify protected reads and writes retain
their policies. Check legacy and hybrid with read PINs where available.
Preview observations are not evidence of production deployment.

## Backup And Restore Drill

Set `FUSBALL_BACKUP_KEY` in an approved administrative environment:

```powershell
python scripts\export_neon_backup.py `
  --database-url "<source-url>" `
  --output "C:\secure-backups\fusball-<timestamp>.fusball-backup"

$env:RESTORE_DATABASE_URL = "<empty-isolated-url>"
python scripts\restore_neon_backup.py `
  "C:\secure-backups\fusball-<timestamp>.fusball-backup" `
  --target-environment restore-drill --confirm-isolated-target
```

The restore command defaults to `RESTORE_DATABASE_URL` and refuses a
production target label. Follow it with the integrity check and an app read
against the restored database. Store the encrypted artifact outside the
repository.

## Regression And Style Checks

Run the smallest relevant checks for the change, escalating to the full
verification runner for cross-cutting changes:

| Change | Minimum useful verification |
| --- | --- |
| Phone routes, templates, or static assets | `python -m unittest test_public_leaderboard.py test_stats.py test_phone_browser.py test_phone_api.py test_auth.py` and `npm run lint:js` |
| **Stats** (`/stats`) routes, metrics, or charts | `python -m unittest test_stats.py` and `npm run lint:js` |
| Match/ranking behavior | `python -m unittest test_match_flow.py` |
| Shared persistence/services | `python scripts/smoke_check.py` and `python -m unittest test_integration.py` |
| Neon store or transactions | `python -m unittest test_neon_store.py` with PostgreSQL integration when applicable |
| Neon migrations/data safety | `python -m unittest test_neon_migrations.py test_neon_data_safety.py` plus migration discovery and integrity checks against an explicitly selected non-production database |
| Full local Python verification (smoke, regression, Ruff, Black, mypy) | `python scripts/check.py` |
| JavaScript static lint (browser & browser-test scripts) | `npm run lint:js` |

Use the cross-platform Python verification runner from any working directory on
Windows PowerShell or Linux/macOS:

```powershell
python scripts/check.py             # smoke, discovered unittest suite, ruff, black --check, and mypy
python scripts/check.py regression  # smoke and discovered unittest suite (requires only requirements.txt)
python scripts/check.py lint        # ruff, black --check (app, api, top-level test_*.py, tests, scripts), and mypy (app/services, app/blueprints)
```

`scripts/check.py` uses the active Python interpreter (`sys.executable`),
anchors discovery to the repository root, automatically picks up top-level
`test_*.py` modules (failing if zero tests are discovered), runs all selected
steps before printing a pass/fail summary, and exits non-zero if any step
fails or if `ruff`, `black`, or `mypy` is missing in `lint` or default mode.
It remains Python-only and does not require Node locally. In linked Windows git
worktrees or unactivated PowerShell shells, run `scripts/check.py` and targeted
commands via `.\scripts\py.ps1`; see [Windows Git Worktrees](#windows-git-worktrees).

`mypy` is configured under `[tool.mypy]` in `pyproject.toml` (targeting Python
3.11 with `mypy_path = "app"`, `explicit_package_bases = true`,
`check_untyped_defs = true`, `warn_unused_ignores = true`,
`warn_redundant_casts = true`, and per-module overrides for untyped third-party
libraries such as `trueskill.*`) and initially checks `app/services` and
`app/blueprints`. To expand `mypy` coverage to additional packages or modules
later:

1. Run `python -m mypy <target>` locally and resolve any reported type errors.
2. Add `<target>` to `MYPY_TARGETS` in `scripts/check.py` (updating
   `test_check.py`) and to the local `mypy` hook `entry`/`files` pattern in
   `.pre-commit-config.yaml`.
3. Verify with `python scripts/check.py lint`.

Run JavaScript static checking against all standalone browser scripts
(`app/static/js/*.js`) and JavaScript browser-test scripts (`tests/*.js`):

```powershell
npm ci             # once per checkout or after package-lock.json changes
npm run lint:js    # ESLint flat config (eslint.config.mjs): syntax, no-undef, no-unused-vars, etc.
```

`eslint.config.mjs` enforces `@eslint/js` recommended correctness rules in
classic script mode (`sourceType: "script"`) with standard browser globals and
no formatting/stylistic rules. External globals (`Clerk`, `LOGIN_NEXT`,
`AUTH_MODE`) are scoped strictly to the page scripts that receive them
(`login.js` and `phone.js`), and `_`-prefixed parameters and catch bindings are
allowed.

The public **Leaderboard**, **Stats**, and phone browser regression suites share
`tests/browser_helper.py` and support Google Chrome, Chromium, and Microsoft
Edge (preferring Google Chrome or Chromium over Microsoft Edge when both are
available). Local runs skip browser tests if no supported browser is installed.
In CI (`CI` truthy) or when `FUSBALL_REQUIRE_BROWSER=1` is set, browser tests
are mandatory and fail explicitly if no supported browser is found. Set
`FUSBALL_BROWSER_BIN` to an explicit executable path to override auto-discovery;
an invalid or non-executable `FUSBALL_BROWSER_BIN` always fails explicitly
regardless of `CI`. The GitHub Actions `regression (3.11)` and
`regression (3.14)` jobs verify or install Chrome/Chromium, log the resolved
binary and version, and run with `FUSBALL_REQUIRE_BROWSER=1`. The phone browser
suite runs against an isolated local store and also simulates failed and
conflicting submissions without changing the production API.

The PostgreSQL transaction tests (`python -m unittest test_neon_store.py`)
require `TEST_DATABASE_URL`; without it, their database-backed cases are
skipped.

`master` is protected by a GitHub Ruleset requiring pull requests, up-to-date
branches before merging, and all four GitHub Actions checks from
`.github/workflows/ci.yml`: `lint` (which runs `python scripts/check.py lint`
and `npm run lint:js`), `regression (3.11)`, `regression (3.14)`, and
`postgres-integration`. The ruleset requires `0` human approvals, blocks force
pushes and branch deletion, and allows Repository Admin emergency bypass.
`Vercel` preview checks remain non-required and are not substitutes for CI.

Optional hooks (the local `mypy` and `eslint` hooks run using the active Python
environment from `requirements-dev.txt` and local `node_modules` from `npm ci`):

```powershell
pre-commit install
```

### Windows Git Worktrees

Linked Windows git worktrees (for example `fusball.worktrees\<branch>`) do not
copy the gitignored `.venv` directory, and unactivated PowerShell shells hit the
Windows Store `python` stub. Run repository Python commands through
`.\scripts\py.ps1`, which works from the repository root or any subdirectory in
both PowerShell 7 (`pwsh`) and Windows PowerShell 5.1 (`powershell`):

```powershell
.\scripts\py.ps1 scripts/check.py
.\scripts\py.ps1 -m unittest test_stats.py
.\scripts\py.ps1 -m ruff check app
.\scripts\py.ps1 -m black --check app
```

`.\scripts\py.ps1` resolves `.venv\Scripts\python.exe` in two steps:

1. The current checkout or worktree's `.venv\Scripts\python.exe` first, so an
   explicitly created worktree-local `.venv` overrides the shared primary `.venv`.
2. Otherwise, the primary checkout's `.venv\Scripts\python.exe` resolved via
   `git rev-parse --git-common-dir`.

If neither interpreter exists, `.\scripts\py.ps1` exits non-zero with setup
instructions instead of falling back to global `py` or the Windows Store stub.

## Rollout Evidence

Passing repository tests proves branch behavior, not provider deployment.
Keep a redacted rollout record containing:

- Vercel Preview/Production deployment URL or ID and commit SHA;
- intended Vercel-to-Neon environment mapping;
- migration and integrity output with timestamps;
- `/api/health` readiness result;
- Clerk authorized-party and role checks;
- strict-mode negative auth checks;
- isolated restore-drill result and credential cleanup;
- controlled preview and production read/write observations.

Do not claim Preview or Production rollout complete until those external checks
have actually been performed. Never record secrets or full connection strings.

## Troubleshooting

Hosted:

- Startup failure in `clerk` mode: verify all Clerk values and `DATABASE_URL`.
  Outside `VERCEL_ENV=preview`, startup fails closed unless explicit
  `CLERK_AUTHORIZED_PARTIES` is configured. In `VERCEL_ENV=preview`, malformed
  `VERCEL_URL` / `VERCEL_BRANCH_URL` values (paths, query strings, userinfo,
  whitespace, or non-`https` schemes) or an empty resolved origin list also
  fail startup with `ValueError`.
- `/api/health` returns `503` (and `/phone` shows a mapped reason code in the
  offline banner and status bar):
  - `schema_incompatible`: pending or mismatched Neon migrations. Inspect with
    `python scripts\migrate_neon_schema.py`, apply with
    `python scripts\migrate_neon_schema.py --database-url "<database-url>" --apply`,
    then run `python scripts\check_neon_integrity.py --database-url "<database-url>"`.
  - `database_unavailable`: Neon connection failed; verify `DATABASE_URL`,
    Neon compute availability, and network access.
  - `data_directory_unavailable` / `store_unavailable`: storage backend could
    not initialize or respond; check runtime configuration and store logs.
  - Generic `API offline.`: network failure, timeout, non-JSON error, or
    unmapped reason. `/phone` recovers automatically once `/api/health`
    returns `200`.
- Signed in but unauthorized (`401` on `/api/auth/me` or missing Admin tab):
  verify the user has an active `app_users` row for the immutable Clerk subject
  and that the deployment origin is authorized (in Preview, verify
  `VERCEL_ENV=preview` and remove stale per-branch URLs from
  `CLERK_AUTHORIZED_PARTIES`).
- Preview changes production data: stop writes immediately and replace the
  preview `DATABASE_URL` with an isolated target.

Local:

- Writes return `503`: configure `WRITE_PIN_HASH` or
  `FUSBALL_PHONE_API_TOKEN` in `legacy` mode.
- Empty leaderboard: verify the selected directory contains `playerdb*`.
- Shelve files fail across OS/Python versions: restore a compatible backup or
  migrate through an exported snapshot rather than modifying files in place.

## See Also

- `authentication.md`
- `data-safety.md`
- `phone-api.md`
