"""Pure positional, margin-of-victory Elo calculation and history replay."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, Mapping, NamedTuple, Sequence

from services.domain_models import EloRating

ELO_INITIAL_RATING = 1500.0
ELO_K_FACTOR = 32.0
ELO_QUALIFYING_MATCHES = 20


class EloSnapshot(NamedTuple):
    before: EloRating
    after: EloRating


class EloHistoryEntry(NamedTuple):
    record: Mapping[str, Any]
    snapshots: dict[str, EloSnapshot]


def elo_match_counts(history: Sequence[EloHistoryEntry]) -> dict[str, int]:
    return dict(Counter(name for entry in history for name in entry.snapshots))


def default_elo_rating() -> EloRating:
    return (ELO_INITIAL_RATING, ELO_INITIAL_RATING)


def elo_total(rating: EloRating) -> float:
    return (rating[0] + rating[1]) / 2.0


def team_elo_rating(ratings: Mapping[str, EloRating], team: Sequence[str]) -> float:
    if len(team) == 1:
        offense, defense = ratings[team[0]]
        return (offense + defense) / 2.0
    if len(team) == 2:
        # Internal doubles order is offense-first: [offense, defense].
        return (ratings[team[0]][0] + ratings[team[1]][1]) / 2.0
    raise ValueError("only singles or doubles teams are supported")


def elo_expected_score(rating1: float, rating2: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((rating2 - rating1) / 400.0))


def calculate_elo_update(
    ratings: Mapping[str, EloRating],
    team1: Sequence[str],
    team2: Sequence[str],
    score1: int,
    score2: int,
) -> dict[str, EloRating]:
    """Return updated (offense, defense) Elo ratings for players in one match."""
    if len(team1) != len(team2) or len(team1) not in {1, 2}:
        raise ValueError("only balanced singles or doubles matches are supported")

    r1 = team_elo_rating(ratings, team1)
    r2 = team_elo_rating(ratings, team2)
    expected1 = elo_expected_score(r1, r2)

    if score1 > score2:
        actual1 = 1.0
        mov = math.log(abs(score1 - score2) + 1) * (2.2 / ((r1 - r2) * 0.001 + 2.2))
    elif score1 < score2:
        actual1 = 0.0
        mov = math.log(abs(score1 - score2) + 1) * (2.2 / ((r2 - r1) * 0.001 + 2.2))
    else:
        actual1 = 0.5
        mov = 1.0

    delta = ELO_K_FACTOR * mov * (actual1 - expected1)

    updated: dict[str, EloRating] = {}
    if len(team1) == 1:
        p1, p2 = team1[0], team2[0]
        p1_off, p1_def = ratings[p1]
        p2_off, p2_def = ratings[p2]
        updated[p1] = (p1_off + delta, p1_def + delta)
        updated[p2] = (p2_off - delta, p2_def - delta)
    else:
        t1_off, t1_def = team1[0], team1[1]
        t2_off, t2_def = team2[0], team2[1]
        updated[t1_off] = (ratings[t1_off][0] + delta, ratings[t1_off][1])
        updated[t1_def] = (ratings[t1_def][0], ratings[t1_def][1] + delta)
        updated[t2_off] = (ratings[t2_off][0] - delta, ratings[t2_off][1])
        updated[t2_def] = (ratings[t2_def][0], ratings[t2_def][1] - delta)

    return updated


def replay_elo_history(
    records: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, EloRating], list[EloHistoryEntry]]:
    """Replay active records and return final ratings plus per-match before/after Elo pairs."""
    ratings: dict[str, EloRating] = {}
    history: list[EloHistoryEntry] = []

    for record in records:
        if record.get("status", "active") != "active":
            continue
        raw_team1 = record.get("team1", [])
        raw_team2 = record.get("team2", [])
        if not isinstance(raw_team1, Sequence) or not isinstance(raw_team2, Sequence):
            continue
        team1 = [str(name).lower() for name in raw_team1]
        team2 = [str(name).lower() for name in raw_team2]
        if len(team1) != len(team2) or len(team1) not in {1, 2}:
            continue

        participants = team1 + team2
        for name in participants:
            ratings.setdefault(name, default_elo_rating())

        before = {name: ratings[name] for name in participants}
        score1 = int(record.get("score1", 0))
        score2 = int(record.get("score2", 0))
        updated = calculate_elo_update(ratings, team1, team2, score1, score2)
        for name in participants:
            ratings[name] = updated[name]

        snapshots = {name: EloSnapshot(before[name], ratings[name]) for name in participants}
        history.append(EloHistoryEntry(record, snapshots))

    return ratings, history


def replay_elo_from_records(records: Sequence[Mapping[str, Any]]) -> dict[str, EloRating]:
    """Replay ordered active match records from 1500.0 and return final Elo ratings."""
    ratings, _ = replay_elo_history(records)
    return ratings
