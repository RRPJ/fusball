"""Helpers for append-only structured match history persistence."""

from __future__ import annotations

import shelve
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from uuid import uuid4

import trueskill

from services.domain_models import (
    EloRating,
    MatchPlayerPayload,
    MatchRecord,
    PlayerName,
    PlayerRating,
    RatingPayload,
    RatingSystem,
    TournamentFixtureRef,
    validate_rating_system,
)
from services.elo import (
    ELO_QUALIFYING_MATCHES,
    EloHistoryEntry,
    elo_match_counts,
    elo_total,
    replay_elo_from_records,
    replay_elo_history,
)
from services.match_service import calculate_rating_update

HISTORY_DB_NAME = "match_history"


def _rating_pair_dict(rating: PlayerRating) -> RatingPayload:
    return {
        "offense_mu": float(rating[0].mu),
        "offense_sigma": float(rating[0].sigma),
        "defense_mu": float(rating[1].mu),
        "defense_sigma": float(rating[1].sigma),
    }


def _history_key(timestamp_iso: str) -> str:
    # Timestamp prefix keeps natural sort order by time for basic scans.
    return f"{timestamp_iso}_{uuid4().hex[:8]}"


def append_match_history(
    db_dir: str | Path,
    team1: Sequence[PlayerName],
    team2: Sequence[PlayerName],
    winning_team: Sequence[PlayerName],
    score1: int,
    score2: int,
    before_ratings: Mapping[PlayerName, PlayerRating],
    after_ratings: Mapping[PlayerName, PlayerRating],
    source: str,
    actor_subject: str = "legacy:shared-credential",
    idempotency_key: str | None = None,
    tournament_fixture: TournamentFixtureRef | None = None,
) -> str:
    """Append one structured match history record and return its key."""
    path = Path(db_dir)
    timestamp_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    key = _history_key(timestamp_iso)

    ordered_players = [name for name in list(team1) + list(team2)]
    players_payload: list[MatchPlayerPayload] = []
    for name in ordered_players:
        players_payload.append(
            {
                "name": name,
                "before": _rating_pair_dict(before_ratings[name]),
                "after": _rating_pair_dict(after_ratings[name]),
            }
        )

    record: MatchRecord = {
        "id": key,
        "timestamp": timestamp_iso,
        "source": source,
        "team1": list(team1),
        "team2": list(team2),
        "winner": list(winning_team),
        "score1": int(score1),
        "score2": int(score2),
        "players": players_payload,
        "status": "active",
        "version": 1,
        "submitted_by": actor_subject,
    }
    if idempotency_key:
        record["idempotency_key"] = idempotency_key
    if tournament_fixture is not None:
        record["tournament_fixture"] = tournament_fixture

    with shelve.open(str(path / HISTORY_DB_NAME)) as history:
        history[key] = record

    return key


def _all_records(
    db_dir: str | Path,
    *,
    include_voided: bool = False,
) -> list[MatchRecord]:
    """Return all history records sorted by ISO timestamp key (ascending)."""
    path = Path(db_dir)
    if not any(path.glob(f"{HISTORY_DB_NAME}*")):
        return []
    with shelve.open(str(path / HISTORY_DB_NAME)) as history:
        records = [history[k] for k in sorted(history.keys())]
    if include_voided:
        return records
    return [record for record in records if record.get("status", "active") == "active"]


def _level_from_rating_dict(rating: dict) -> float:
    offense_level = float(rating.get("offense_mu", 25.0)) - 3.0 * float(
        rating.get("offense_sigma", 8.333)
    )
    defense_level = float(rating.get("defense_mu", 25.0)) - 3.0 * float(
        rating.get("defense_sigma", 8.333)
    )
    return (offense_level + defense_level) / 2


def _adjusted_share(wins: int, losses: int, draws: int = 0) -> float:
    total = wins + losses + draws
    if total <= 0:
        return 0.0
    return (wins + (0.5 * draws)) / total


