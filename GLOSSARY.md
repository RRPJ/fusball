# Fusball

The shared language for players, matches, and standings in the fusball app.

## Language

**Form**:
A player's recent match performance across their last five matches in a selected time period, based solely on win/loss outcomes and independent of the **Rating system**. *Avoid*: win rate, streak.

**Leaderboard**:
An ordered view of players for a selected **Rating system**, performance metric, and time period.

**Play session**:
All matches played on one calendar day, in the office's local time. *Avoid*: session on its own (means sign-in).

**Player profile**:
A summary of a player's statistics and recent matches.

**Present player**:
A player currently marked as available to be picked for a match. A player who is not present is **away**. *Avoid*: active player (active describes a match that has not been voided).

**Rating system**:
The scoring model used to compute player offense, defense, and total ratings (`TrueSkill` by default, or replay-computed `Elo`). *Avoid*: ranking system, algorithm, engine.

**Stats**:
The public, read-only league statistics page at `/stats` presenting overview activity, rating trajectories, player breakdowns, doubles partnerships, rivalries, head-to-head comparisons, the Hall of Records, and notable matches. *Avoid*: analytics dashboard, metrics page, reporting view.
