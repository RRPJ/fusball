# Phone API Reference

The Fusball Flask application serves the browser UI and JSON API from the same
runtime. `app/phone_api.py:create_app()` is the composition root;
`api/index.py` exports the app for Vercel. Route implementations live under
`app/blueprints/`, while page templates and assets live under
`app/templates/` and `app/static/`.

## Deployment Profiles

- **Production:** Vercel + authoritative Neon + strict Clerk
  (`FUSBALL_AUTH_MODE=clerk`, explicit `CLERK_AUTHORIZED_PARTIES`).
- **Preview:** Vercel Preview + isolated Neon preview data + strict Clerk
  (`FUSBALL_AUTH_MODE=clerk`, dedicated `/login` flow, with automatic
  `VERCEL_ENV=preview` origin resolution for `VERCEL_URL` and
  `VERCEL_BRANCH_URL`).
- **Local development:** shelve under `app/` or
  `FUSBALL_PHONE_API_DB_DIR`, normally with legacy PIN/token compatibility.
  Local development can instead use Neon and Clerk when explicitly configured.

The code defaults to `legacy` auth mode for compatibility. Both Preview and
Production must set `FUSBALL_AUTH_MODE=clerk`; they must not rely on the
default.

## Browser Routes

- `GET /` renders the public leaderboard for anonymous and signed-in visitors.
- `GET /stats` renders the public read-only **Stats** page for anonymous and
  signed-in visitors, with `<meta name="robots" content="noindex, nofollow">`
  and zero-dependency interactive SVG charts.
- `GET /phone` renders the operator UI.
- `GET /tournaments/<id>` renders a confirmed tournament's read-only spectator page.
- `GET /login` renders the Clerk sign-in page only in strict `clerk` mode. In
  other modes it redirects to `/phone`.
- `GET /static/*` serves versioned CSS and JavaScript assets.

In strict mode `/phone` initially renders a Clerk bootstrap state. Browser
JavaScript resolves the session and redirects an anonymous visitor to
`/login?next=/phone`. The `/login` route accepts only a local `next` path and
falls back to `/phone` for unsafe values. This browser flow is not an
authorization boundary; API routes enforce access server-side.

## Public Leaderboard

The public page uses `GET /api/public/leaderboard`, `GET /api/public/stats`,
and `GET /api/public/player/<name>/profile`. They accept the same `scope`,
`system`, `limit`, and `recent_limit` parameters as their corresponding
existing read endpoints, with the same ordering, limits, and error responses. Stats exposes
only win rate, streak, improved, form score, and recent form. The leaderboard and profile
responses allowlist public presentation fields and omit internal rating means
and uncertainties. Public leaderboard rows include `player_id`, the canonical
identifier for stats keys and profile paths; `name` remains the formatted
display name. The protected `/api/leaderboard` retains its existing default
response and authorization; `include_player_id=1` opts in to the additional
`player_id` field. The phone uses this option for its single protected
leaderboard refresh. `/api/stats` and `/api/player/<name>/profile` responses
and authorization are unchanged, apart from Elo qualification fields described
below.

Elo standings separate ranked players (at least 20 active all-time matches)
from provisional players (1-19), who have no rank number and show progress
toward 20. This threshold is not a statistical confidence guarantee. Elo
Total, Offense, Defense, Form, and Streak use All time. Elo Improved uses a
week, month, or quarter, defaults to This week when selected from All time,
and shows only players active during that period. It sorts by net change in
full-history Total Elo, with qualification still based on all-time matches.
Changing rating systems while Improved is selected preserves a bounded period.

Older phone snapshots without identifiers remain usable under the previous
rules, including name-derived stats and profile links after reconnecting.
Because their formatted names can have lost distinguishing whitespace, these
lookups cannot reliably distinguish all players. The phone warns that their
identities are unverified until a successful refresh replaces the snapshot
with canonical identifiers.

Older Elo snapshots without qualification metadata are incompatible and are
not displayed. A successful Elo refresh saves a compatible snapshot; existing
compatible TrueSkill snapshots remain usable.