def _format_player_summary(
    name: str, *, wins: int, losses: int, draws: int = 0
) -> dict[str, object]:
    matches = wins + losses + draws
    return {
        "player": name,
        "matches": matches,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "win_share": round(_adjusted_share(wins, losses, draws), 3),
    }


def _pair_lineup_context(
    record: Mapping[str, Any], player: str
) -> tuple[list[str], list[str], bool] | None:
    team1 = [name.lower() for name in record.get("team1", [])]
    team2 = [name.lower() for name in record.get("team2", [])]
    if player in team1:
        return team1, team2, True
    if player in team2:
        return team2, team1, False
    return None


def _display_team_order(team: Sequence[str]) -> list[str]:
    names = [name.title() for name in team]
    if len(names) == 2:
        return [names[1], names[0]]
    return names


def _build_recent_match(
    record: Mapping[str, Any],
    player: str,
    own_team: list[str],
    opp_team: list[str],
    on_team1: bool,
    delta: dict[str, int | float],
) -> dict:
    winner_team = [name.lower() for name in record.get("winner", [])]
    return {
        "timestamp": record.get("timestamp", ""),
        "won": player in winner_team,
        "team": _display_team_order(own_team),
        "opponents": _display_team_order(opp_team),
        "score_for": int(record.get("score1", 0) if on_team1 else record.get("score2", 0)),
        "score_against": int(record.get("score2", 0) if on_team1 else record.get("score1", 0)),
        "delta": delta,
    }


def _recent_matches_from_records(
    records: Sequence[Mapping[str, Any]], player: str, limit: int
) -> list[dict]:
    recent_matches: list[dict] = []
    for record in reversed(list(records)):
        lineup = _pair_lineup_context(record, player)
        if lineup is None:
            continue

        own_team, opp_team, on_team1 = lineup
        entries = {entry["name"].lower(): entry for entry in record.get("players", [])}
        entry = entries.get(player)
        if not entry:
            continue

        before = entry.get("before", {})
        after = entry.get("after", {})
        recent_matches.append(
            _build_recent_match(
                record,
                player,
                own_team,
                opp_team,
                on_team1,
                {
                    "offense": round(
                        float(after.get("offense_mu", 0.0)) - float(before.get("offense_mu", 0.0)),
                        2,
                    ),
                    "defense": round(
                        float(after.get("defense_mu", 0.0)) - float(before.get("defense_mu", 0.0)),
                        2,
                    ),
                },
            )
        )
        if len(recent_matches) >= limit:
            break

    return recent_matches


def _partner_and_opponent_summaries(
    records: Sequence[Mapping[str, Any]], player: str
) -> tuple[dict[str, object] | None, dict[str, object] | None]:
    partner_results: dict[str, dict[str, int]] = {}
    opponent_results: dict[str, dict[str, int]] = {}

    for record in records:
        lineup = _pair_lineup_context(record, player)
        if lineup is None:
            continue

        own_team, opp_team, _ = lineup
        winner_team = [name.lower() for name in record.get("winner", [])]
        won = player in winner_team

        for teammate in own_team:
            if teammate == player:
                continue
            bucket = partner_results.setdefault(teammate, {"wins": 0, "losses": 0, "draws": 0})
            if won:
                bucket["wins"] += 1
            elif any(name in winner_team for name in opp_team):
                bucket["losses"] += 1
            else:
                bucket["draws"] += 1

        for opponent in opp_team:
            bucket = opponent_results.setdefault(opponent, {"wins": 0, "losses": 0, "draws": 0})
            if won:
                bucket["wins"] += 1
            elif any(name in winner_team for name in opp_team):
                bucket["losses"] += 1
            else:
                bucket["draws"] += 1

    best_partner = None
    if partner_results:
        best_partner_name, best_partner_stats = max(
            partner_results.items(),
            key=lambda item: (
                _adjusted_share(item[1]["wins"], item[1]["losses"], item[1]["draws"]),
                item[1]["wins"] + item[1]["losses"] + item[1]["draws"],
                -item[1]["losses"],
            ),
        )
        best_partner = _format_player_summary(
            best_partner_name.title(),
            wins=best_partner_stats["wins"],
            losses=best_partner_stats["losses"],
            draws=best_partner_stats["draws"],
        )

    toughest_opponent = None
    if opponent_results:
        toughest_name, toughest_stats = max(
            opponent_results.items(),
            key=lambda item: (
                _adjusted_share(item[1]["losses"], item[1]["wins"], item[1]["draws"]),
                item[1]["wins"] + item[1]["losses"] + item[1]["draws"],
                -item[1]["wins"],
            ),
        )
        toughest_opponent = _format_player_summary(
            toughest_name.title(),
            wins=toughest_stats["losses"],
            losses=toughest_stats["wins"],
            draws=toughest_stats["draws"],
        )

    return best_partner, toughest_opponent


