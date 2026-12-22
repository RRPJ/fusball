"""Leaderboard row rendering shared by the phone API read routes and view."""

from __future__ import annotations

from string import capwords
from typing import Sequence

import trueskill
from odds import playerLevel

from services.domain_models import VALID_RATING_SYSTEMS, EloRating, RatingSystem
from services.elo import elo_total
from services.player_store import rank_labels_by_name, ranked_players
from services.store_contracts import BaseWriteStore


def _elo_rank_labels_by_name(ranked: Sequence[tuple[str, EloRating]]) -> dict[str, str]:
    rounded_totals = [round(elo_total(rating)) for _, rating in ranked]
    labels: dict[str, str] = {}
    for index, (name, _) in enumerate(ranked, start=1):
        level = rounded_totals[index - 1]
        matching_positions = [
            pos for pos, value in enumerate(rounded_totals, start=1) if value == level
        ]
        min_rank = matching_positions[0]
        max_rank = matching_positions[-1]
        labels[name] = str(min_rank) if min_rank == max_rank else f"{min_rank}-{max_rank}"
    return labels


def load_leaderboard(
    store: BaseWriteStore,
    limit: int = 50,
    scope: str = "all",
    *,
    include_player_id: bool = False,
    system: RatingSystem = "trueskill",
) -> list[dict[str, object]]:
    if system not in VALID_RATING_SYSTEMS:
        raise ValueError(f"unsupported rating system: {system}")

    if system == "elo":
        elo_ratings = store.leaderboard_ratings(scope, system="elo")
        if not elo_ratings:
            return []

        ranked_elo = sorted(
            elo_ratings.items(),
            key=lambda kv: (-elo_total(kv[1]), kv[0]),
        )
        labels = _elo_rank_labels_by_name(ranked_elo)
        rows: list[dict[str, object]] = []
        for index, (name, rating) in enumerate(ranked_elo[:limit], start=1):
            rows.append(
                {
                    "position": index,
                    "name": capwords(name),
                    **({"player_id": name} if include_player_id else {}),
                    "rank": labels[name],
                    "level": int(round(elo_total(rating))),
                    "offense_level": int(round(rating[0])),
                    "defense_level": int(round(rating[1])),
                }
            )
        return rows

    ratings = store.leaderboard_ratings(scope)
    if not ratings:
        return []

    ranked = ranked_players(ratings.items())
    labels = rank_labels_by_name(ranked)

    rows = []
    for index, (name, rating) in enumerate(ranked[:limit], start=1):
        rows.append(
            {
                "position": index,
                "name": capwords(name),
                **({"player_id": name} if include_player_id else {}),
                "rank": labels[name],
                "level": round(playerLevel(rating), 2),
                "offense_level": round(trueskill.expose(rating[0]), 2),
                "defense_level": round(trueskill.expose(rating[1]), 2),
                "offense_mu": round(rating[0].mu, 2),
                "offense_sigma": round(rating[0].sigma, 2),
                "defense_mu": round(rating[1].mu, 2),
                "defense_sigma": round(rating[1].sigma, 2),
            }
        )
    return rows
