# Authentication And Authorization

## Hosted Contract (Preview And Production)

Both hosted Preview and Production use strict Clerk authentication:

- Vercel Preview and Production both run with `FUSBALL_AUTH_MODE=clerk` and the
  dedicated `/login` sign-in flow.
- Clerk verifies the individual session and immutable provider subject.
- Neon `app_users` rows determine whether that subject is active and which
  application role it has.
- Legacy PIN and token headers are ignored in strict mode.

API clients present the Clerk session token as
`Authorization: Bearer <session-token>`. The phone UI obtains and sends that
token automatically after sign-in.

This separates identity from application policy. A user can be disabled or
have their role changed without rotating a credential shared by every
operator.

The home page, static assets, confirmed tournament spectator pages,
`GET /api/health`, and the dedicated `/api/public/` leaderboard, stats,
profile, and tournament endpoints are public in every
mode, including installations with read PINs. These endpoints expose names,
standings, match participants, scores, and rating changes, but not internal
rating means or uncertainties. No-index directives are advisory, not access
controls. Separate history, H2H, presence, odds, and other existing reads
retain their previous policies; in compatibility modes without configured read
protection those reads were already anonymous. Writes and administration
retain their existing authorization.

The `/phone` client hides
operational content until Clerk resolves, but that UI gate is not the security
boundary: every protected `/api/*` route authorizes the request server-side.
Anonymous strict-mode visits are sent to `/login`, and the login `next` value
is restricted to a local path.

## Roles

| Role | Permissions |
| --- | --- |
| `reader` | Leaderboard, player, history, profile, stats, presence, and odds reads |
| `operator` | All reader permissions plus player creation, presence changes, lineup helpers, match submission, and tournament operation |
| `admin` | All operator permissions plus match listing, void, restore, and player deletion |

There is no role-administration API. Provisioning and role changes are
controlled database operations. Only rows with `status='active'` authorize
access. `display_name` is informational; authorization always uses the Clerk
`provider_subject`.

## Required Hosted Configuration

Set these separately for Vercel Preview and Production:

- `DATABASE_URL`: the matching Neon database
- `FUSBALL_AUTH_MODE=clerk`: set explicitly in both Preview and Production; the
  code default is `legacy`
- `CLERK_SECRET_KEY`: backend verification key
- `CLERK_PUBLISHABLE_KEY`: browser integration key
- `CLERK_AUTHORIZED_PARTIES`: comma-separated exact frontend origins. Mandatory
  in Production and local Clerk runs; optional in Vercel Preview when relying
  on automatic `VERCEL_ENV=preview` origin resolution (set it in Preview only
  if you also allow additional stable preview origins).
- `CLERK_FRONTEND_API_URL`: optional compatibility fallback used when the
  frontend origin cannot be derived from the publishable key

### Authorized-Party Origin Resolution

- **Vercel Preview (`VERCEL_ENV=preview` only):** The runtime combines any
  explicit `CLERK_AUTHORIZED_PARTIES` entries with normalized `https://<host>`
  origins derived from Vercel's `VERCEL_URL` and `VERCEL_BRANCH_URL` variables
  (trimming whitespace and trailing slashes, deduplicating while preserving
  order). `CLERK_AUTHORIZED_PARTIES` may be empty or unset in Preview as long
  as at least one valid preview origin resolves; otherwise startup fails closed
  with `ValueError`. Malformed preview host values (paths, query strings,
  fragments, userinfo `@`, whitespace, or non-`https` schemes) are rejected at
  startup.
- **Production and all other environments (`VERCEL_ENV=production`,
  `development`, unset, or any non-`preview` value):** `VERCEL_URL` and
  `VERCEL_BRANCH_URL` are completely ignored. Startup fails closed with
  `ValueError` unless explicit `CLERK_AUTHORIZED_PARTIES` is configured.