def _record_match_key(record: Mapping[str, Any]) -> tuple[object, ...]:
    record_id = record.get("id")
    if record_id:
        return ("id", str(record_id))
    return (
        "sig",
        str(record.get("timestamp", "")),
        tuple(str(name).lower() for name in record.get("team1", [])),
        tuple(str(name).lower() for name in record.get("team2", [])),
        int(record.get("score1", 0)),
        int(record.get("score2", 0)),
    )


def elo_leaderboard_from_records(
    records: Sequence[MatchRecord], scope: str
) -> tuple[dict[str, EloRating], dict[str, int]]:
    ratings, history = replay_elo_history(records)
    if scope != "all":
        ratings = replay_elo_from_records(records_in_scope(records, scope))
    return ratings, elo_match_counts(history)


def _scoped_elo_entries(
    all_records: Sequence[Mapping[str, Any]],
    scoped_records: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, EloRating], list[EloHistoryEntry], list[EloHistoryEntry]]:
    final_elo, all_history = replay_elo_history(all_records)
    active_scoped = [
        record for record in scoped_records if record.get("status", "active") == "active"
    ]
    scoped_entries: list[EloHistoryEntry] = []
    scoped_idx = 0
    for entry in all_history:
        if scoped_idx >= len(active_scoped):
            break
        if _record_match_key(entry.record) == _record_match_key(active_scoped[scoped_idx]):
            scoped_entries.append(entry)
            scoped_idx += 1
    return final_elo, scoped_entries, all_history


def _recent_elo_matches_from_entries(
    scoped_entries: Sequence[EloHistoryEntry],
    player: str,
    limit: int,
) -> list[dict]:
    recent_matches: list[dict] = []
    for entry in reversed(list(scoped_entries)):
        lineup = _pair_lineup_context(entry.record, player)
        if lineup is None or player not in entry.snapshots:
            continue

        own_team, opp_team, on_team1 = lineup
        snapshot = entry.snapshots[player]
        recent_matches.append(
            _build_recent_match(
                entry.record,
                player,
                own_team,
                opp_team,
                on_team1,
                {
                    "offense": int(round(snapshot.after[0] - snapshot.before[0])),
                    "defense": int(round(snapshot.after[1] - snapshot.before[1])),
                },
            )
        )
        if len(recent_matches) >= limit:
            break

    return recent_matches


