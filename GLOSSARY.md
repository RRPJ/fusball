# Fusball

The shared language for players, matches, standings, and tournaments in the fusball app.

## Language

**Balanced lineup**:
A **Lineup** whose teams and positions give the most evenly matched contest possible for the players in it. *Avoid*: fair lineup (fair is about sharing playtime).

**Decider**:
A **Tournament match** played to resolve a **Group stage** tie that affects the winner, qualification, or knockout seeding. Its score does not change the original group totals.

**Form**:
A player's recent match performance across their last five matches in a selected time period, based solely on win/loss outcomes and independent of the **Rating system**. *Avoid*: win rate, streak.

**Group stage**:
A stage of a **Tournament** in which each team plays every other team in its group. Group standings determine which teams advance.

**Knockout stage**:
A stage of a **Tournament** in which a loss eliminates a team and the final determines the winner.

**Leaderboard**:
An ordered view of players for a selected **Rating system**, performance metric, and time period.

**Lineup**:
Which players fill each team and position in one match.

**Play session**:
All matches played on one calendar day, in the office's local time. *Avoid*: session on its own (means sign-in).

**Player profile**:
A summary of a player's statistics and recent matches.

**Present player**:
A player currently marked as available to be picked for a match. A player who is not present is **away**. *Avoid*: active player (active describes a match that has not been voided).

**Provisional Elo player**:
A player who has not played enough matches to qualify for ranked Elo **Leaderboard** standings.

**Rating system**:
The scoring model used to compute player offense, defense, and total ratings (`TrueSkill` by default, or replay-computed `Elo`). *Avoid*: ranking system, algorithm, engine.

**Stats**:
The public, read-only league statistics page at `/stats` presenting overview activity, rating trajectories, player breakdowns, doubles partnerships, rivalries, head-to-head comparisons, the Hall of Records, and notable matches. *Avoid*: analytics dashboard, metrics page, reporting view.

**Suggested lineup**:
A **Balanced lineup** of the **Present players** who have played least in the current **Play session**. *Avoid*: auto lineup, random lineup.

**Tournament**:
A standalone competition whose matches determine its own winner if it finishes. A **Tournament** is not defined by a **Play session** or a league season.

**Tournament match**:
A rated league match that also counts toward the outcome of a **Tournament**.

**Tournament team**:
A pair of players who compete together throughout a **Tournament**.
