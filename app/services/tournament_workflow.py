"""Tournament lifecycle and public views over canonical league history."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Literal, TypedDict
from uuid import uuid4

from services.domain_models import MatchRecord, PlayerRating, TournamentFixtureRef
from services.store_contracts import LifecycleConflict
from services.tournaments import (
    Fixture,
    FixtureResult,
    TournamentDraw,
    prepare_draw,
    project_tournament,
)

TournamentAction = Literal["confirm", "cancel", "discard"]
DRAFT_LIFETIME = timedelta(hours=24)


class TournamentEntry(TypedDict):
    id: str
    draw: TournamentDraw
    state: Literal["draft", "confirmed", "cancelled"]
    created_at: str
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
        "created_at": datetime.now(timezone.utc).isoformat(),
        "confirmed_at": None,
        "confirmed_by": None,
        "cancelled_by": None,
    }


def draft_cutoff() -> str:
    return (datetime.now(timezone.utc) - DRAFT_LIFETIME).isoformat()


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
        if entry["created_at"] < draft_cutoff():
            raise LifecycleConflict("This preview expired; draw a new preview.")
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
    invalid_tournaments = {
        key
        for key, entry in entries.items()
        if entry["id"] != key or (entry["state"] != "draft" and enrolled(entry) - players)
    }
    invalid_matches = set()
    active_scores: dict[str, dict[str, FixtureResult]] = {}
    active_ids: dict[tuple[str, str], str] = {}
    for record in records:
        if not (link := record.get("tournament_fixture")):
            if record["source"] == "tournament":
                invalid_matches.add(record["id"])
            continue
        tournament_id, fixture_id = link["tournament_id"], link["fixture_id"]
        entry = entries.get(tournament_id)
        if entry is None or entry["state"] == "draft" or record["source"] != "tournament":
            invalid_matches.add(record["id"])
            continue
        try:
            result = _result(entry["draw"], record)
        except KeyError:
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
        projection = project_tournament(entries[tournament_id]["draw"], scores)
        for fixture_id in scores:
            fixture = projection.fixtures.get(fixture_id)
            if fixture is None or fixture.score is None:
                invalid_matches.add(active_ids[tournament_id, fixture_id])

    return {
        "ok": not invalid_tournaments and not invalid_matches,
        "mismatched_tournament_ids": sorted(invalid_tournaments),
        "mismatched_match_ids": sorted(invalid_matches),
    }


def _fixture_label(fixture: Fixture) -> str:
    _, first, second, *_ = fixture.id.split("-")
    if fixture.stage == "group":
        return f"Group {first}"
    if fixture.stage == "decider":
        return f"Group {first} Decider (round {second})"
    if first == "1":
        return "Final"
    return f"{'Semifinal' if first == '2' else 'Quarterfinal'} {second}"


def tournament_view(entry: TournamentEntry, records: Iterable[MatchRecord]) -> dict[str, object]:
    draw = entry["draw"]
    projected = project_tournament(draw, _scores(entry, records))
    state = entry["state"]
    champion = None if state == "cancelled" else projected.champion
    status = state if state != "confirmed" else ("completed" if champion else "ongoing")
    return {
        "id": entry["id"],
        "confirmed_at": entry["confirmed_at"],
        "status": status,
        "champion": champion,
        "teams": [{"id": team["id"], "players": team["players"]} for team in draw["teams"]],
        "placement": draw["placement"],
        "group_stage": draw["group_stage"],
        "knockout_stage": draw["knockout_stage"],
        "qualifiers": draw["qualifiers"],
        "groups": projected.groups,
        "fixtures": [
            {
                "id": fixture.id,
                "stage": fixture.stage,
                "label": _fixture_label(fixture),
                "team1": fixture.team1,
                "team2": fixture.team2,
                "score": fixture.score,
            }
            for fixture in projected.fixtures.values()
        ],
    }