def query_player_profile_from_records(
    all_records: Sequence[Mapping[str, Any]],
    scoped_records: Sequence[Mapping[str, Any]],
    player: str,
    *,
    recent_limit: int = 5,
    system: RatingSystem = "trueskill",
) -> dict[str, object]:
    validate_rating_system(system)
    player = player.lower()
    recent_limit = max(1, recent_limit)

    best_partner, toughest_opponent = _partner_and_opponent_summaries(scoped_records, player)

    trend: dict[str, int | float]
    if system == "elo":
        final_elo, scoped_entries, all_history = _scoped_elo_entries(all_records, scoped_records)
        stats = _elo_stats_from_entries(final_elo, scoped_entries)
        latest_matches = _recent_elo_matches_from_entries(scoped_entries, player, recent_limit)
        trend = {
            "offense": int(sum(int(match["delta"].get("offense", 0)) for match in latest_matches)),
            "defense": int(sum(int(match["delta"].get("defense", 0)) for match in latest_matches)),
        }
    else:
        stats = query_player_stats_from_records(all_records, scoped_records, system="trueskill")
        latest_matches = _recent_matches_from_records(scoped_records, player, recent_limit)
        trend = {
            "offense": round(
                sum(float(match["delta"].get("offense", 0.0)) for match in latest_matches), 2
            ),
            "defense": round(
                sum(float(match["delta"].get("defense", 0.0)) for match in latest_matches), 2
            ),
        }

    player_stats = stats.get(player)

    result: dict[str, object] = {
        "player": player,
        "summary": {
            "games": player_stats["games"] if player_stats else 0,
            "wins": player_stats["wins"] if player_stats else 0,
            "win_rate": player_stats["win_rate"] if player_stats else 0.0,
            "streak": player_stats["streak"] if player_stats else 0,
            "form_score": player_stats["form_score"] if player_stats else None,
            "recent_form_5": player_stats["recent_form_5"] if player_stats else "",
            "last_match": player_stats["last_match"] if player_stats else None,
        },
        "trend": trend,
        "best_partner": best_partner,
        "toughest_opponent": toughest_opponent,
        "recent_matches": latest_matches,
    }
    if system == "elo":
        count = elo_match_counts(all_history).get(player, 0)
        result.update(match_count=count, qualified=count >= ELO_QUALIFYING_MATCHES)
    return result


def calculate_form_score(recent_form_5: str) -> float | None:
    """Return the 5-slot neutral-fill Form score in [0.0, 1.0], or None for 0 matches."""
    window = recent_form_5[-5:]
    played = len(window)
    if played == 0:
        return None
    wins = sum(1 for ch in window if ch == "W")
    return round((wins + 0.5 * (5 - played)) / 5, 3)


def _aggregate_player_stats(
    scoped_records: Sequence[Mapping[str, Any]],
    latest_level_after: Mapping[str, float],
    scope_baseline_level: Mapping[str, float],
    *,
    round_whole_improved: bool,
) -> dict[str, dict]:
    player_matches: dict[str, list[dict]] = {}
    for record in scoped_records:
        winner_team = [n.lower() for n in record.get("winner", [])]
        all_names = [n.lower() for n in record.get("team1", []) + record.get("team2", [])]
        for name in all_names:
            player_matches.setdefault(name, []).append(
                {
                    "won": name in winner_team,
                    "timestamp": record.get("timestamp", ""),
                }
            )

    result: dict[str, dict] = {}
    for name, matches in player_matches.items():
        games = len(matches)
        wins = sum(1 for m in matches if m["won"])
        streak = 0
        for m in reversed(matches):
            if m["won"]:
                streak += 1
            else:
                break
        if round_whole_improved:
            improved: int | float = 0
            if scope_baseline_level and name in scope_baseline_level:
                improved = int(
                    round(latest_level_after.get(name, 0.0) - scope_baseline_level[name])
                )
        else:
            improved = 0.0
            if scope_baseline_level and name in scope_baseline_level:
                improved = round(latest_level_after.get(name, 0.0) - scope_baseline_level[name], 2)
        recent_form_5 = "".join("W" if m["won"] else "L" for m in matches[-5:])
        last_match = matches[-1]["timestamp"] if matches else None

        result[name] = {
            "games": games,
            "wins": wins,
            "win_rate": round(wins / games, 3) if games else 0.0,
            "streak": streak,
            "improved": improved,
            "form_score": calculate_form_score(recent_form_5),
            "recent_form_5": recent_form_5,
            "last_match": last_match,
        }
    return result


