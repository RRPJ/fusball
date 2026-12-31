"""Shared domain types for ratings and persisted match records."""

from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

import trueskill

PlayerName = str
PlayerRating = tuple[trueskill.Rating, trueskill.Rating]
EloRating = tuple[float, float]
LeaderboardScope = Literal["all", "this_quarter", "this_month", "this_week"]
VALID_SCOPES = frozenset({"all", "this_quarter", "this_month", "this_week"})
RatingSystem = Literal["trueskill", "elo"]
VALID_RATING_SYSTEMS = frozenset({"trueskill", "elo"})
MatchMode = Literal["all", "singles", "doubles"]
VALID_MATCH_MODES = frozenset({"all", "singles", "doubles"})


def parse_rating_system(value: str) -> RatingSystem | None:
    if value == "trueskill":
        return "trueskill"
    if value == "elo":
        return "elo"
    return None


def parse_match_mode(value: str) -> MatchMode | None:
    if value == "all":
        return "all"
    if value == "singles":
        return "singles"
    if value == "doubles":
        return "doubles"
    return None


def validate_scope(scope: str) -> None:
    if scope not in VALID_SCOPES:
        raise ValueError(f"unsupported scope: {scope}")


def validate_rating_system(system: str) -> None:
    if parse_rating_system(system) is None:
        raise ValueError(f"unsupported rating system: {system}")


def validate_match_mode(mode: str) -> None:
    if parse_match_mode(mode) is None:
        raise ValueError(f"unsupported match mode: {mode}")


class RatingPayload(TypedDict):
    offense_mu: float
    offense_sigma: float
    defense_mu: float
    defense_sigma: float


class MatchPlayerPayload(TypedDict):
    name: PlayerName
    before: RatingPayload
    after: RatingPayload


class TournamentFixtureRef(TypedDict):
    tournament_id: str
    fixture_id: str


class MatchRecord(TypedDict):
    timestamp: str
    source: str
    team1: list[PlayerName]
    team2: list[PlayerName]
    winner: list[PlayerName]
    score1: int
    score2: int
    players: list[MatchPlayerPayload]
    id: NotRequired[str]
    status: NotRequired[Literal["active", "voided"]]
    version: NotRequired[int]
    submitted_by: NotRequired[str]
    idempotency_key: NotRequired[str]
    tournament_fixture: NotRequired[TournamentFixtureRef]


class MatchWriteResult(TypedDict):
    ok: bool
    team1: list[PlayerName]
    team2: list[PlayerName]
    score1: int
    score2: int
    winner: list[PlayerName]
    match_id: NotRequired[str]


class MatchLifecycleResult(TypedDict):
    match_id: str
    status: Literal["active", "voided"]
    version: int
    idempotent: bool
