# Coding Standards

> **Scope (review-only):** This document captures **review-stage judgement calls only**. Mechanical formatting, linting, import ordering, static typechecking, and automated CI checks are enforced by Ruff, Black, `mypy`, `python scripts/check.py`, and `npm run lint:js` (see [docs/development.md](docs/development.md#regression-and-style-checks)) and are intentionally omitted here.

Use canonical domain terms from [GLOSSARY.md](GLOSSARY.md) (**Form**, **Leaderboard**, **Player profile**, **Rating system**, **Stats**) consistently when reviewing changes against these rules.

## 1. Async UI State Coherence

- **Bind fetched views to query dimensions:** Tag or key every fetched view payload and `localStorage` snapshot with its active query dimensions (such as `scope`, `system`, `mode`, metric, and time period). On offline fallback, clear or replace stale views when no matching snapshot exists so cross-filter or cross-**Rating system** data never mixes in **Leaderboard**, **Player profile**, or phone views.
- **Guard every independent async loader:** On pages with multiple independent loaders (such as **Stats** main `refresh()` and head-to-head `loadH2H()`), give each loader its own monotonic request-version counter and increment it on *every* invalidation path—early returns, `< 2` empty states, offline transitions, and parent-loader errors—before discarding stale responses.
- **Clear stale DOM and pair errors with Retry:** Clear stale rendered DOM whenever a load fails so outdated results never appear alongside an error state, and pair every inline error banner (including secondary widgets such as head-to-head) with a dedicated **Retry** control.
- **Keep URL query state canonical:** Deduplicate multi-value URL query parameters (for example, `?players=alice,alice,bob`) when parsing and serializing filter state, and re-sync the URL after automatic fallback reconciliation drops previously selected players or pairs under active filters.

## 2. Unbundled Browser JS Helpers

- **Default to self-contained page scripts:** Keep the unbundled page scripts (`app/static/js/login.js`, `app/static/js/phone.js`, `app/static/js/public.js`, `app/static/js/stats.js`) self-contained for small pure UI or sorting helpers (such as **Form** key/comparison helpers) duplicated across at most 2 pages. This explicitly overrides generic duplicated-code review smells for small page-local helpers.
- **Extract a shared static JS helper only when warranted:** Extract shared browser JS only when logic is needed across 3 or more pages, or carries high drift risk (auth/API protocol, `localStorage` snapshot schema, or shared cross-page state contracts).
- **Complete registration for any new shared JS file:** Whenever a shared static JS file is introduced:
  1. Register its relative path in `_compute_asset_version` in [app/phone_api.py](app/phone_api.py).
  2. Load it before dependent page scripts in every relevant template under `app/templates/`.
  3. Cover it in the corresponding browser test suites (`test_public_leaderboard.py`, `test_stats.py`, `test_phone_browser.py`).

## 3. Single Source Of Truth For Replay And Rating System Helpers

- **Share core helpers across Rating systems:** Reuse shared input, scope, and **Rating system** validation, rank-label grouping, and single-pass active-history replay structures across `TrueSkill` and `Elo` rather than duplicating replay or **Leaderboard** shaping logic per **Rating system**.
- **Centralize pure rating and Stats computation:** Keep pure rating, **Form**, and **Stats** aggregation in `app/services/` so **Leaderboard**, **Stats**, and **Player profile** endpoints derive consistent results from the same active match history.

## 4. Doc-Sync Triggers

Changes matching any trigger below must update the corresponding documentation in the same change:

| Change trigger | Required documentation update |
| --- | --- |
| Adding, removing, or renaming modules under `app/services/` | [docs/architecture.md](docs/architecture.md#core-services) (`Core Services`) |
| Changing browser `localStorage` snapshot shapes or client/API contracts | [docs/phone-api.md](docs/phone-api.md) (and [docs/phone-write-policy.md](docs/phone-write-policy.md) for write, lock, idempotency, or correction semantics) |
| Changing auth modes, Clerk integration, or role enforcement | [docs/authentication.md](docs/authentication.md) |
| Changing persistence, migrations, backup, integrity, export, or restore behavior | [docs/data-safety.md](docs/data-safety.md) |
| Changing verification commands, test discovery, or CI workflows | [docs/development.md](docs/development.md) |

## 5. Domain Vocabulary And Comment Restraint

- **Match the glossary:** Use canonical terms from [GLOSSARY.md](GLOSSARY.md) in UI copy, API surfaces, tests, and docs, and reject the `*Avoid*` terms listed there.
- **Comment only non-obvious intent:** Add code comments and docstrings only when intent, invariants, or non-obvious trade-offs cannot be read directly from the code; omit restatements of what the code already says.
