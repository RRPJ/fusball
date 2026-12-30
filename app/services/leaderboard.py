"""Leaderboard row rendering shared by the phone API read routes and view."""

from __future__ import annotations

from string import capwords

import trueskill
from odds import playerLevel

from services.domain_models import RatingSystem, validate_rating_system
from services.elo import ELO_QUALIFYING_MATCHES, elo_total
from services.player_store import rank_labels_by_name, rank_labels_for_levels, ranked_players
from services.store_contracts import BaseWriteStore


def load_leaderboard(
    store: BaseWriteStore,
    limit: int = 50,
    scope: str = "all",
    *,
    include_player_id: bool = False,
    system: RatingSystem = "trueskill",
) -> list[dict[str, object]]:
    validate_rating_system(system)

    if system == "elo":
        elo_ratings = store.leaderboard_ratings(scope, system="elo")
        if not elo_ratings:
            return []

        stats = store.query_player_stats(scope="all", system="elo")
        ranked_elo = sorted(
            elo_ratings.items(),
            key=lambda kv: (-elo_total(kv[1]), kv[0]),
        )
        qualified = [
            (name, rating)
            for name, rating in ranked_elo
            if stats[name]["games"] >= ELO_QUALIFYING_MATCHES
        ]
        provisional = [
            (name, rating)
            for name, rating in ranked_elo
            if stats[name]["games"] < ELO_QUALIFYING_MATCHES
        ]
        labels = rank_labels_for_levels(
            [(name, round(elo_total(elo_rating))) for name, elo_rating in qualified]
        )
        rows: list[dict[str, object]] = []
        for index, (name, elo_rating) in enumerate((qualified + provisional)[:limit], start=1):
            is_qualified = name in labels
            rows.append(
                {
                    "position": index if is_qualified else None,
                    "name": capwords(name),
                    **({"player_id": name} if include_player_id else {}),
                    "rank": labels[name] if is_qualified else None,
                    "qualified": is_qualified,
                    "match_count": stats[name]["games"],
                    "level": int(round(elo_total(elo_rating))),
                    "offense_level": int(round(elo_rating[0])),
                    "defense_level": int(round(elo_rating[1])),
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
