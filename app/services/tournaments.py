"""Doubles tournament draws and projections from canonical match results."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations, groupby
from random import shuffle
from typing import TypedDict

from services.domain_models import PlayerRating

# (Group only, knockout only, qualifiers per group for the combined format).
FORMATS = {
    2: (False, True, ()),
    3: (True, False, (2,)),
    4: (True, True, (2, 4)),
    5: (True, False, (2, 4)),
    6: (False, False, (1, 2)),
    7: (False, False, (1, 2)),
    8: (False, True, (1, 2, 4)),
}


class TournamentTeam(TypedDict):
    id: int
    players: list[str]
    strength: float


class TournamentDraw(TypedDict):
    teams: list[TournamentTeam]
    placement: list[int]
    group_stage: bool
    knockout_stage: bool
    qualifiers: int


class Standing(TypedDict):
    team: int
    rank: int
    played: int
    wins: int
    goal_difference: int
    goals_for: int
    resolved: bool


@dataclass(frozen=True)
class FixtureResult:
    team1: int
    team2: int
    score: tuple[int, int]

    def against(self, team1: int | None, team2: int | None) -> tuple[int, int] | None:
        if (self.team1, self.team2) == (team1, team2):
            return self.score
        if (self.team2, self.team1) == (team1, team2):
            return self.score[1], self.score[0]
        return None


@dataclass(frozen=True)
class Fixture:
    id: str
    stage: str
    team1: int | None
    team2: int | None
    score: tuple[int, int] | None
    dependencies: frozenset[str]

    @property
    def winner(self) -> int | None:
        if self.score is None:
            return None
        return self.team1 if self.score[0] > self.score[1] else self.team2


@dataclass
class TournamentProjection:
    fixtures: dict[str, Fixture]
    groups: dict[str, list[Standing]]
    champion: int | None


@dataclass(frozen=True)
class Slot:
    team: int | None = None
    dependencies: frozenset[str] = frozenset()


def _names(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise ValueError("Select existing players by name.")
    return list(value)


def _balanced_pairs(
    roster: list[str], strengths: dict[tuple[str, str], float]
) -> list[tuple[str, str]]:
    best: list[tuple[str, str]] = []
    spread = float("inf")

    def visit(
        remaining: list[str],
        pairs: list[tuple[str, str]],
        low: float,
        high: float,
    ) -> None:
        nonlocal best, spread
        if high - low >= spread:
            return
        if not remaining:
            best, spread = list(pairs), high - low
            return
        first, *others = remaining
        for index, second in enumerate(others):
            pair = (first, second)
            strength = strengths[pair]
            pairs.append(pair)
            visit(
                others[:index] + others[index + 1 :], pairs, min(low, strength), max(high, strength)
            )
            pairs.pop()

    visit(roster, [], float("inf"), -float("inf"))
    return best


def prepare_draw(
    ratings: Mapping[str, PlayerRating], setup: Mapping[str, object]
) -> TournamentDraw:
    roster = sorted(_names(setup.get("players")))
    if len(roster) not in range(4, 17, 2) or len(set(roster)) != len(roster):
        raise ValueError("Select 4 to 16 distinct players in an even count.")
    if missing := sorted(set(roster) - ratings.keys()):
        raise ValueError(f"Unknown players: {', '.join(missing)}.")
    group, knockout = setup.get("group_stage"), setup.get("knockout_stage")
    qualifiers = setup.get("qualifiers", 0)
    if type(group) is not bool or type(knockout) is not bool or type(qualifiers) is not int:
        raise ValueError("Select valid tournament stages and qualifiers.")
    group_only, knockout_only, combined = FORMATS[len(roster) // 2]
    valid = (
        qualifiers in combined
        if group and knockout
        else qualifiers == 0 and ((group and group_only) or (knockout and knockout_only))
    )
    if not valid:
        raise ValueError("This format does not work for the selected field without byes.")

    strengths = {
        (a, b): max(
            float(ratings[a][0].mu) + float(ratings[b][1].mu),
            float(ratings[b][0].mu) + float(ratings[a][1].mu),
        )
        for a, b in combinations(roster, 2)
    }
    pairing = setup.get("pairing")
    if pairing == "balanced":
        pairs = _balanced_pairs(roster, strengths)
    elif pairing == "chosen":
        chosen = setup.get("pairs")
        if not isinstance(chosen, list):
            raise ValueError("Choose every pair before previewing the draw.")
        pairs = []
        for names in chosen:
            pair_names = sorted(_names(names))
            if len(pair_names) != 2:
                raise ValueError("Each team must have exactly two players.")
            pairs.append((pair_names[0], pair_names[1]))
        if sorted(name for pair in pairs for name in pair) != roster:
            raise ValueError("Chosen pairs must use every selected player exactly once.")
        pairs.sort()
    else:
        raise ValueError("Choose strength-balanced or chosen pairs.")

    teams: list[TournamentTeam] = [
        {"id": idx, "players": list(pair), "strength": strengths[pair]}
        for idx, pair in enumerate(pairs, 1)
    ]
    mode = setup.get("placement", "random")
    if mode == "seeded":
        placement = [team["id"] for team in sorted(teams, key=lambda t: (-t["strength"], t["id"]))]
    elif mode == "random":
        placement = [team["id"] for team in teams]
        shuffle(placement)
    else:
        raise ValueError("Choose random or strength-seeded placement.")
    return {
        "teams": teams,
        "placement": placement,
        "group_stage": group,
        "knockout_stage": knockout,
        "qualifiers": qualifiers,
    }


def _round_robin(
    fixtures: dict[str, Fixture],
    scores: Mapping[str, FixtureResult],
    prefix: str,
    stage: str,
    teams: list[int],
    dependencies: frozenset[str] = frozenset(),
) -> list[Fixture]:
    matches = []
    for a, b in combinations(sorted(teams), 2):
        key = f"{prefix}-{a}-{b}"
        result = scores.get(key)
        fixture = Fixture(key, stage, a, b, result.against(a, b) if result else None, dependencies)
        matches.append(fixture)
        fixtures[key] = fixture
    return matches


def _standings(teams: list[int], matches: list[Fixture]) -> dict[int, Standing]:
    rows: dict[int, Standing] = {
        team: {
            "team": team,
            "rank": 0,
            "played": 0,
            "wins": 0,
            "goal_difference": 0,
            "goals_for": 0,
            "resolved": False,
        }
        for team in sorted(teams)
    }
    for match in matches:
        if match.score is None or match.team1 is None or match.team2 is None:
            continue
        a, b = match.score
        for team, goals, against in ((match.team1, a, b), (match.team2, b, a)):
            row = rows[team]
            row["played"] += 1
            row["wins"] += int(goals > against)
            row["goals_for"] += goals
            row["goal_difference"] += goals - against
    return rows


def _rank_key(row: Standing) -> tuple[int, int, int]:
    return row["wins"], row["goal_difference"], row["goals_for"]


def _tie_blocks(rows: dict[int, Standing]) -> list[list[int]]:
    ordered = sorted(rows.values(), key=_rank_key, reverse=True)
    return [[row["team"] for row in block] for _, block in groupby(ordered, _rank_key)]


def _rank_group(
    label: str,
    teams: list[int],
    relevant: int,
    fixtures: dict[str, Fixture],
    scores: Mapping[str, FixtureResult],
) -> tuple[list[Standing], list[Slot]]:
    matches = _round_robin(fixtures, scores, f"group-{label}", "group", teams)
    complete = all(match.score is not None for match in matches)
    originals = _standings(teams, matches)
    slots = [Slot() for _ in teams]
    ranked = []
    dependencies = frozenset(match.id for match in matches)
    pending = []
    start = 0
    for block in _tie_blocks(originals):
        pending.append((start, block, 1, dependencies))
        start += len(block)

    while pending:
        start, block, depth, dependencies = pending.pop()
        if complete and start < relevant and len(block) > 1:
            members = ".".join(str(team) for team in sorted(block))
            deciders = _round_robin(
                fixtures,
                scores,
                f"decider-{label}-{depth}-{members}",
                "decider",
                block,
                dependencies,
            )
            if all(match.score is not None for match in deciders):
                next_dependencies = dependencies | {match.id for match in deciders}
                offset = start
                for sub in _tie_blocks(_standings(block, deciders)):
                    pending.append((offset, sub, depth + 1, next_dependencies))
                    offset += len(sub)
                continue
        for offset, team in enumerate(block, start):
            row = originals[team]
            row["rank"] = start + 1
            row["resolved"] = complete and len(block) == 1
            if row["resolved"]:
                slots[offset] = Slot(team, dependencies)
            ranked.append((offset, row))
    return [row for _, row in sorted(ranked)], slots


def _seed_order(size: int) -> list[int]:
    ranks = [1, 2]
    while len(ranks) < size:
        ranks = [pair for rank in ranks for pair in (rank, 2 * len(ranks) + 1 - rank)]
    return ranks


def project_tournament(
    draw: TournamentDraw, scores: Mapping[str, FixtureResult]
) -> TournamentProjection:
    fixtures: dict[str, Fixture] = {}
    groups = {}
    champion = None
    placement = draw["placement"]
    qualifiers = draw["qualifiers"]
    if draw["group_stage"]:
        relevant = qualifiers or 1
        two_groups = len(placement) >= 6
        ranks = {}
        for label, teams in (
            (("A", placement[::4] + placement[3::4]), ("B", placement[1::4] + placement[2::4]))
            if two_groups
            else (("A", placement),)
        ):
            groups[label], ranks[label] = _rank_group(label, teams, relevant, fixtures, scores)
        if not draw["knockout_stage"]:
            return TournamentProjection(fixtures, groups, ranks["A"][0].team)
        group_a = ranks["A"]
        if not two_groups:
            slots = [group_a[rank - 1] for rank in _seed_order(qualifiers)]
        else:
            group_b = ranks["B"]
            if qualifiers == 1:
                slots = [group_a[0], group_b[0]]
            elif qualifiers == 2:
                slots = [group_a[0], group_b[1], group_b[0], group_a[1]]
            else:
                slots = [
                    group_a[0],
                    group_b[3],
                    group_b[1],
                    group_a[2],
                    group_b[0],
                    group_a[3],
                    group_a[1],
                    group_b[2],
                ]
    else:
        slots = [Slot(placement[rank - 1]) for rank in _seed_order(len(placement))]

    while len(slots) > 1:
        next_round = []
        for index in range(0, len(slots), 2):
            a, b = slots[index : index + 2]
            key = f"knockout-{len(slots) // 2}-{index // 2 + 1}"
            dependencies = a.dependencies | b.dependencies
            result = scores.get(key)
            score = result.against(a.team, b.team) if result else None
            match = Fixture(key, "knockout", a.team, b.team, score, dependencies)
            fixtures[key] = match
            next_round.append(Slot(match.winner, dependencies | {key}))
        slots = next_round
    champion = slots[0].team
    return TournamentProjection(fixtures, groups, champion)
