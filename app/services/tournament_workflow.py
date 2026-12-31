"""Tournament lifecycle and public views over canonical league history."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Literal, TypedDict
from uuid import uuid4

from odds import playerLevel

from services.domain_models import MatchRecord, PlayerRating, TournamentFixtureRef
from services.store_contracts import LifecycleConflict
from services.tournaments import (
    FORMATS,
    Fixture,
    FixtureResult,
    TournamentDraw,
    prepare_draw,
    project_tournament,
)

TournamentAction = Literal["confirm", "cancel", "discard"]


class TournamentEntry(TypedDict):
    id: str
    draw: TournamentDraw
    state: Literal["draft", "confirmed", "cancelled"]
    confirmed_at: str | None
    confirmed_by: str | None
    cancelled_by: str | None


class TournamentNotFound(LookupError):
    pass


def new_preview(ratings: dict[str, PlayerRating], setup: dict[str, object]) -> TournamentEntry:
    return {
        "id": uuid4().hex,
        "draw": prepare_draw(ratings, setup),
        "state": "draft",
        "confirmed_at": None,
        "confirmed_by": None,
        "cancelled_by": None,
    }


def enrolled(entry: TournamentEntry) -> set[str]:
    return {player for team in entry["draw"]["teams"] for player in team["players"]}


def linked_records(records: Iterable[MatchRecord], tournament_id: str) -> Iterable[MatchRecord]:
    for record in records:
        link = record.get("tournament_fixture")
        if link and link["tournament_id"] == tournament_id:
            yield record


def _result(draw: TournamentDraw, record: MatchRecord) -> FixtureResult:
    teams = {frozenset(team["players"]): team["id"] for team in draw["teams"]}
    return FixtureResult(
        teams[frozenset(record["team1"])],
        teams[frozenset(record["team2"])],
        (record["score1"], record["score2"]),
    )


def _scores(entry: TournamentEntry, records: Iterable[MatchRecord]) -> dict[str, FixtureResult]:
    scores = {}
    for record in linked_records(records, entry["id"]):
        if record.get("status", "active") != "active":
            continue
        key = record["tournament_fixture"]["fixture_id"]
        if key in scores:
            raise RuntimeError(f"multiple active results for tournament fixture {key}")
        scores[key] = _result(entry["draw"], record)
    return scores


def transition(
    entry: TournamentEntry,
    action: TournamentAction,
    actor_subject: str,
    player_names: Iterable[str],
    records: Iterable[MatchRecord],
) -> TournamentEntry | None:
    if entry["state"] == "draft":
        if action == "discard":
            return None
        if action != "confirm":
            raise TournamentNotFound(entry["id"])
        if enrolled(entry) - set(player_names):
            raise LifecycleConflict("A selected player no longer exists; draw a new preview.")
        return {
            **entry,
            "state": "confirmed",
            "confirmed_at": datetime.now(timezone.utc).isoformat(),
            "confirmed_by": actor_subject,
        }
    if action == "confirm" or (action == "cancel" and entry["state"] == "cancelled"):
        return entry
    if action != "cancel":
        raise LifecycleConflict("A confirmed tournament cannot be discarded.")
    if project_tournament(entry["draw"], _scores(entry, records)).champion is not None:
        raise LifecycleConflict("A completed tournament cannot be cancelled.")
    return {**entry, "state": "cancelled", "cancelled_by": actor_subject}


def _eligible(draw: TournamentDraw, fixture: Fixture, team1: list[str], team2: list[str]) -> bool:
    players = {team["id"]: set(team["players"]) for team in draw["teams"]}
    return (
        len(team1) == len(team2) == 2
        and fixture.team1 is not None
        and fixture.team2 is not None
        and set(team1) == players[fixture.team1]
        and set(team2) == players[fixture.team2]
    )


def require_scoreable(
    entry: TournamentEntry,
    records: Iterable[MatchRecord],
    fixture_id: str,
    team1: list[str],
    team2: list[str],
) -> None:
    if entry["state"] == "draft":
        raise TournamentNotFound(entry["id"])
    if entry["state"] == "cancelled":
        raise LifecycleConflict("A cancelled tournament does not accept results.")
    projected = project_tournament(entry["draw"], _scores(entry, records))
    fixture = projected.fixtures.get(fixture_id)
    if not fixture or fixture.team1 is None or fixture.team2 is None:
        raise LifecycleConflict("This tournament fixture is not ready to score.")
    if fixture.score is not None:
        raise LifecycleConflict("This tournament fixture already has an active result.")
    if not _eligible(entry["draw"], fixture, team1, team2):
        raise ValueError("Use the two eligible teams in fixture order; roles may be swapped.")


def guard_correction(
    entry: TournamentEntry,
    records: Iterable[MatchRecord],
    link: TournamentFixtureRef,
    record: MatchRecord,
    target_status: str,
) -> None:
    scores = _scores(entry, records)
    fixture_id = link["fixture_id"]
    projected = project_tournament(entry["draw"], scores)
    if target_status == "active":
        fixture = projected.fixtures.get(fixture_id)
        result = _result(entry["draw"], record)
        if (
            fixture is None
            or fixture.score is not None
            or result.against(fixture.team1, fixture.team2) is None
        ):
            raise LifecycleConflict(
                "This tournament fixture is filled or no longer has the same teams."
            )
        scores[fixture_id] = result
        projected = project_tournament(entry["draw"], scores)
    if any(
        match.score is not None and fixture_id in match.dependencies
        for match in projected.fixtures.values()
    ):
        raise LifecycleConflict("Void active dependent tournament results first.")


def guard_player_deletion(entries: Iterable[TournamentEntry], player_name: str) -> None:
    if any(entry["state"] != "draft" and player_name in enrolled(entry) for entry in entries):
        raise LifecycleConflict(
            "Player is enrolled in a confirmed tournament and cannot be deleted."
        )


def tournament_integrity(
    entries: dict[str, TournamentEntry], records: Iterable[MatchRecord], players: set[str]
) -> dict[str, object]:
    valid_entries = {}
    invalid_tournaments = set()
    for entry_id, definition in entries.items():
        if _valid_integrity_entry(entry_id, definition) and (
            definition["state"] == "draft" or enrolled(definition) <= players
        ):
            valid_entries[entry_id] = definition
        else:
            invalid_tournaments.add(entry_id)
    invalid_matches = set()
    active_scores: dict[str, dict[str, FixtureResult]] = {}
    active_ids: dict[tuple[str, str], str] = {}
    for record in records:
        if "tournament_fixture" not in record:
            if record.get("source") == "tournament":
                invalid_matches.add(record["id"])
            continue
        link = record["tournament_fixture"]
        if not isinstance(link, dict) or not all(
            isinstance(link.get(field), str) for field in ("tournament_id", "fixture_id")
        ):
            invalid_matches.add(record["id"])
            continue
        tournament_id, fixture_id = link["tournament_id"], link["fixture_id"]
        entry = valid_entries.get(tournament_id)
        if entry is None or entry["state"] == "draft" or record.get("source") != "tournament":
            invalid_matches.add(record["id"])
            continue
        try:
            result = _result(entry["draw"], record)
        except (KeyError, TypeError):
            invalid_matches.add(record["id"])
            continue
        if record.get("status", "active") != "active":
            continue
        key = (tournament_id, fixture_id)
        if key in active_ids:
            invalid_matches.update((active_ids[key], record["id"]))
        active_ids[key] = record["id"]
        active_scores.setdefault(tournament_id, {})[fixture_id] = result

    for tournament_id, scores in active_scores.items():
        projection = project_tournament(valid_entries[tournament_id]["draw"], scores)
        for fixture_id in scores:
            fixture = projection.fixtures.get(fixture_id)
            if fixture is None or fixture.score is None:
                invalid_matches.add(active_ids[tournament_id, fixture_id])

    return {
        "ok": not invalid_tournaments and not invalid_matches,
        "mismatched_tournament_ids": sorted(invalid_tournaments),
        "mismatched_match_ids": sorted(invalid_matches),
    }


def _valid_integrity_entry(key: str, entry: object) -> bool:
    if not isinstance(entry, dict) or entry.get("id") != key:
        return False
    state = entry.get("state")
    if state not in ("draft", "confirmed", "cancelled"):
        return False
    draw = entry.get("draw")
    if not isinstance(draw, dict):
        return False
    teams, placement = draw.get("teams"), draw.get("placement")
    group, knockout, qualifiers = (
        draw.get(k) for k in ("group_stage", "knockout_stage", "qualifiers")
    )
    if not isinstance(teams, list) or not isinstance(placement, list):
        return False
    format_rules = FORMATS.get(len(teams))
    if (
        not format_rules
        or type(group) is not bool
        or type(knockout) is not bool
        or type(qualifiers) is not int
    ):
        return False
    group_only, knockout_only, combined = format_rules
    if group and knockout:
        if qualifiers not in combined:
            return False
    elif qualifiers != 0 or not ((group and group_only) or (knockout and knockout_only)):
        return False
    ids, roster = [], []
    for team in teams:
        if not isinstance(team, dict) or type(team.get("id")) is not int:
            return False
        names = team.get("players")
        if (
            not isinstance(names, list)
            or len(names) != 2
            or not all(isinstance(n, str) for n in names)
        ):
            return False
        ids.append(team["id"])
        roster.extend(names)
    return (
        len(set(roster)) == len(roster)
        and all(type(team) is int for team in placement)
        and sorted(ids) == sorted(placement) == list(range(1, len(teams) + 1))
    )


def _fixture_label(fixture: Fixture) -> str:
    _, first, second, *_ = fixture.id.split("-")
    if fixture.stage == "group":
        return f"Group {first}"
    if fixture.stage == "decider":
        return f"Group {first} Decider (round {second})"
    if first == "1":
        return "Final"
    return f"{'Semifinal' if first == '2' else 'Quarterfinal'} {second}"


def _team_average_level(
    players: list[str], ratings: Mapping[str, PlayerRating] | None
) -> float | None:
    if ratings is None or any(player not in ratings for player in players):
        return None
    return round(sum(float(playerLevel(ratings[player])) for player in players) / len(players), 2)


def _fixture_meta(fixture: Fixture, tournament_status: str) -> dict[str, object]:
    parts = fixture.id.split("-")
    group_key: str | None = None
    round_num: int | None = None
    slot_num: int | None = None
    if fixture.stage == "group":
        group_key = parts[1]
    elif fixture.stage == "decider":
        group_key = parts[1]
        round_num = int(parts[2])
    elif fixture.stage == "knockout":
        round_num = int(parts[1])
        slot_num = int(parts[2])
    if fixture.score is not None:
        fixture_state = "completed"
    elif tournament_status == "cancelled":
        fixture_state = "cancelled"
    elif fixture.team1 is not None and fixture.team2 is not None:
        fixture_state = "ready"
    else:
        fixture_state = "waiting"
    return {
        "state": fixture_state,
        "winner": fixture.winner,
        "group": group_key,
        "round": round_num,
        "slot": slot_num,
    }


def tournament_view(
    entry: TournamentEntry,
    records: Iterable[MatchRecord],
    *,
    summary: bool = False,
    ratings: Mapping[str, PlayerRating] | None = None,
) -> dict[str, object]:
    draw = entry["draw"]
    projected = project_tournament(draw, _scores(entry, records))
    state = entry["state"]
    champion = None if state == "cancelled" else projected.champion
    status = state if state != "confirmed" else ("completed" if champion else "ongoing")
    view: dict[str, object] = {
        "id": entry["id"],
        "confirmed_at": entry["confirmed_at"],
        "status": status,
        "champion": champion,
        "group_stage": draw["group_stage"],
        "knockout_stage": draw["knockout_stage"],
        "qualifiers": draw["qualifiers"],
        "teams": [{"id": team["id"], "players": team["players"]} for team in draw["teams"]],
    }
    if summary:
        return view
    team_views = [
        {
            "id": team["id"],
            "players": team["players"],
            "average_level": _team_average_level(team["players"], ratings),
        }
        for team in draw["teams"]
    ]
    levels = [
        float(level)
        for team in team_views
        if isinstance((level := team["average_level"]), (int, float))
    ]
    balance_spread: float | None = (
        round(max(levels) - min(levels), 2)
        if team_views and len(levels) == len(team_views)
        else None
    )
    fixture_views = [
        {
            "id": fixture.id,
            "stage": fixture.stage,
            "label": _fixture_label(fixture),
            "team1": fixture.team1,
            "team2": fixture.team2,
            "score": fixture.score,
            **_fixture_meta(fixture, status),
        }
        for fixture in projected.fixtures.values()
    ]
    qualify_count = draw["qualifiers"] if draw["knockout_stage"] else 1
    pending_decider_teams: dict[str, set[int]] = defaultdict(set)
    if status != "cancelled":
        for fixture_view in fixture_views:
            if fixture_view["stage"] == "decider" and fixture_view["state"] == "ready":
                group_key = fixture_view["group"]
                if isinstance(group_key, str):
                    for side in (fixture_view["team1"], fixture_view["team2"]):
                        if isinstance(side, int):
                            pending_decider_teams[group_key].add(side)
    group_views: dict[str, list[dict[str, object]]] = {}
    for label, rows in projected.groups.items():
        rank_counts: dict[int, int] = defaultdict(int)
        for row in rows:
            rank_counts[row["rank"]] += 1
        pending = pending_decider_teams[label]
        group_views[label] = [
            {
                **row,
                "advances": bool(row["resolved"] and index < qualify_count),
                "tied": bool(row["played"] > 0 and rank_counts[row["rank"]] > 1),
                "needs_decider": row["team"] in pending,
            }
            for index, row in enumerate(rows)
        ]
    return {
        **view,
        "teams": team_views,
        "balance_spread": balance_spread,
        "placement": draw["placement"],
        "groups": group_views,
        "fixtures": fixture_views,
    }


def project_tournament_views(
    entries: Iterable[TournamentEntry],
    records: Iterable[MatchRecord],
    *,
    summary: bool,
    ratings: Mapping[str, PlayerRating] | None = None,
) -> list[dict[str, object]]:
    by_id: dict[str, list[MatchRecord]] = defaultdict(list)
    for record in records:
        if link := record.get("tournament_fixture"):
            by_id[link["tournament_id"]].append(record)
    return [
        tournament_view(entry, by_id[entry["id"]], summary=summary, ratings=ratings)
        for entry in sorted(entries, key=lambda item: item["confirmed_at"] or "", reverse=True)
        if entry["state"] != "draft"
    ]