def _elo_stats_from_entries(
    final_elo: Mapping[str, EloRating],
    scoped_entries: Sequence[EloHistoryEntry],
) -> dict[str, dict]:
    latest_level_after = {name: elo_total(rating) for name, rating in final_elo.items()}
    scope_baseline_level: dict[str, float] = {}
    for entry in scoped_entries:
        for name, snapshot in entry.snapshots.items():
            if name not in scope_baseline_level:
                scope_baseline_level[name] = elo_total(snapshot.before)
    return _aggregate_player_stats(
        [entry.record for entry in scoped_entries],
        latest_level_after,
        scope_baseline_level,
        round_whole_improved=True,
    )


def query_player_stats_from_records(
    all_records: Sequence[Mapping[str, Any]],
    scoped_records: Sequence[Mapping[str, Any]],
    *,
    system: RatingSystem = "trueskill",
) -> dict[str, dict]:
    validate_rating_system(system)
    if system == "elo":
        final_elo, scoped_entries, _ = _scoped_elo_entries(all_records, scoped_records)
        return _elo_stats_from_entries(final_elo, scoped_entries)

    latest_level_after: dict[str, float] = {}
    scope_baseline_level: dict[str, float] = {}

    for record in all_records:
        all_names = [n.lower() for n in record.get("team1", []) + record.get("team2", [])]
        entries = {e["name"].lower(): e for e in record.get("players", [])}
        for name in all_names:
            entry = entries.get(name, {})
            latest_level_after[name] = _level_from_rating_dict(entry.get("after", {}))

    for record in scoped_records:
        entries = {e["name"].lower(): e for e in record.get("players", [])}
        for name, entry in entries.items():
            if name in scope_baseline_level:
                continue
            scope_baseline_level[name] = _level_from_rating_dict(entry.get("before", {}))

    return _aggregate_player_stats(
        scoped_records,
        latest_level_after,
        scope_baseline_level,
        round_whole_improved=False,
    )


def query_rating_snapshots_from_records(
    records: Sequence[Mapping[str, Any]], player: str, n: int = 10
) -> list[dict]:
    player = player.lower()
    snapshots = []
    for record in records:
        all_names = [nm.lower() for nm in record.get("team1", []) + record.get("team2", [])]
        if player not in all_names:
            continue
        entries = {e["name"].lower(): e for e in record.get("players", [])}
        entry = entries.get(player)
        if not entry:
            continue
        snapshots.append(
            {
                "timestamp": record.get("timestamp", ""),
                "won": player in [nm.lower() for nm in record.get("winner", [])],
                "before": entry.get("before", {}),
                "after": entry.get("after", {}),
            }
        )
    return snapshots[-n:]