Names, match lineups, opponents, scores, and rating changes are intentionally
public in all authentication modes, even with a read PIN. Search-engine
`noindex` directives on the page and public API are advisory, not privacy or
access controls. Separate history and head-to-head APIs, presence, odds,
other reads, and all writes keep their previous authorization. In legacy and
hybrid configurations without read protection, other reads were already
anonymous.

The page stores the last successful selection per **Rating system** in browser
local storage without mixing TrueSkill and Elo snapshots. A snapshot saved
before canonical identifiers were added is not reused; a successful refresh
creates a new snapshot. A network or service failure displays the saved
snapshot for the active rating system (including its exact metric, period, and
rating system) as stale, disables alternative selections, and requires a
connection for profiles. A service failure also displays an error; without a
snapshot for the active rating system the leaderboard is explicitly
unavailable. Retry or reconnect to refresh. Cached profiles are never
displayed. The strict-mode phone link opens `/login?next=/phone`;
compatibility modes link to `/phone`.

## Public Stats (`/stats`)

The public **Stats** page at `GET /stats` is accessible in every auth mode
(`legacy`, `hybrid`, `clerk`) without credentials, linked from `/`, `/phone`,
and inline **Player profiles** (`/stats?player=<player_id>`). It uses two
allowlisted public endpoints that always set `X-Robots-Tag: noindex, nofollow`,
exclude voided matches, omit private actor/audit/version/idempotency metadata,
return `400` on invalid parameters, and return `503` when the write store is
unavailable:

- `GET /api/public/analytics?scope=<scope>&system=<system>&mode=<mode>`:
  validates `scope` in `{all, this_quarter, this_month, this_week}`, `system`
  in `{trueskill, elo}`, and `mode` in `{all, singles, doubles}`. Returns
  league overview KPIs (including pre-match prediction accuracy excluding exact
  50/50 toss-ups), time-bucketed match volume (`day`/`week`/`month`), scoreline
  distribution, UTC match timestamps for client-side local-timezone play
  rhythm, full-history chronological rating trajectories (TrueSkill exposed
  level `mu - 3*sigma` or integer-rounded Elo), sortable player breakdown rows
  with doubles Offense/Defense splits, qualifying Top Doubles Duos (including
  Duo Synergy) and Top Rivalries (min 3 matches), positive-only Hall of Records
  awards (min 5 matches for player rate awards), and Notable Matches tabs
  (`latest`, `upsets`, `swings`, `thrillers`, `shutouts`) with doubles teams in
  human-facing `Defense + Offense` order. Elo player breakdown and trajectory
  metadata include current all-time `match_count` and `qualified`; bounded
  trajectories show full-history Elo observed during the selected period.
- `GET /api/public/h2h?p1=<id>&p2=<id>&scope=<scope>&system=<system>&mode=<mode>`:
  requires two distinct player identifiers (`400` otherwise) and returns safe
  public head-to-head opponent and doubles-partner aggregates plus recent
  meetings in `Defense + Offense` order.

Unlike `/`, `/stats` does not cache snapshots in `localStorage`; network or API
failures show an inline error banner with a Retry control. Active filters and
key selections synchronize to URL query parameters (`system`, `scope`, `mode`,
`player`/`players`, `series`, `h2h1`, `h2h2`, `tab`).

## Tournaments

Open **Tournaments** in `/phone` to draw a new competition or resume any
confirmed one. Select 4–16 distinct existing players in an even count; away
players are eligible. Choose strength-balanced or manual pairs and random
(default) or seeded placement. Preview the actual draw before confirming it.
Confirmation locks the roster, partners, placement, and stages; offense and
defense are still chosen at each fixture.

| Teams | Group only | Knockout only | Group + knockout: qualifiers per group |
| --- | --- | --- | --- |
| 2 | — | Yes | — |
| 3 | Yes | — | 2 |
| 4 | Yes | Yes | 2 or 4 |
| 5 | Yes | — | 2 or 4 |
| 6 | — | — | 1 or 2 |
| 7 | — | — | 1 or 2 |
| 8 | — | Yes | 1, 2, or 4 |