Production must use production credentials and stable explicit production
origin(s). Preview must use an isolated Neon branch/project and preview/test
Clerk configuration. Never put a production Neon URL into Vercel Preview.
Do not commit any of these values.

## Provisioning Application Users

Apply migrations first:

```powershell
python scripts\migrate_neon_schema.py --database-url "<database-url>" --apply
```

Obtain the immutable `user_...` subject from the Clerk dashboard or a verified
session, then insert the least-privileged role required:

```sql
INSERT INTO app_users (provider_subject, display_name, role, status)
VALUES ('user_...', 'Operator name', 'operator', 'active');
```

Change a role:

```sql
UPDATE app_users
SET role = 'admin', updated_at = NOW()
WHERE provider_subject = 'user_...';
```

Disable access while preserving audit attribution:

```sql
UPDATE app_users
SET status = 'disabled', updated_at = NOW()
WHERE provider_subject = 'user_...';
```

`GET /api/auth/me` returns the resolved subject, display name, and role for an
active managed session. A valid Clerk identity without an active `app_users`
row is not authorized.

## Compatibility Modes

`FUSBALL_AUTH_MODE` accepts:

- `clerk`: production standard; managed identity only.
- `hybrid`: managed identity first, with configured PIN/token fallback. Use
  only for a time-bounded rollback or transition.
- `legacy`: PIN/token behavior only. This is the local-development default.

In `hybrid` and `legacy`, `READ_PIN_HASH`, `WRITE_PIN_HASH`, and
`FUSBALL_PHONE_API_TOKEN` retain compatibility behavior. They are not a
substitute for individual production identity. Remove fallback secrets from
hosted configuration after strict Clerk validation.

## Preview Cutover And Verification Checklist

When moving Vercel Preview to strict Clerk or validating a new PR preview:

1. Confirm Preview environment variables use `FUSBALL_AUTH_MODE=clerk`, an
   isolated preview `DATABASE_URL`, and preview/test Clerk keys. Remove stale
   per-branch preview URLs from `CLERK_AUTHORIZED_PARTIES` (leave unset or list
   only stable preview origins so `VERCEL_URL` and `VERCEL_BRANCH_URL` resolve
   automatically when `VERCEL_ENV=preview`). Remove legacy fallback secrets
   once strict Preview validation completes.
2. Apply any pending Neon migrations to the isolated preview database and
   verify `GET /api/health` returns `200 {"ok": true}` (a `503` with
   `schema_incompatible` indicates pending or mismatched migrations).
3. Open `/phone` anonymously on the Preview URL and confirm redirect to
   `/login?next=/phone` (the same flow as Production, with no embedded
   `<SignIn />` on `/phone`).
4. Sign in via `/login` and verify `GET /api/auth/me` returns `200` with the
   expected `subject`, `display_name`, and `role` on both the deployment URL
   and branch alias URL without manual `CLERK_AUTHORIZED_PARTIES` edits.
5. Verify negative strict-mode checks (anonymous protected reads/writes return
   `401`, legacy PIN/token headers are ignored, `reader` writes return `403`).

## Rollout Validation And Evidence

The repository implements and tests strict Clerk behavior, but it cannot prove
external provider setup or deployment completion. Before declaring an
environment ready, record:

1. Vercel deployment URL/ID and commit SHA.
2. Redacted environment mapping showing strict mode and the intended Neon
   environment.
3. Clerk authorized-party configuration for the exact origin.
4. Successful sign-in and `GET /api/auth/me` results for each provisioned role.
5. Verify anonymous public standings and profiles; verify protected reads and
   writes reject anonymous users, reader writes are rejected, disabled users
   are rejected, and legacy headers are rejected in strict mode.
6. Operator write and admin correction checks against isolated preview data.

Do not publish session tokens, Clerk secrets, database URLs, or screenshots
containing them as rollout evidence.

## See Also

- `development.md`
- `phone-api.md`
- `phone-write-policy.md`