def _parse_timestamp_utc(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _current_utc() -> datetime:
    return datetime.now(timezone.utc)


def _scope_window_utc(
    scope: str, now_utc: datetime | None = None
) -> tuple[datetime, datetime] | None:
    if scope == "all":
        return None

    now_utc = now_utc or _current_utc()
    local_now = now_utc.astimezone()

    if scope == "this_month":
        start_local = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif scope == "this_quarter":
        quarter_start_month = ((local_now.month - 1) // 3) * 3 + 1
        start_local = local_now.replace(
            month=quarter_start_month,
            day=1,
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
    elif scope == "this_week":
        start_local = (local_now - timedelta(days=local_now.weekday())).replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0,
        )
    else:
        raise ValueError(f"unsupported scope: {scope}")

    return start_local.astimezone(timezone.utc), now_utc


def match_counts_since(records: Iterable[MatchRecord], since: datetime) -> dict[str, int]:
    """Count the active matches each player appears in from `since` onwards."""
    counts: Counter[str] = Counter()
    for record in records:
        if record.get("status", "active") != "active":
            continue
        ts = _parse_timestamp_utc(record.get("timestamp", ""))
        if ts is None or ts < since:
            continue
        counts.update(name.lower() for name in (*record.get("team1", []), *record.get("team2", [])))
    return dict(counts)


def records_for_scope(
    db_dir: str | Path, scope: str, now_utc: datetime | None = None
) -> list[MatchRecord]:
    return records_in_scope(_all_records(db_dir), scope, now_utc)


def records_in_scope(
    records: Sequence[MatchRecord],
    scope: str,
    now_utc: datetime | None = None,
) -> list[MatchRecord]:
    """Filter already-loaded records using the shared local calendar windows."""
    window = _scope_window_utc(scope, now_utc)
    if window is None:
        return list(records)

    start_utc, end_utc = window
    filtered: list[MatchRecord] = []
    for record in records:
        ts = _parse_timestamp_utc(record.get("timestamp", ""))
        if ts is None:
            continue
        if start_utc <= ts <= end_utc:
            filtered.append(record)
    return filtered


def replay_ratings_and_snapshots_from_records(
    records: Sequence[MatchRecord],
    initial_ratings: Mapping[str, PlayerRating] | None = None,
) -> tuple[dict[str, PlayerRating], dict[str, list[MatchPlayerPayload]]]:
    """Replay ordered active records and yield final ratings plus per-match snapshots."""
    active_players: set[str] = set()
    for record in records:
        if record.get("status", "active") != "active":
            continue
        active_players.update(name.lower() for name in record.get("team1", []))
        active_players.update(name.lower() for name in record.get("team2", []))

    ratings = dict(initial_ratings or {})
    for name in sorted(active_players):
        ratings.setdefault(name, (trueskill.Rating(), trueskill.Rating()))

    snapshots_by_match_id: dict[str, list[MatchPlayerPayload]] = {}
    for record in records:
        if record.get("status", "active") != "active":
            continue
        team1 = [name.lower() for name in record.get("team1", [])]
        team2 = [name.lower() for name in record.get("team2", [])]
        if not team1 or not team2:
            continue
        ordered_players = team1 + team2
        if any(name not in ratings for name in ordered_players):
            continue

        before_ratings = {name: ratings[name] for name in ordered_players}
        score1 = int(record.get("score1", 0))
        score2 = int(record.get("score2", 0))
        updated = calculate_rating_update(ratings, team1, team2, score1, score2)
        for name in ordered_players:
            ratings[name] = updated[name]

        match_id = record.get("id")
        if match_id:
            snapshots_by_match_id[str(match_id)] = [
                {
                    "name": name,
                    "before": _rating_pair_dict(before_ratings[name]),
                    "after": _rating_pair_dict(ratings[name]),
                }
                for name in ordered_players
            ]

    return ratings, snapshots_by_match_id


def replay_ratings_from_records(
    records: Sequence[MatchRecord],
    initial_ratings: Mapping[str, PlayerRating] | None = None,
) -> dict[str, PlayerRating]:
    """Replay ordered match records from defaults or a supplied rating baseline."""
    ratings, _ = replay_ratings_and_snapshots_from_records(records, initial_ratings)
    return ratings


def replay_scope_ratings(
    db_dir: str | Path,
    scope: str,
    now_utc: datetime | None = None,
) -> dict[str, PlayerRating]:
    """Replay ratings from fresh defaults using only matches in the selected scope."""
    return replay_ratings_from_records(records_for_scope(db_dir, scope, now_utc))


def replay_scope_elo_ratings(
    db_dir: str | Path,
    scope: str,
    now_utc: datetime | None = None,
) -> dict[str, EloRating]:
    """Replay Elo ratings from 1500.0 using only active matches in the selected scope."""
    return replay_elo_from_records(records_for_scope(db_dir, scope, now_utc))


def query_h2h(db_dir: str | Path, p1: str, p2: str) -> dict:
    """Return head-to-head stats for two players playing on opposing teams."""
    p1, p2 = p1.lower(), p2.lower()
    p1_wins = p2_wins = draws = count = 0
    last_match: str | None = None

    for record in _all_records(db_dir):
        t1 = [n.lower() for n in record.get("team1", [])]
        t2 = [n.lower() for n in record.get("team2", [])]
        p1_t1 = p1 in t1
        p1_t2 = p1 in t2
        p2_t1 = p2 in t1
        p2_t2 = p2 in t2
        if not ((p1_t1 and p2_t2) or (p1_t2 and p2_t1)):
            continue

        count += 1
        last_match = record.get("timestamp")
        winner_team = [n.lower() for n in record.get("winner", [])]

        if p1_t1:
            p1_side, p2_side = t1, t2
        else:
            p1_side, p2_side = t2, t1

        if any(n in winner_team for n in p1_side):
            p1_wins += 1
        elif any(n in winner_team for n in p2_side):
            p2_wins += 1
        else:
            draws += 1

    return {
        "p1": p1,
        "p2": p2,
        "matches": count,
        "p1_wins": p1_wins,
        "p2_wins": p2_wins,
        "draws": draws,
        "last_match": last_match,
    }


def query_team_h2h_from_records(
    records: Sequence[Mapping[str, Any]], team1: Sequence[str], team2: Sequence[str]
) -> dict:
    team1_names = tuple(name.lower() for name in team1)
    team2_names = tuple(name.lower() for name in team2)
    team1_wins = team2_wins = draws = count = 0
    last_match: str | None = None

    for record in records:
        left = tuple(name.lower() for name in record.get("team1", []))
        right = tuple(name.lower() for name in record.get("team2", []))
        if left == team1_names and right == team2_names:
            own_side, opp_side = left, right
        elif left == team2_names and right == team1_names:
            own_side, opp_side = right, left
        else:
            continue

        count += 1
        last_match = record.get("timestamp")
        winner_team = [name.lower() for name in record.get("winner", [])]

        if any(name in winner_team for name in own_side):
            team1_wins += 1
        elif any(name in winner_team for name in opp_side):
            team2_wins += 1
        else:
            draws += 1

    return {
        "team1": _display_team_order(team1_names),
        "team2": _display_team_order(team2_names),
        "matches": count,
        "team1_wins": team1_wins,
        "team2_wins": team2_wins,
        "draws": draws,
        "last_match": last_match,
    }


def query_team_h2h(db_dir: str | Path, team1: Sequence[str], team2: Sequence[str]) -> dict:
    return query_team_h2h_from_records(_all_records(db_dir), team1, team2)


def query_player_stats(
    db_dir: str | Path,
    scope: str = "all",
    *,
    system: RatingSystem = "trueskill",
) -> dict[str, dict]:
    """Return aggregate stats per player and scope-aware improved delta."""
    if scope not in {"all", "this_quarter", "this_month", "this_week"}:
        raise ValueError(f"unsupported scope: {scope}")
    validate_rating_system(system)

    all_records = _all_records(db_dir)
    scoped_records = records_in_scope(all_records, scope)
    return query_player_stats_from_records(all_records, scoped_records, system=system)


def query_player_profile(
    db_dir: str | Path,
    player: str,
    *,
    scope: str = "all",
    recent_limit: int = 5,
    system: RatingSystem = "trueskill",
) -> dict[str, object]:
    if scope not in {"all", "this_quarter", "this_month", "this_week"}:
        raise ValueError(f"unsupported scope: {scope}")
    validate_rating_system(system)

    all_records = _all_records(db_dir)
    scoped_records = records_in_scope(all_records, scope)
    return query_player_profile_from_records(
        all_records, scoped_records, player, recent_limit=recent_limit, system=system
    )


def query_rating_snapshots(db_dir: str | Path, player: str, n: int = 10) -> list[dict]:
    """Return the last n rating snapshots for one player from history."""
    return query_rating_snapshots_from_records(_all_records(db_dir), player, n)