Group standings use wins, goal difference, and then goals scored. A tie
affecting the winner, qualification, or seeding creates a Decider (a mini
round robin when more than two teams tie). Its scores do not change group
totals. The group placements seed the knockout bracket without byes.

| Endpoint | Contract |
| --- | --- |
| `GET /api/tournaments/setup` | Player identifiers and the allowed formats by team count |
| `GET /api/tournaments` | Confirmed tournament summaries (`id`, `confirmed_at`, `status`, `champion`, `group_stage`, `knockout_stage`, `qualifiers`, `teams`), newest first |
| `POST /api/tournaments/preview` | Body: `players`, `pairing` (`balanced` or `chosen`), `pairs` for chosen pairs, `placement` (`random` or `seeded`), Boolean `group_stage` and `knockout_stage`, and `qualifiers` for the combined format |
| `POST /api/tournaments/<id>/confirm` | Confirm the saved draw without rerolling |
| `DELETE /api/tournaments/<id>/preview` | Discard an unconfirmed preview |
| `POST /api/tournaments/<id>/fixtures/<fixture_id>/result` | Submit a finished doubles result in fixture-side order with an `Idempotency-Key`; team arrays are offense-first |
| `POST /api/tournaments/<id>/cancel` | Permanently cancel an ongoing tournament with `{"confirm": true}`; does not void results |
| `GET /api/public/tournaments/<id>` | Anonymous view with teams (including exposed `average_level`), `balance_spread`, draw order (`placement`), fixtures and scores (including `state`, `winner`, `group`, `round`, `slot`), standings (including `advances`, `tied`, `needs_decider`), status, and champion; drafts return `404` |

Only the last endpoint and the spectator page are public. Tournament
operation uses the existing write authorization. Public responses omit
raw `*_mu`/`*_sigma`, `strength`, actor, audit, rating snapshot, and idempotency fields. Managed admins use
the normal match void/restore routes; admin match records linked to a
tournament include `tournament_fixture` (`tournament_id`, `fixture_id`).

## Authentication

### Production Clerk Contract

Hosted production uses a Clerk session token:

```http
Authorization: Bearer <Clerk session token>
```

The backend verifies the Clerk session and authorized party, then resolves the
immutable Clerk subject against an active row in Neon's `app_users` table.
Unknown or disabled users are not authorized.

| Role | API access |
| --- | --- |
| `reader` | Read endpoints |
| `operator` | Reads plus presence, lineup, player, and match writes |
| `admin` | Operator access plus match listing, void/restore, and player deletion |

`GET /api/auth/me` returns the resolved `subject`, `display_name`, and `role`.
Admin routes require a managed `admin` actor even in `legacy` or `hybrid`
deployments; a PIN or shared token cannot authorize corrections.

### Compatibility Modes

`FUSBALL_AUTH_MODE` accepts:

- `legacy`: managed authentication is disabled. Reads may use `X-Read-Pin` or
  `X-Write-Pin`; writes use `X-Write-Pin`, or `X-Operator-Token` when no writer
  PIN hash is configured.
- `hybrid`: a managed actor is used when present; otherwise the configured
  legacy PIN/token checks remain available.
- `clerk`: managed identity only. `X-Read-Pin`, `X-Write-Pin`, and
  `X-Operator-Token` are ignored for authorization.

In non-strict modes, reads are open when neither read nor writer PIN hashes are
configured. If `WRITE_PIN_HASH` is configured, write requests require
`X-Write-Pin`. If it is absent, writes fall back to `X-Operator-Token` matched
against `FUSBALL_PHONE_API_TOKEN`; without either write configuration, writes
return `503`.

## Environment Configuration

### Hosted Production And Preview

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Selects authoritative Neon storage |
| `FUSBALL_AUTH_MODE` | Set to `clerk` for both Preview and Production |
| `CLERK_SECRET_KEY` | Backend session verification |
| `CLERK_PUBLISHABLE_KEY` | Browser Clerk integration; also used to derive the frontend origin |
| `CLERK_AUTHORIZED_PARTIES` | Comma-separated exact allowed frontend origins (required in Production; optional in Vercel Preview where `VERCEL_ENV=preview` appends normalized `VERCEL_URL` / `VERCEL_BRANCH_URL` origins) |
| `CLERK_FRONTEND_API_URL` | Optional frontend-origin compatibility fallback |

