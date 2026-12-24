# Fusball

The shared language for players, matches, and standings in the fusball app.

## Language

**Form**:
A player's recent match performance across their last five matches in a selected time period, based solely on win/loss outcomes and independent of the **Rating system**. *Avoid*: win rate, streak.

**Leaderboard**:
An ordered view of players for a selected **Rating system**, performance metric, and time period.

**Player profile**:
A summary of a player's statistics and recent matches.

**Rating system**:
The scoring model used to compute player offense, defense, and total ratings (`TrueSkill` by default, or replay-computed `Elo`). *Avoid*: ranking system, algorithm, engine.

**Stats**:
The public, read-only league statistics page at `/stats` presenting overview activity, rating trajectories, player breakdowns, doubles partnerships, rivalries, head-to-head comparisons, the Hall of Records, and notable matches. *Avoid*: analytics dashboard, metrics page, reporting view.
