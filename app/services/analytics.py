"""Pure public analytics and head-to-head aggregation over active match records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from string import capwords
from typing import Any, Mapping, NotRequired, Sequence, TypedDict

import trueskill
from odds import win_probability

from services.domain_models import (
    EloRating,
    MatchMode,
    RatingSystem,
    validate_match_mode,
    validate_rating_system,
    validate_scope,
)
from services.elo import (
    ELO_QUALIFYING_MATCHES,
    EloHistoryEntry,
    elo_expected_score,
    elo_match_counts,
    elo_total,
    replay_elo_history,
    team_elo_rating,
)
from services.match_history import _record_match_key

TOSS_UP_EPSILON = 1e-6
GIANT_KILLER_THRESHOLD = 0.40
MIN_PLAYER_RATE_MATCHES = 5
MIN_DUO_MATCHES = 3
MIN_RIVALRY_MATCHES = 3
NOTABLE_MATCH_LIMIT = 15
H2H_RECENT_LIMIT = 10
CANONICAL_SCORELINES = ("5-0", "5-1", "5-2", "5-3", "5-4")
DEFAULT_TRUESKILL_MU = 25.0
DEFAULT_TRUESKILL_SIGMA = 25.0 / 3.0


@dataclass(frozen=True)
class _PlayerMatchRatings:
    before_offense: float
    before_defense: float
    before_total: float
    after_offense: float
    after_defense: float
    after_total: float


@dataclass(frozen=True)
class _EnrichedMatch:
    timestamp: str
    dt: datetime | None
    mode: str  # "singles" | "doubles"
    team1: tuple[str, ...]  # internal [offense, defense]
    team2: tuple[str, ...]  # internal [offense, defense]
    winner_side: int  # 1, 2, or 0 for draw
    score1: int
    score2: int
    team1_win_prob: float
    player_ratings: dict[str, _PlayerMatchRatings]


def _parse_utc(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _rating_from_dict(
    payload: Mapping[str, Any] | None
) -> tuple[trueskill.Rating, trueskill.Rating]:
    if not isinstance(payload, Mapping):
        return (trueskill.Rating(), trueskill.Rating())
    off_mu = float(payload.get("offense_mu", DEFAULT_TRUESKILL_MU))
    off_sigma = float(payload.get("offense_sigma", DEFAULT_TRUESKILL_SIGMA))
    def_mu = float(payload.get("defense_mu", DEFAULT_TRUESKILL_MU))
    def_sigma = float(payload.get("defense_sigma", DEFAULT_TRUESKILL_SIGMA))
    return (
        trueskill.Rating(mu=off_mu, sigma=off_sigma),
        trueskill.Rating(mu=def_mu, sigma=def_sigma),
    )


def _exposed(rating: trueskill.Rating) -> float:
    return float(rating.mu - 3.0 * rating.sigma)


def _has_valid_lineups(record: Mapping[str, Any]) -> bool:
    raw_t1 = record.get("team1", [])
    raw_t2 = record.get("team2", [])
    if not isinstance(raw_t1, Sequence) or not isinstance(raw_t2, Sequence):
        return False
    return len(raw_t1) == len(raw_t2) and len(raw_t1) in {1, 2}


def _enrich_matches(
    all_records: Sequence[Mapping[str, Any]],
    scoped_records: Sequence[Mapping[str, Any]],
    *,
    system: RatingSystem,
    mode: MatchMode,
) -> tuple[list[_EnrichedMatch], dict[str, int]]:
    active_all = [
        r for r in all_records if r.get("status", "active") == "active" and _has_valid_lineups(r)
    ]
    active_scoped = [
        r for r in scoped_records if r.get("status", "active") == "active" and _has_valid_lineups(r)
    ]

    elo_entries_by_index: list[EloHistoryEntry] | None = None
    counts: dict[str, int] = {}
    if system == "elo":
        _, all_elo_history = replay_elo_history(active_all)
        counts = elo_match_counts(all_elo_history)
        matched_entries: list[EloHistoryEntry] = []
        scoped_idx = 0
        for entry in all_elo_history:
            if scoped_idx >= len(active_scoped):
                break
            if _record_match_key(entry.record) == _record_match_key(active_scoped[scoped_idx]):
                matched_entries.append(entry)
                scoped_idx += 1
        elo_entries_by_index = matched_entries

    enriched: list[_EnrichedMatch] = []
    source_items = (
        [(entry.record, entry) for entry in elo_entries_by_index]
        if elo_entries_by_index is not None
        else [(record, None) for record in active_scoped]
    )

    for record, elo_entry in source_items:
        raw_t1 = record.get("team1", [])
        raw_t2 = record.get("team2", [])
        if not isinstance(raw_t1, Sequence) or not isinstance(raw_t2, Sequence):
            continue
        team1 = tuple(str(name).lower() for name in raw_t1)
        team2 = tuple(str(name).lower() for name in raw_t2)
        if len(team1) != len(team2) or len(team1) not in {1, 2}:
            continue
        match_mode = "singles" if len(team1) == 1 else "doubles"
        if mode != "all" and match_mode != mode:
            continue

        score1 = int(record.get("score1", 0))
        score2 = int(record.get("score2", 0))
        if score1 > score2:
            winner_side = 1
        elif score2 > score1:
            winner_side = 2
        else:
            winner_side = 0

        participants = team1 + team2
        player_ratings: dict[str, _PlayerMatchRatings] = {}

        if system == "elo" and elo_entry is not None:
            before_elo: dict[str, EloRating] = {
                name: elo_entry.snapshots[name].before
                for name in participants
                if name in elo_entry.snapshots
            }
            if len(before_elo) == len(participants):
                r1 = team_elo_rating(before_elo, team1)
                r2 = team_elo_rating(before_elo, team2)
                team1_prob = elo_expected_score(r1, r2)
            else:
                team1_prob = 0.5
            for name in participants:
                snap = elo_entry.snapshots.get(name)
                if snap is None:
                    continue
                b_off, b_def = snap.before
                a_off, a_def = snap.after
                player_ratings[name] = _PlayerMatchRatings(
                    before_offense=b_off,
                    before_defense=b_def,
                    before_total=elo_total(snap.before),
                    after_offense=a_off,
                    after_defense=a_def,
                    after_total=elo_total(snap.after),
                )
        else:
            entries = {
                str(e.get("name", "")).lower(): e
                for e in (record.get("players") or [])
                if isinstance(e, Mapping)
            }
            before_ts: dict[str, tuple[trueskill.Rating, trueskill.Rating]] = {}
            for name in participants:
                player_entry = entries.get(name)
                before_pair = _rating_from_dict(
                    player_entry.get("before") if player_entry else None
                )
                after_pair = _rating_from_dict(player_entry.get("after") if player_entry else None)
                before_ts[name] = before_pair
                b_off, b_def = _exposed(before_pair[0]), _exposed(before_pair[1])
                a_off, a_def = _exposed(after_pair[0]), _exposed(after_pair[1])
                player_ratings[name] = _PlayerMatchRatings(
                    before_offense=b_off,
                    before_defense=b_def,
                    before_total=(b_off + b_def) / 2.0,
                    after_offense=a_off,
                    after_defense=a_def,
                    after_total=(a_off + a_def) / 2.0,
                )
            team1_prob = float(
                win_probability(
                    [before_ts[n] for n in team1],
                    [before_ts[n] for n in team2],
                )
            )

        ts_str = str(record.get("timestamp", ""))
        enriched.append(
            _EnrichedMatch(
                timestamp=ts_str,
                dt=_parse_utc(ts_str),
                mode=match_mode,
                team1=team1,
                team2=team2,
                winner_side=winner_side,
                score1=score1,
                score2=score2,
                team1_win_prob=team1_prob,
                player_ratings=player_ratings,
            )
        )

    return enriched, counts


def _volume_granularity(scope: str) -> str:
    if scope in {"this_week", "this_month"}:
        return "day"
    if scope == "this_quarter":
        return "week"
    return "month"


def _bucket_key_and_label(dt: datetime, granularity: str) -> tuple[str, str]:
    if granularity == "day":
        key = dt.strftime("%Y-%m-%d")
        label = dt.strftime("%b %d").replace(" 0", " ")
        return key, label
    if granularity == "week":
        monday = dt - timedelta(days=dt.weekday())
        key = monday.strftime("%Y-%m-%d")
        label = f"Wk {monday.strftime('%b %d').replace(' 0', ' ')}"
        return key, label
    key = dt.strftime("%Y-%m")
    label = dt.strftime("%b '%y")
    return key, label


@dataclass
class _VolumeBucket:
    key: str
    label: str
    total: int = 0
    singles: int = 0
    doubles: int = 0


def _build_volume(matches: Sequence[_EnrichedMatch], scope: str) -> dict[str, object]:
    granularity = _volume_granularity(scope)
    buckets: dict[str, _VolumeBucket] = {}
    for match in matches:
        if match.dt is None:
            continue
        key, label = _bucket_key_and_label(match.dt, granularity)
        bucket = buckets.setdefault(key, _VolumeBucket(key=key, label=label))
        bucket.total += 1
        if match.mode == "singles":
            bucket.singles += 1
        else:
            bucket.doubles += 1
    ordered = [
        {
            "key": buckets[key].key,
            "label": buckets[key].label,
            "total": buckets[key].total,
            "singles": buckets[key].singles,
            "doubles": buckets[key].doubles,
        }
        for key in sorted(buckets)
    ]
    return {"granularity": granularity, "buckets": ordered}


def _build_scorelines(matches: Sequence[_EnrichedMatch]) -> list[dict[str, object]]:
    counts: dict[str, int] = {score: 0 for score in CANONICAL_SCORELINES}
    other = 0
    total = len(matches)
    for match in matches:
        high = max(match.score1, match.score2)
        low = min(match.score1, match.score2)
        key = f"{high}-{low}"
        if key in counts:
            counts[key] += 1
        else:
            other += 1
    items = [
        {
            "scoreline": score,
            "count": counts[score],
            "pct": round(counts[score] / total, 4) if total else 0.0,
        }
        for score in CANONICAL_SCORELINES
    ]
    if other:
        items.append(
            {
                "scoreline": "Other",
                "count": other,
                "pct": round(other / total, 4) if total else 0.0,
            }
        )
    return items


def _build_overview(matches: Sequence[_EnrichedMatch]) -> dict[str, object]:
    total = len(matches)
    active_players: set[str] = set()
    singles = 0
    doubles = 0
    shutouts = 0
    thrillers = 0
    margin_sum = 0
    predicted = 0
    correct = 0
    toss_ups = 0

    for match in matches:
        active_players.update(match.team1)
        active_players.update(match.team2)
        if match.mode == "singles":
            singles += 1
        else:
            doubles += 1
        high = max(match.score1, match.score2)
        low = min(match.score1, match.score2)
        margin_sum += high - low
        if high == 5 and low == 0:
            shutouts += 1
        if high == 5 and low == 4:
            thrillers += 1
        if match.winner_side in (1, 2):
            if abs(match.team1_win_prob - 0.5) <= TOSS_UP_EPSILON:
                toss_ups += 1
            else:
                predicted += 1
                favorite_side = 1 if match.team1_win_prob > 0.5 else 2
                if favorite_side == match.winner_side:
                    correct += 1

    return {
        "total_matches": total,
        "active_players": len(active_players),
        "singles_matches": singles,
        "doubles_matches": doubles,
        "singles_pct": round(singles / total, 4) if total else 0.0,
        "doubles_pct": round(doubles / total, 4) if total else 0.0,
        "shutouts": {
            "count": shutouts,
            "pct": round(shutouts / total, 4) if total else 0.0,
        },
        "thrillers": {
            "count": thrillers,
            "pct": round(thrillers / total, 4) if total else 0.0,
        },
        "avg_goal_margin": round(margin_sum / total, 2) if total else 0.0,
        "prediction_accuracy": {
            "accuracy": round(correct / predicted, 4) if predicted else None,
            "correct": correct,
            "predicted_matches": predicted,
            "toss_ups": toss_ups,
        },
    }


def _format_rating(value: float, system: RatingSystem) -> int | float:
    if system == "elo":
        return int(round(value))
    return round(value, 2)


def _display_name(player_id: str) -> str:
    return capwords(player_id)


def _display_team(team: Sequence[str]) -> list[str]:
    """Convert internal [offense, defense] order into human-facing Defense + Offense order."""
    names = [_display_name(name) for name in team]
    if len(names) == 2:
        return [names[1], names[0]]
    return names


def _winner_prob(match: _EnrichedMatch) -> float:
    if match.winner_side == 1:
        return match.team1_win_prob
    if match.winner_side == 2:
        return 1.0 - match.team1_win_prob
    return 0.5


def _split_summary(wins: int, losses: int) -> dict[str, object]:
    games = wins + losses
    return {
        "games": games,
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / games, 3) if games else 0.0,
    }


@dataclass
class _PlayerBreakdownStats:
    games: int = 0
    wins: int = 0
    losses: int = 0
    draws: int = 0
    gf: int = 0
    ga: int = 0
    singles_w: int = 0
    singles_l: int = 0
    doubles_w: int = 0
    doubles_l: int = 0
    off_w: int = 0
    off_l: int = 0
    def_w: int = 0
    def_l: int = 0
    shutouts_won: int = 0
    shutouts_suffered: int = 0
    clutch_wins: int = 0
    clutch_losses: int = 0
    first_before_total: float | None = None
    last_after_total: float | None = None
    peak_total: float | None = None
    peak_timestamp: str | None = None


class _PlayerBreakdownRow(TypedDict):
    player_id: str
    name: str
    games: int
    wins: int
    losses: int
    draws: int
    win_rate: float
    goals_for: int
    goals_against: int
    avg_goal_diff: float
    singles: dict[str, object]
    doubles: dict[str, object]
    doubles_offense: dict[str, object]
    doubles_defense: dict[str, object]
    shutouts_won: int
    shutouts_suffered: int
    clutch_wins: int
    clutch_losses: int
    peak_rating: int | float | None
    peak_timestamp: str | None
    current_rating: int | float | None
    net_change: int | float
    match_count: NotRequired[int]
    qualified: NotRequired[bool]


def _build_trajectories_and_breakdown(
    matches: Sequence[_EnrichedMatch],
    *,
    system: RatingSystem,
) -> tuple[dict[str, object], list[_PlayerBreakdownRow]]:
    series: dict[str, list[dict[str, object]]] = {}
    stats: dict[str, _PlayerBreakdownStats] = {}

    for match in matches:
        for side_index, team in ((1, match.team1), (2, match.team2)):
            won = match.winner_side == side_index
            lost = match.winner_side in (1, 2) and match.winner_side != side_index
            gf = match.score1 if side_index == 1 else match.score2
            ga = match.score2 if side_index == 1 else match.score1
            is_shutout_win = won and gf == 5 and ga == 0
            is_shutout_loss = lost and gf == 0 and ga == 5
            is_clutch_win = won and gf == 5 and ga == 4
            is_clutch_loss = lost and gf == 4 and ga == 5

            for slot_index, player_id in enumerate(team):
                bucket = stats.setdefault(player_id, _PlayerBreakdownStats())
                bucket.games += 1
                if won:
                    bucket.wins += 1
                elif lost:
                    bucket.losses += 1
                else:
                    bucket.draws += 1
                bucket.gf += gf
                bucket.ga += ga

                if match.mode == "singles":
                    if won:
                        bucket.singles_w += 1
                    elif lost:
                        bucket.singles_l += 1
                else:
                    if won:
                        bucket.doubles_w += 1
                    elif lost:
                        bucket.doubles_l += 1
                    # Internal doubles order is [offense, defense].
                    if slot_index == 0:
                        if won:
                            bucket.off_w += 1
                        elif lost:
                            bucket.off_l += 1
                    else:
                        if won:
                            bucket.def_w += 1
                        elif lost:
                            bucket.def_l += 1

                if is_shutout_win:
                    bucket.shutouts_won += 1
                if is_shutout_loss:
                    bucket.shutouts_suffered += 1
                if is_clutch_win:
                    bucket.clutch_wins += 1
                if is_clutch_loss:
                    bucket.clutch_losses += 1

                ratings = match.player_ratings.get(player_id)
                if ratings is not None:
                    if bucket.first_before_total is None:
                        bucket.first_before_total = ratings.before_total
                    bucket.last_after_total = ratings.after_total
                    if bucket.peak_total is None or ratings.after_total > bucket.peak_total:
                        bucket.peak_total = ratings.after_total
                        bucket.peak_timestamp = match.timestamp

                    series.setdefault(player_id, []).append(
                        {
                            "timestamp": match.timestamp,
                            "total": _format_rating(ratings.after_total, system),
                            "offense": _format_rating(ratings.after_offense, system),
                            "defense": _format_rating(ratings.after_defense, system),
                            "won": won,
                            "score": f"{gf}-{ga}",
                            "mode": match.mode,
                        }
                    )

    breakdown: list[_PlayerBreakdownRow] = []
    for player_id, bucket in stats.items():
        games = bucket.games
        wins = bucket.wins
        losses = bucket.losses
        draws = bucket.draws
        gf = bucket.gf
        ga = bucket.ga
        first_before = bucket.first_before_total
        last_after = bucket.last_after_total
        peak_total = bucket.peak_total
        net_raw = (
            last_after - first_before
            if first_before is not None and last_after is not None
            else 0.0
        )
        breakdown.append(
            {
                "player_id": player_id,
                "name": _display_name(player_id),
                "games": games,
                "wins": wins,
                "losses": losses,
                "draws": draws,
                "win_rate": round(wins / games, 3) if games else 0.0,
                "goals_for": gf,
                "goals_against": ga,
                "avg_goal_diff": round((gf - ga) / games, 2) if games else 0.0,
                "singles": _split_summary(bucket.singles_w, bucket.singles_l),
                "doubles": _split_summary(bucket.doubles_w, bucket.doubles_l),
                "doubles_offense": _split_summary(bucket.off_w, bucket.off_l),
                "doubles_defense": _split_summary(bucket.def_w, bucket.def_l),
                "shutouts_won": bucket.shutouts_won,
                "shutouts_suffered": bucket.shutouts_suffered,
                "clutch_wins": bucket.clutch_wins,
                "clutch_losses": bucket.clutch_losses,
                "peak_rating": (
                    _format_rating(peak_total, system) if peak_total is not None else None
                ),
                "peak_timestamp": bucket.peak_timestamp,
                "current_rating": (
                    _format_rating(last_after, system) if last_after is not None else None
                ),
                "net_change": _format_rating(net_raw, system),
            }
        )

    breakdown.sort(
        key=lambda row: (
            -(float(row["current_rating"]) if row["current_rating"] is not None else -1e9),
            -row["games"],
            row["player_id"],
        )
    )
    players_meta = [
        {
            "player_id": row["player_id"],
            "name": row["name"],
            "games": row["games"],
            "current_rating": row["current_rating"],
        }
        for row in breakdown
    ]
    default_players = [row["player_id"] for row in breakdown[:4]]
    trajectories = {
        "players": players_meta,
        "default_players": default_players,
        "series": series,
    }
    return trajectories, breakdown


@dataclass
class _DuoStats:
    matches: int = 0
    wins: int = 0
    losses: int = 0
    draws: int = 0
    expected_sum: float = 0.0
    gf: int = 0
    ga: int = 0


@dataclass(frozen=True)
class _DuoCandidate:
    players: tuple[str, str]
    matches: int
    wins: int
    raw_win_rate: float
    raw_synergy: float
    payload: dict[str, object]


def _build_duos(
    matches: Sequence[_EnrichedMatch],
    *,
    mode: MatchMode,
) -> dict[str, object]:
    if mode == "singles":
        return {
            "available": False,
            "min_matches": MIN_DUO_MATCHES,
            "note": "Doubles duos are unavailable when filtering to singles matches only.",
            "best_win_rate": [],
            "most_played": [],
            "best_synergy": [],
        }

    pair_stats: dict[tuple[str, str], _DuoStats] = {}
    for match in matches:
        if match.mode != "doubles":
            continue
        for side_index, team in ((1, match.team1), (2, match.team2)):
            sorted_team = sorted(team)
            if len(sorted_team) != 2:
                continue
            pair = (sorted_team[0], sorted_team[1])
            bucket = pair_stats.setdefault(pair, _DuoStats())
            bucket.matches += 1
            if match.winner_side == side_index:
                bucket.wins += 1
            elif match.winner_side in (1, 2):
                bucket.losses += 1
            else:
                bucket.draws += 1
            expected = match.team1_win_prob if side_index == 1 else (1.0 - match.team1_win_prob)
            bucket.expected_sum += expected
            gf = match.score1 if side_index == 1 else match.score2
            ga = match.score2 if side_index == 1 else match.score1
            bucket.gf += gf
            bucket.ga += ga

    qualifying: list[_DuoCandidate] = []
    for pair, bucket in pair_stats.items():
        count = bucket.matches
        if count < MIN_DUO_MATCHES:
            continue
        wins = bucket.wins
        losses = bucket.losses
        draws = bucket.draws
        win_rate = wins / count
        avg_expected = bucket.expected_sum / count
        synergy = win_rate - avg_expected
        gd = bucket.gf - bucket.ga
        qualifying.append(
            _DuoCandidate(
                players=pair,
                matches=count,
                wins=wins,
                raw_win_rate=win_rate,
                raw_synergy=synergy,
                payload={
                    "players": [pair[0], pair[1]],
                    "names": [_display_name(pair[0]), _display_name(pair[1])],
                    "matches": count,
                    "wins": wins,
                    "losses": losses,
                    "draws": draws,
                    "win_rate": round(win_rate, 4),
                    "avg_expected_win_prob": round(avg_expected, 4),
                    "synergy": round(synergy, 4),
                    "goal_diff": gd,
                    "avg_goal_diff": round(gd / count, 2),
                },
            )
        )

    best_win_rate = sorted(
        qualifying,
        key=lambda r: (-r.raw_win_rate, -r.matches, -r.wins, r.players),
    )
    most_played = sorted(
        qualifying,
        key=lambda r: (-r.matches, -r.raw_win_rate, -r.wins, r.players),
    )
    best_synergy = sorted(
        qualifying,
        key=lambda r: (-r.raw_synergy, -r.matches, -r.raw_win_rate, r.players),
    )

    return {
        "available": True,
        "min_matches": MIN_DUO_MATCHES,
        "note": None,
        "best_win_rate": [c.payload for c in best_win_rate[:5]],
        "most_played": [c.payload for c in most_played[:5]],
        "best_synergy": [c.payload for c in best_synergy[:5]],
    }


@dataclass(frozen=True)
class _RivalryCandidate:
    pair: tuple[str, str]
    matches: int
    raw_closeness: float
    raw_dominance: float
    payload: dict[str, object]


def _build_rivalries(matches: Sequence[_EnrichedMatch]) -> dict[str, object]:
    pair_stats: dict[tuple[str, str], dict[str, int]] = {}
    for match in matches:
        for p1 in match.team1:
            for p2 in match.team2:
                if p1 == p2:
                    continue
                if p1 < p2:
                    pair = (p1, p2)
                    p1_side = 1
                else:
                    pair = (p2, p1)
                    p1_side = 2
                bucket = pair_stats.setdefault(
                    pair, {"matches": 0, "p1_wins": 0, "p2_wins": 0, "draws": 0}
                )
                bucket["matches"] += 1
                if match.winner_side == p1_side:
                    bucket["p1_wins"] += 1
                elif match.winner_side in (1, 2):
                    bucket["p2_wins"] += 1
                else:
                    bucket["draws"] += 1

    qualifying: list[_RivalryCandidate] = []
    for (p1, p2), bucket in pair_stats.items():
        count = bucket["matches"]
        if count < MIN_RIVALRY_MATCHES:
            continue
        p1_wins = bucket["p1_wins"]
        p2_wins = bucket["p2_wins"]
        draws = bucket["draws"]
        closeness = abs(p1_wins - p2_wins) / count
        dominance = max(p1_wins, p2_wins) / count
        if p1_wins > p2_wins:
            leader: str | None = _display_name(p1)
            leader_wins, trailer_wins = p1_wins, p2_wins
        elif p2_wins > p1_wins:
            leader = _display_name(p2)
            leader_wins, trailer_wins = p2_wins, p1_wins
        else:
            leader = None
            leader_wins, trailer_wins = p1_wins, p2_wins

        qualifying.append(
            _RivalryCandidate(
                pair=(p1, p2),
                matches=count,
                raw_closeness=closeness,
                raw_dominance=dominance,
                payload={
                    "p1": p1,
                    "p2": p2,
                    "p1_name": _display_name(p1),
                    "p2_name": _display_name(p2),
                    "matches": count,
                    "p1_wins": p1_wins,
                    "p2_wins": p2_wins,
                    "draws": draws,
                    "leader": leader,
                    "leader_wins": leader_wins,
                    "trailer_wins": trailer_wins,
                    "dominance": round(dominance, 4),
                    "closeness": round(closeness, 4),
                },
            )
        )

    most_played = sorted(
        qualifying,
        key=lambda r: (-r.matches, r.raw_closeness, r.pair),
    )
    closest = sorted(
        qualifying,
        key=lambda r: (r.raw_closeness, -r.matches, r.pair),
    )
    most_lopsided = sorted(
        qualifying,
        key=lambda r: (-r.raw_dominance, -r.matches, r.pair),
    )

    return {
        "min_matches": MIN_RIVALRY_MATCHES,
        "most_played": [c.payload for c in most_played[:5]],
        "closest": [c.payload for c in closest[:5]],
        "most_lopsided": [c.payload for c in most_lopsided[:5]],
    }


def _serialize_notable_match(
    match: _EnrichedMatch,
    *,
    system: RatingSystem,
) -> tuple[dict[str, object], float]:
    deltas: list[dict[str, object]] = []
    max_raw_swing = 0.0
    for player_id in match.team1 + match.team2:
        pr = match.player_ratings.get(player_id)
        if pr is None:
            continue
        raw_total = pr.after_total - pr.before_total
        raw_off = pr.after_offense - pr.before_offense
        raw_def = pr.after_defense - pr.before_defense
        max_raw_swing = max(max_raw_swing, abs(raw_total))
        deltas.append(
            {
                "player_id": player_id,
                "name": _display_name(player_id),
                "total": _format_rating(raw_total, system),
                "offense": _format_rating(raw_off, system),
                "defense": _format_rating(raw_def, system),
            }
        )

    payload: dict[str, object] = {
        "timestamp": match.timestamp,
        "mode": match.mode,
        "team1": _display_team(match.team1),
        "team2": _display_team(match.team2),
        "score1": match.score1,
        "score2": match.score2,
        "winner_side": match.winner_side,
        "team1_win_prob": round(match.team1_win_prob, 4),
        "winner_win_prob": round(_winner_prob(match), 4),
        "max_swing": _format_rating(max_raw_swing, system),
        "deltas": deltas,
    }
    return payload, max_raw_swing


def _build_notable_matches(
    matches: Sequence[_EnrichedMatch],
    *,
    system: RatingSystem,
) -> dict[str, list[dict[str, object]]]:
    serialized: list[tuple[_EnrichedMatch, dict[str, object], float]] = []
    for match in matches:
        item, max_swing = _serialize_notable_match(match, system=system)
        serialized.append((match, item, max_swing))

    latest = [item for _, item, _ in reversed(serialized)][:NOTABLE_MATCH_LIMIT]

    upset_candidates = [
        (m, item)
        for m, item, _ in serialized
        if m.winner_side in (1, 2) and _winner_prob(m) < (0.5 - TOSS_UP_EPSILON)
    ]
    upset_candidates.sort(
        key=lambda pair: (
            _winner_prob(pair[0]),
            -abs(pair[0].score1 - pair[0].score2),
            pair[0].timestamp,
        )
    )
    upsets = [item for _, item in upset_candidates[:NOTABLE_MATCH_LIMIT]]

    swing_candidates = sorted(
        serialized,
        key=lambda entry: (-entry[2], entry[0].timestamp),
    )
    swings = [item for _, item, _ in swing_candidates[:NOTABLE_MATCH_LIMIT]]

    thrillers = [
        item
        for m, item, _ in reversed(serialized)
        if max(m.score1, m.score2) == 5 and min(m.score1, m.score2) == 4
    ][:NOTABLE_MATCH_LIMIT]

    shutouts = [
        item
        for m, item, _ in reversed(serialized)
        if max(m.score1, m.score2) == 5 and min(m.score1, m.score2) == 0
    ][:NOTABLE_MATCH_LIMIT]

    return {
        "latest": latest,
        "upsets": upsets,
        "swings": swings,
        "thrillers": thrillers,
        "shutouts": shutouts,
    }


def _build_hall_of_records(
    matches: Sequence[_EnrichedMatch],
    breakdown: Sequence[_PlayerBreakdownRow],
    *,
    system: RatingSystem,
) -> dict[str, dict[str, object] | None]:
    by_id = {row["player_id"]: row for row in breakdown}

    # Track per-player longest win streak, giant killer wins, biggest single-match rating gain,
    # unrounded peak, and unrounded net riser across matches.
    current_streak: dict[str, int] = {}
    longest_streak: dict[str, int] = {}
    giant_killer_counts: dict[str, int] = {}
    giant_killer_prob_sum: dict[str, float] = {}
    first_before: dict[str, float] = {}
    last_after: dict[str, float] = {}
    peak_raw: dict[str, tuple[float, str]] = {}

    best_single_gain: tuple[float, str, str, str] | None = (
        None  # (raw_delta, player_id, timestamp, score)
    )
    best_upset_match: tuple[float, int, _EnrichedMatch] | None = None

    for match in matches:
        if match.winner_side in (1, 2):
            w_prob = _winner_prob(match)
            if w_prob < (0.5 - TOSS_UP_EPSILON):
                margin = abs(match.score1 - match.score2)
                candidate = (w_prob, -margin, match)
                if best_upset_match is None or (candidate[0], candidate[1], match.timestamp) < (
                    best_upset_match[0],
                    best_upset_match[1],
                    best_upset_match[2].timestamp,
                ):
                    best_upset_match = candidate

        for side_index, team in ((1, match.team1), (2, match.team2)):
            won = match.winner_side == side_index
            side_prob = match.team1_win_prob if side_index == 1 else (1.0 - match.team1_win_prob)
            gf = match.score1 if side_index == 1 else match.score2
            ga = match.score2 if side_index == 1 else match.score1

            for player_id in team:
                if won:
                    current_streak[player_id] = current_streak.get(player_id, 0) + 1
                    longest_streak[player_id] = max(
                        longest_streak.get(player_id, 0), current_streak[player_id]
                    )
                    if side_prob < GIANT_KILLER_THRESHOLD:
                        giant_killer_counts[player_id] = giant_killer_counts.get(player_id, 0) + 1
                        giant_killer_prob_sum[player_id] = (
                            giant_killer_prob_sum.get(player_id, 0.0) + side_prob
                        )
                else:
                    current_streak[player_id] = 0

                pr = match.player_ratings.get(player_id)
                if pr is not None:
                    if player_id not in first_before:
                        first_before[player_id] = pr.before_total
                    last_after[player_id] = pr.after_total
                    if player_id not in peak_raw or pr.after_total > peak_raw[player_id][0]:
                        peak_raw[player_id] = (pr.after_total, match.timestamp)
                    gain = pr.after_total - pr.before_total
                    if gain > 0:
                        if best_single_gain is None or (
                            -gain,
                            match.timestamp,
                            player_id,
                        ) < (
                            -best_single_gain[0],
                            best_single_gain[2],
                            best_single_gain[1],
                        ):
                            best_single_gain = (gain, player_id, match.timestamp, f"{gf}-{ga}")

    def _player_award(
        player_id: str,
        value: object,
        *,
        extra: dict[str, object] | None = None,
    ) -> dict[str, object]:
        row = by_id[player_id]
        award: dict[str, object] = {
            "player_id": player_id,
            "name": row["name"],
            "value": value,
            "games": row["games"],
            "wins": row["wins"],
            "losses": row["losses"],
        }
        if extra:
            award.update(extra)
        return award

    # 1. Longest Win Streak
    streak_award = None
    streak_candidates = [(pid, s) for pid, s in longest_streak.items() if s > 0]
    if streak_candidates:
        best_pid, best_val = min(
            streak_candidates,
            key=lambda item: (
                -item[1],
                -int(by_id[item[0]]["wins"]),
                -int(by_id[item[0]]["games"]),
                item[0],
            ),
        )
        streak_award = _player_award(best_pid, best_val)

    # 2. Biggest Single-Match Upset
    upset_award = None
    if best_upset_match is not None:
        w_prob, _, upset_match = best_upset_match
        winner_team = _display_team(
            upset_match.team1 if upset_match.winner_side == 1 else upset_match.team2
        )
        loser_team = _display_team(
            upset_match.team2 if upset_match.winner_side == 1 else upset_match.team1
        )
        w_score = upset_match.score1 if upset_match.winner_side == 1 else upset_match.score2
        l_score = upset_match.score2 if upset_match.winner_side == 1 else upset_match.score1
        upset_award = {
            "winner_team": winner_team,
            "loser_team": loser_team,
            "score": f"{w_score}-{l_score}",
            "win_prob": round(w_prob, 4),
            "timestamp": upset_match.timestamp,
            "mode": upset_match.mode,
        }

    # 3. Giant Killer (most wins with pre-match win prob < 40%)
    giant_killer_award = None
    if giant_killer_counts:
        gk_pid = min(
            giant_killer_counts,
            key=lambda pid: (
                -giant_killer_counts[pid],
                giant_killer_prob_sum[pid] / giant_killer_counts[pid],
                -int(by_id[pid]["games"]),
                pid,
            ),
        )
        giant_killer_award = _player_award(
            gk_pid,
            giant_killer_counts[gk_pid],
            extra={
                "avg_win_prob": round(
                    giant_killer_prob_sum[gk_pid] / giant_killer_counts[gk_pid], 4
                )
            },
        )

    # 4. Biggest Single-Match Rating Gain
    gain_award = None
    if best_single_gain is not None:
        raw_gain, pid, ts, score = best_single_gain
        gain_award = _player_award(
            pid,
            _format_rating(raw_gain, system),
            extra={"timestamp": ts, "score": score},
        )

    # 5. Shutout King
    shutout_award = None
    shutout_candidates = [row for row in breakdown if int(row["shutouts_won"]) > 0]
    if shutout_candidates:
        best = min(
            shutout_candidates,
            key=lambda r: (
                -int(r["shutouts_won"]),
                -float(r["win_rate"]),
                -int(r["games"]),
                str(r["player_id"]),
            ),
        )
        shutout_award = _player_award(str(best["player_id"]), int(best["shutouts_won"]))

    # 6. Clutch Player (min 5 thrillers)
    clutch_award = None
    clutch_candidates = [
        row
        for row in breakdown
        if (int(row["clutch_wins"]) + int(row["clutch_losses"])) >= MIN_PLAYER_RATE_MATCHES
    ]
    if clutch_candidates:
        best = min(
            clutch_candidates,
            key=lambda r: (
                -(int(r["clutch_wins"]) / (int(r["clutch_wins"]) + int(r["clutch_losses"]))),
                -(int(r["clutch_wins"]) + int(r["clutch_losses"])),
                -int(r["clutch_wins"]),
                str(r["player_id"]),
            ),
        )
        c_wins = int(best["clutch_wins"])
        c_losses = int(best["clutch_losses"])
        c_total = c_wins + c_losses
        clutch_award = _player_award(
            str(best["player_id"]),
            round(c_wins / c_total, 4),
            extra={
                "clutch_wins": c_wins,
                "clutch_losses": c_losses,
                "clutch_games": c_total,
                "min_matches": MIN_PLAYER_RATE_MATCHES,
            },
        )

    # 7. Ironman
    ironman_award = None
    if breakdown:
        best = min(
            breakdown,
            key=lambda r: (-int(r["games"]), -int(r["wins"]), str(r["player_id"])),
        )
        ironman_award = _player_award(str(best["player_id"]), int(best["games"]))

    # 8. Goal Machine (min 5 matches)
    goal_machine_award = None
    gm_candidates = [row for row in breakdown if int(row["games"]) >= MIN_PLAYER_RATE_MATCHES]
    if gm_candidates:
        best = min(
            gm_candidates,
            key=lambda r: (
                -((int(r["goals_for"]) - int(r["goals_against"])) / int(r["games"])),
                -int(r["games"]),
                str(r["player_id"]),
            ),
        )
        goal_machine_award = _player_award(
            str(best["player_id"]),
            float(best["avg_goal_diff"]),
            extra={"min_matches": MIN_PLAYER_RATE_MATCHES},
        )

    # 9. Biggest Riser (highest net rating gain over scope; no calibration cutoff)
    riser_award = None
    riser_candidates = [
        (pid, last_after[pid] - first_before[pid])
        for pid in first_before
        if pid in last_after and (last_after[pid] - first_before[pid]) > 0
    ]
    if riser_candidates:
        best_pid, best_net = min(
            riser_candidates,
            key=lambda item: (-item[1], -int(by_id[item[0]]["games"]), item[0]),
        )
        riser_award = _player_award(best_pid, _format_rating(best_net, system))

    # 10. Peak Rating (highest rating reached in scope; no calibration cutoff)
    peak_award = None
    if peak_raw:
        best_pid = min(
            peak_raw,
            key=lambda pid: (-peak_raw[pid][0], -int(by_id[pid]["games"]), pid),
        )
        peak_val, peak_ts = peak_raw[best_pid]
        peak_award = _player_award(
            best_pid,
            _format_rating(peak_val, system),
            extra={"timestamp": peak_ts},
        )

    return {
        "longest_win_streak": streak_award,
        "biggest_upset": upset_award,
        "giant_killer": giant_killer_award,
        "biggest_rating_gain": gain_award,
        "shutout_king": shutout_award,
        "clutch_player": clutch_award,
        "ironman": ironman_award,
        "goal_machine": goal_machine_award,
        "biggest_riser": riser_award,
        "peak_rating": peak_award,
    }


def build_analytics_from_records(
    all_records: Sequence[Mapping[str, Any]],
    scoped_records: Sequence[Mapping[str, Any]],
    *,
    scope: str = "all",
    system: RatingSystem = "trueskill",
    mode: MatchMode = "all",
) -> dict[str, object]:
    """Compute public analytics payload across all four pillars from active records."""
    validate_scope(scope)
    validate_rating_system(system)
    validate_match_mode(mode)

    matches, counts = _enrich_matches(all_records, scoped_records, system=system, mode=mode)
    trajectories, player_breakdown = _build_trajectories_and_breakdown(matches, system=system)
    if system == "elo":
        players = trajectories.get("players")
        for row in player_breakdown:
            count = counts[row["player_id"]]
            row["match_count"] = count
            row["qualified"] = count >= ELO_QUALIFYING_MATCHES
        if isinstance(players, list):
            for row in players:
                count = counts[row["player_id"]]
                row["match_count"] = count
                row["qualified"] = count >= ELO_QUALIFYING_MATCHES
    return {
        "filters": {"scope": scope, "system": system, "mode": mode},
        "overview": _build_overview(matches),
        "volume": _build_volume(matches, scope),
        "scorelines": _build_scorelines(matches),
        "match_timestamps": [m.timestamp for m in matches if m.timestamp],
        "trajectories": trajectories,
        "player_breakdown": player_breakdown,
        "duos": _build_duos(matches, mode=mode),
        "rivalries": _build_rivalries(matches),
        "hall_of_records": _build_hall_of_records(matches, player_breakdown, system=system),
        "notable_matches": _build_notable_matches(matches, system=system),
    }


def build_public_h2h_from_records(
    all_records: Sequence[Mapping[str, Any]],
    scoped_records: Sequence[Mapping[str, Any]],
    p1: str,
    p2: str,
    *,
    scope: str = "all",
    system: RatingSystem = "trueskill",
    mode: MatchMode = "all",
) -> dict[str, object]:
    """Compute safe public 2-player H2H stats (as opponents and as doubles partners)."""
    validate_scope(scope)
    validate_rating_system(system)
    validate_match_mode(mode)
    p1_id = p1.strip().lower()
    p2_id = p2.strip().lower()
    if not p1_id or not p2_id or p1_id == p2_id:
        raise ValueError("two distinct player identifiers are required")

    matches, _ = _enrich_matches(all_records, scoped_records, system=system, mode=mode)

    opp_matches = opp_p1_w = opp_p2_w = opp_draws = 0
    opp_singles = {"matches": 0, "p1_wins": 0, "p2_wins": 0, "draws": 0}
    opp_doubles = {"matches": 0, "p1_wins": 0, "p2_wins": 0, "draws": 0}
    opp_p1_goals = opp_p2_goals = 0
    opp_p1_shutouts = opp_p2_shutouts = 0
    opp_thrillers = opp_p1_thrillers = opp_p2_thrillers = 0
    opp_recent: list[dict[str, object]] = []

    part_matches = part_wins = part_losses = part_draws = 0
    part_gf = part_ga = 0
    part_expected_sum = 0.0
    part_recent: list[dict[str, object]] = []

    for match in matches:
        p1_t1 = p1_id in match.team1
        p1_t2 = p1_id in match.team2
        p2_t1 = p2_id in match.team1
        p2_t2 = p2_id in match.team2

        if (p1_t1 and p2_t2) or (p1_t2 and p2_t1):
            p1_side = 1 if p1_t1 else 2
            p2_side = 2 if p1_t1 else 1
            p1_score = match.score1 if p1_side == 1 else match.score2
            p2_score = match.score2 if p1_side == 1 else match.score1
            p1_won = match.winner_side == p1_side
            p2_won = match.winner_side == p2_side
            p1_prob = match.team1_win_prob if p1_side == 1 else (1.0 - match.team1_win_prob)

            opp_matches += 1
            opp_p1_goals += p1_score
            opp_p2_goals += p2_score
            split = opp_singles if match.mode == "singles" else opp_doubles
            split["matches"] += 1
            if p1_won:
                opp_p1_w += 1
                split["p1_wins"] += 1
                if p1_score == 5 and p2_score == 0:
                    opp_p1_shutouts += 1
                if p1_score == 5 and p2_score == 4:
                    opp_thrillers += 1
                    opp_p1_thrillers += 1
            elif p2_won:
                opp_p2_w += 1
                split["p2_wins"] += 1
                if p2_score == 5 and p1_score == 0:
                    opp_p2_shutouts += 1
                if p2_score == 5 and p1_score == 4:
                    opp_thrillers += 1
                    opp_p2_thrillers += 1
            else:
                opp_draws += 1
                split["draws"] += 1

            opp_recent.append(
                {
                    "timestamp": match.timestamp,
                    "mode": match.mode,
                    "team1": _display_team(match.team1),
                    "team2": _display_team(match.team2),
                    "score1": match.score1,
                    "score2": match.score2,
                    "p1_side": p1_side,
                    "p1_won": p1_won,
                    "p1_score": p1_score,
                    "p2_score": p2_score,
                    "p1_win_prob": round(p1_prob, 4),
                }
            )
        elif (p1_t1 and p2_t1) or (p1_t2 and p2_t2):
            side = 1 if p1_t1 else 2
            own_team = match.team1 if side == 1 else match.team2
            opp_team = match.team2 if side == 1 else match.team1
            gf = match.score1 if side == 1 else match.score2
            ga = match.score2 if side == 1 else match.score1
            won = match.winner_side == side
            lost = match.winner_side in (1, 2) and not won
            prob = match.team1_win_prob if side == 1 else (1.0 - match.team1_win_prob)

            part_matches += 1
            part_gf += gf
            part_ga += ga
            part_expected_sum += prob
            if won:
                part_wins += 1
            elif lost:
                part_losses += 1
            else:
                part_draws += 1

            part_recent.append(
                {
                    "timestamp": match.timestamp,
                    "team": _display_team(own_team),
                    "opponents": _display_team(opp_team),
                    "score_for": gf,
                    "score_against": ga,
                    "won": won,
                    "win_prob": round(prob, 4),
                }
            )

    part_win_rate = part_wins / part_matches if part_matches else 0.0
    part_avg_expected = part_expected_sum / part_matches if part_matches else 0.0

    return {
        "filters": {"scope": scope, "system": system, "mode": mode},
        "p1": p1_id,
        "p1_name": _display_name(p1_id),
        "p2": p2_id,
        "p2_name": _display_name(p2_id),
        "as_opponents": {
            "matches": opp_matches,
            "p1_wins": opp_p1_w,
            "p2_wins": opp_p2_w,
            "draws": opp_draws,
            "singles": opp_singles,
            "doubles": opp_doubles,
            "p1_goals": opp_p1_goals,
            "p2_goals": opp_p2_goals,
            "goal_diff": opp_p1_goals - opp_p2_goals,
            "p1_shutouts": opp_p1_shutouts,
            "p2_shutouts": opp_p2_shutouts,
            "thrillers": opp_thrillers,
            "p1_thriller_wins": opp_p1_thrillers,
            "p2_thriller_wins": opp_p2_thrillers,
            "recent_meetings": list(reversed(opp_recent))[:H2H_RECENT_LIMIT],
        },
        "as_partners": {
            "matches": part_matches,
            "wins": part_wins,
            "losses": part_losses,
            "draws": part_draws,
            "win_rate": round(part_win_rate, 4),
            "goals_for": part_gf,
            "goals_against": part_ga,
            "goal_diff": part_gf - part_ga,
            "avg_expected_win_prob": round(part_avg_expected, 4),
            "synergy": round(part_win_rate - part_avg_expected, 4) if part_matches else 0.0,
            "recent_meetings": list(reversed(part_recent))[:H2H_RECENT_LIMIT],
        },
    }