When `VERCEL_ENV` is anything other than `preview` (including `production`,
`development`, or unset), `VERCEL_URL` and `VERCEL_BRANCH_URL` are ignored and
startup fails closed unless explicit `CLERK_AUTHORIZED_PARTIES` is configured.
Preview must use preview-specific Neon and Clerk values and must never point at
production ranking data.

### Local And Rollback Compatibility

| Variable | Purpose |
| --- | --- |
| `FUSBALL_PHONE_API_DB_DIR` | Shelve/log data-directory override |
| `READ_PIN_HASH` | Werkzeug-compatible hash for `X-Read-Pin` |
| `WRITE_PIN_HASH` | Werkzeug-compatible hash for `X-Write-Pin` |
| `FUSBALL_PHONE_API_TOKEN` | Shared `X-Operator-Token` value when no writer PIN is configured |
| `FUSBALL_AUTH_MODE` | `legacy`, `hybrid`, or `clerk` |

Operational backup/restore tooling additionally uses `FUSBALL_BACKUP_KEY` and
`RESTORE_DATABASE_URL`; those variables are not consumed by API request
handling.

## Readiness

### `GET /api/health`

Public readiness endpoint.

- `200`: `{"ok": true}` when the selected store is ready.
- `503`: store resolution failed or readiness failed.

Shelve readiness checks the configured data directory and reads the current
player store when present. Neon readiness checks connectivity, all required
tables, and an exact match between the applied `schema_migrations` rows and the
ordered migration manifest. Failure responses expose a non-secret `reason`
without including connection details:

- `schema_incompatible`: pending or mismatched database migrations / schema
  update required.
- `database_unavailable`: Neon database could not be reached.
- `data_directory_unavailable`: local shelve data directory is unavailable.
- `store_unavailable`: storage backend could not initialize or respond.

`/phone` maps these four known `reason` codes into clear offline banner and
status messages (updating the banner even if an earlier `503` already triggered
offline mode), never displays secrets or unknown internal fields, falls back to
`API offline.` for network errors, timeouts, non-JSON responses, or unknown
reasons, and recovers automatically when `/api/health` returns `200`.

## Identity

### `GET /api/auth/me`

Requires a valid managed Clerk identity.

```json
{
  "subject": "user_...",
  "display_name": "Operator Name",
  "role": "operator"
}
```

Returns `401` when no active managed actor resolves. Legacy credentials do not
make this endpoint return an identity.

## Read Endpoints

These routes require `reader`, `operator`, or `admin` in strict Clerk mode.
Compatibility access follows the mode rules above.

### `GET /api/leaderboard`

Query parameters:

- `limit`: clamped to `1`-`200`; default `50`
- `scope`: `all`, `this_quarter`, `this_month`, or `this_week`
- `system`: `trueskill` (default) or `elo`

Returns `count` and `items`. Each item includes position, display name, rank,
level, and offense/defense values. For `system=trueskill`, `level` is the
average of exposed offense and defense TrueSkill levels and rows include
`offense_mu`, `offense_sigma`, `defense_mu`, and `defense_sigma`. For
`system=elo`, ratings are computed by replaying active match history from
`1500` across all active history. Only `scope=all` is accepted for Elo
leaderboards; bounded Elo scopes return `400` on both public and protected
routes. Players with no active matches are omitted. Elo rows have integer
`level`, `offense_level`, and `defense_level`, plus `match_count` (active
all-time singles and doubles matches) and Boolean `qualified`. Provisional
rows have null `position` and `rank`; qualified ranks and tie labels exclude
them. The limit applies to the combined list, with qualified players first.
TrueSkill-only `*_mu`/`*_sigma` fields are omitted. Invalid `scope` or `system`
returns `400`.

### `GET /api/players`

Returns display-cased player names:

```json
{"count": 2, "items": ["Alice", "Bob"]}
```

### `GET /api/presence`

Returns players currently present.

- Neon: durable `player_presence` rows whose `expires_at` is later than
  `NOW()`. Rows expire after eight hours.
- Shelve: an in-process set for the lifetime of the server/store instance.

Optional query parameter `day_start` takes the same value as for
[`POST /api/lineup/suggest`](#post-apilineupsuggest). With it, the response also
reports each present player's match count in the current play session, keyed by
the names in `items`:

```json
{"count": 2, "items": ["Alice", "Bob"], "match_counts": {"Alice": 1, "Bob": 0}}
```

An invalid `day_start` returns `400`.

### `GET /api/odds`

Query parameters:

- required: `red_off`, `blue_off`
- doubles: `mode=doubles`, with optional `red_def` and `blue_def` query values

Returns a rounded win `probability` and ratio text. The phone UI supplies both
defenders for doubles. Unknown players return `400`; an empty rating store
returns `503`.

### `GET /api/h2h`

Query parameters: two distinct names in `p1` and `p2`. Invalid input returns
`400`.

### `GET /api/team-h2h`

Query parameters: comma-separated `team1` and `team2`. Both teams must have the
same size, either one or two. Doubles order is significant and remains
offense-first internally.

### `GET /api/stats`

Query parameters:

- `scope`: `all` (default), `this_quarter`, `this_month`, or `this_week`
- `system`: `trueskill` (default) or `elo`

Invalid `scope` or `system` returns `400`. Under `system=elo`, `improved`
reports the rounded whole-number net all-time Total Elo change during the
selected period.

Each active player entry includes `form_score` (`round((wins + 0.5 * (5 - played)) / 5, 3)`
in `[0.0, 1.0]`, computed strictly from the player's last five active matches
in `recent_form_5` and independent of `system`) alongside `win_rate` and
`recent_form_5`. Both the public and phone **Leaderboard** views sort the
**Form** metric by placing active players above zero-match (`—`) players, then
`form_score` descending, then left-padded 5-slot recency order from most recent
slot backward (`W > · > L`), then matches played in the 5-match window
descending, and finally overall rating `position` ascending. Older cached
snapshots lacking `form_score` degrade gracefully by deriving the score from
`recent_form_5`.

### `GET /api/player/<name>/profile`

Query parameters:

- `scope`: `all` (default), `this_quarter`, `this_month`, or `this_week`
- `system`: `trueskill` (default) or `elo`
- `recent_limit`: clamped to `1`-`10`; default `5`

Invalid `scope` or `system` returns `400`. `summary` includes `form_score`
(`float | null`, `null` when the player has zero matches in the selected
period) alongside `games`, `wins`, `win_rate`, `streak`, `recent_form_5`, and
`last_match`. Under `system=elo`, `recent_matches`
deltas and `trend` report rounded whole-number all-time Elo deltas for matches
in the selected scope (`0` for the unplayed role in doubles).
Elo profiles also include current all-time `match_count` and `qualified`, even
when their displayed matches and deltas are period-filtered.

### `GET /api/player/<name>/history`

Query parameter `n` is clamped to `1`-`50`; default `10`. Returns raw
TrueSkill rating snapshots for the normalized player name.

Normal history-derived reads exclude voided matches.

## Operator Endpoints

These routes require `operator` or `admin` in strict Clerk mode.

### `POST /api/presence`

Body:

```json
{"name": "alice", "active": true}
```

The player must exist and `active` must be Boolean. In Neon, activation
upserts and refreshes the eight-hour expiry; deactivation deletes the row.
Locally it updates the process-local set. Success returns `200`.

### `POST /api/presence/clear`

Clears all presence for the selected store and returns `200`.

### `POST /api/lineup/suggest`

Body:

```json
{"mode": "singles", "day_start": "2026-03-09T23:00:00.000Z"}
```

`mode` is `singles` or `doubles`. `day_start` is required: the instant the
phone's current day began (its local midnight), as ISO 8601 with a UTC offset
or `Z`. The server never infers it from its own time zone.

The route picks from present known players, favouring those with the fewest
matches in the current play session. A player's count is the number of
non-voided matches, singles or doubles, they appear in since `day_start`. A
player with a lower count is always picked before one with a higher count; ties
at the cut-off are random. In doubles the picked players are then arranged into
the most balanced teams and positions.

The response has the slot assignment in `selected`:

```json
{"ok": true, "mode": "singles", "selected": {"red_offense": "alice", "red_defense": null, "blue_offense": "bob", "blue_defense": null}}
```

Returns `400` when `day_start` is missing or invalid, or when too few players
are present. This is a computation endpoint and does not persist a match.

### `POST /api/lineup/random`

Body:

```json
{"mode": "singles"}
```

Draws players, teams and positions uniformly at random from present known
players, ignoring match counts and ratings. The response has the same shape as
for suggest. Returns `400` for an invalid `mode` or when too few players are
present. It does not persist a match.

### `POST /api/lineup/auto`

Body:

```json
{
  "mode": "doubles",
  "selected": {
    "red_defense": "alice",
    "red_offense": "bob",
    "blue_defense": "carol",
    "blue_offense": "dave"
  }
}
```

Requires four unique existing players and returns the most balanced slot
assignment of those four. The phone's **Balance teams** button uses it.

### `POST /api/players`

Body:

```json
{"name": "Rutger"}
```

Names are normalized to lowercase and pass a 2-30 length check. The current
character rule is `[a-z][a-z\- ]+[a-z]`: letters, spaces, and hyphens, with a
letter at both ends and a practical minimum of three characters. Success
creates default offense and defense ratings and returns `201`. An existing
player returns `409`.

### `POST /api/matches`

Body:

```json
{
  "team1": ["alice"],
  "team2": ["bob"],
  "score1": 5,
  "score2": 3
}
```

Rules:

- balanced singles or doubles only
- every player must already exist
- no player may appear twice
- integer, non-negative scores
- exactly one side must reach `5`

`Idempotency-Key` is optional at the API boundary and is limited to 128
characters. The phone UI always sends a generated key. Hosted clients should
do the same: Neon persists the key uniquely, returns the original result for
the same payload, and rejects reuse for another payload. Without a key, the
runtime has only a 60-second process-local duplicate-signature fallback, which
is not a durable hosted guarantee.

Neon performs rating updates, match history insertion, and submit-event
insertion in one transaction serialized by a PostgreSQL advisory transaction
lock. Local shelve uses `phone_api_write.lock`.

Success returns `201`, including `match_id`, teams, scores, and winner.
Managed submissions persist the Clerk subject; compatibility submissions use
`legacy:shared-credential`.

#### Doubles Ordering

Submitted and stored doubles arrays are offense-first:

```text
[offense, defense]
```

The phone UI displays them as:

```text
Defense + Offense
```

Clients must not reverse arrays before calling odds, team H2H, or match submit.

## Admin Match Corrections

These routes always require a managed actor with the `admin` role.

### `GET /api/admin/matches`

Query parameter `limit` is clamped to `1`-`100`; default `30`. Returns active
and voided matches with lifecycle `status`, `version`, `submitted_by`,
`submitted_by_display_name` (when resolvable), and ordered audit `events`.

### `POST /api/admin/matches/<match-id>/void`

### `POST /api/admin/matches/<match-id>/restore`

Required header:

```http
Idempotency-Key: <unique request ID>
```

Body:

```json
{
  "reason": "Incorrect score",
  "expected_version": 1
}
```

The reason must be 3-500 characters. `expected_version` must be an integer,
and the idempotency key must be non-empty and at most 128 characters.

Corrections never delete the original match. They:

1. verify current replay parity,
2. enforce the expected version and target lifecycle state,
3. update the match to `active` or `voided`,
4. append an actor-attributed `void` or `restore` event, and
5. rebuild materialized ratings from active history.

Neon performs those steps atomically under the same rating-replay advisory
transaction lock used by match submit. The local adapter uses
`phone_api_write.lock`.

Responses:

- `200`: correction applied, or an identical request key replayed
- `400`: malformed body, reason, version, or idempotency key
- `404`: match not found
- `409`: stale version, already-in-target-state request, request-key conflict,
  replay-parity failure, or local lock contention

## Admin Player Deletion

These routes always require a managed actor with the `admin` role.

### `GET /api/admin/players`

Returns all players with `active_match_count`, `voided_match_count`,
`total_match_count`, `last_match_at`, and current TrueSkill ratings/levels,
sorted with zero-match and least-recently-played players first.

### `GET /api/admin/players/<name>/deletion-preview`

Read-only dry run for deleting `<name>`. Returns the counts of active and
voided matches that would be deleted, the list of remaining `affected_players`
with current vs. projected levels/ratings and deltas, and a concurrency token
(`expected_state_hash`). Does not mutate store state. Returns `404` when the
player does not exist.

### `POST /api/admin/players/<name>/delete`

Required header:

```http
Idempotency-Key: <unique request ID>
```

Body:

```json
{
  "reason": "Inactive player cleanup",
  "expected_state_hash": "<preview token>"
}
```

`reason` must contain 3-500 characters after trimming, `expected_state_hash`
must be a non-empty string issued by the deletion preview, and
`Idempotency-Key` must be 1-128 characters.

Hard deletion:

1. checks `player_events` for idempotent replay of `Idempotency-Key` (replaying
   the same key for the same player returns `200` with `idempotent: true` even
   after removal; reusing the key for another player returns `409`),
2. verifies deterministic replay parity and that `expected_state_hash` matches
   current state,
3. deletes all active and voided matches involving the player (and those
   matches' `match_events`),
4. removes the player from `players`, `rating_baselines`, `recent_players`,
   and presence,
5. replays all remaining active matches chronologically from remaining
   baselines, updating materialized ratings and rewriting `before`/`after`
   snapshots on remaining active matches while leaving unrelated voided matches
   untouched, and
6. appends an audit entry to `player_events`.

Neon performs these steps atomically under the shared rating-replay advisory
transaction lock. Local shelve acquires `phone_api_write.lock`, rolls back
shelf and presence mutations on error, and leaves legacy `logfile.log`
untouched. The deleted player's name is freed and can later be created again
via `POST /api/players`.

Responses:

- `200`: player deleted, or an identical request key replayed
- `400`: malformed body, reason, state hash, or idempotency key
- `404`: player not found
- `409`: stale `expected_state_hash`, request-key reuse for a different player,
  replay-parity failure, or local lock contention

## Common Status Behavior

| Status | Meaning |
| --- | --- |
| `200` | Successful read, presence/lineup operation, admin correction, or player deletion |
| `201` | Player created or match submitted/idempotently replayed |
| `400` | Request validation failure; match-key reuse with another payload is also surfaced here |
| `401` | Authentication missing/invalid for reads, strict Clerk writes, admin routes, or legacy token mode |
| `403` | Authenticated managed role lacks permission, or writer PIN authorization fails |
| `404` | Admin lifecycle match ID or admin target player not found |
| `409` | Duplicate player/submit, local writer contention, or lifecycle conflict |
| `500` | Persistence operation failed |
| `503` | Store/readiness unavailable, empty odds store, or legacy write auth is not configured |

## Phone Page Freshness

The browser UI distinguishes:

- `Live`: current API data
- `Fetching ...`: an active request with elapsed time
- `Snapshot mode`: cached leaderboard from browser `localStorage`

Offline snapshot mode disables match entry. The leaderboard refreshes after
successful submit and filter changes rather than continuously polling.
Presence durability follows the selected store: durable/expiring in Neon and
process-local in shelve.

## Operations

Vercel Production should use production Neon and strict Clerk. Vercel Preview
should use isolated preview Neon and Clerk configuration. `vercel.json` sends
all routes to `api/index.py`.

`run_phone_api_dev.bat` is the local shelve development launcher.

## See Also

- [Architecture](architecture.md)
- [Authentication](authentication.md)
- [Data safety](data-safety.md)
- [Development](development.md)
- [Phone write policy](phone-write-policy.md)
