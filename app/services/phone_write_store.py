"""Write-path persistence adapters for the phone API."""

from __future__ import annotations

import hashlib
import json
import shelve
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from string import capwords
from typing import Literal, Mapping, Sequence, cast
from uuid import uuid4

import trueskill
from odds import playerLevel

from services.analytics import (
    build_analytics_from_records,
    build_public_h2h_from_records,
)
from services.domain_models import (
    EloRating,
    MatchLifecycleResult,
    MatchMode,
    MatchPlayerPayload,
    MatchRecord,
    MatchWriteResult,
    PlayerRating,
    RatingPayload,
    RatingSystem,
    TournamentFixtureRef,
    validate_match_mode,
    validate_rating_system,
    validate_scope,
)
from services.elo import replay_elo_from_records
from services.match_history import (
    append_match_history,
    elo_leaderboard_from_records,
    match_counts_since,
    query_player_profile_from_records,
    query_player_stats_from_records,
    query_rating_snapshots_from_records,
    query_team_h2h_from_records,
    records_in_scope,
    replay_ratings_and_snapshots_from_records,
    replay_ratings_from_records,
    replay_scope_elo_ratings,
    replay_scope_ratings,
)
from services.match_history import query_h2h as shelve_query_h2h
from services.match_history import query_player_profile as shelve_query_player_profile
from services.match_history import query_player_stats as shelve_query_player_stats
from services.match_history import query_rating_snapshots as shelve_query_rating_snapshots
from services.match_history import query_team_h2h as shelve_query_team_h2h
from services.match_log import append_match_log
from services.match_service import calculate_rating_update
from services.neon_data_safety import check_neon_readiness
from services.store_contracts import (
    BaseWriteStore,
    LifecycleConflict,
    MatchIdempotencyMismatch,
    ReplayParityError,
    WriteStoreConfig,
)
from services.tournament_workflow import (
    TournamentAction,
    TournamentEntry,
    TournamentNotFound,
    enrolled,
    guard_correction,
    guard_player_deletion,
    new_preview,
    project_tournament_views,
    require_scoreable,
    tournament_view,
    transition,
)

RATING_TOLERANCE = 1e-9
# How long a player stays "checked in" for lineup assignment on the durable
# (Neon) presence store before it expires automatically. This bounds
# staleness if someone forgets to check out, without requiring a background
# sweeper: every read filters `expires_at > NOW()`.
PRESENCE_TTL_SECONDS = 8 * 60 * 60


def _ratings_match(left: PlayerRating, right: PlayerRating) -> bool:
    return all(
        abs(left_rating.mu - right_rating.mu) <= RATING_TOLERANCE
        and abs(left_rating.sigma - right_rating.sigma) <= RATING_TOLERANCE
        for left_rating, right_rating in zip(left, right)
    )


def _record_involves_player(record: MatchRecord, player_name: str) -> bool:
    team1 = [str(name).lower() for name in record.get("team1", [])]
    team2 = [str(name).lower() for name in record.get("team2", [])]
    return player_name in team1 or player_name in team2


@dataclass
class _AdminPlayerStats:
    active_match_count: int = 0
    voided_match_count: int = 0
    last_active_at: str | None = None
    last_any_at: str | None = None


def _parse_match_status(value: str) -> Literal["active", "voided"]:
    if value == "active":
        return "active"
    if value == "voided":
        return "voided"
    raise ValueError("target status must be active or voided")


def _build_admin_player_summaries(
    players: Mapping[str, PlayerRating],
    records: Sequence[MatchRecord],
) -> list[dict[str, object]]:
    stats: dict[str, _AdminPlayerStats] = {name: _AdminPlayerStats() for name in players}
    for record in records:
        status = record.get("status", "active")
        timestamp = str(record.get("timestamp", "") or "") or None
        participants = {
            str(name).lower()
            for name in list(record.get("team1", [])) + list(record.get("team2", []))
        }
        for name in participants:
            bucket = stats.get(name)
            if bucket is None:
                continue
            if status == "active":
                bucket.active_match_count += 1
                if timestamp and (
                    bucket.last_active_at is None or timestamp > bucket.last_active_at
                ):
                    bucket.last_active_at = timestamp
            else:
                bucket.voided_match_count += 1
            if timestamp and (bucket.last_any_at is None or timestamp > bucket.last_any_at):
                bucket.last_any_at = timestamp

    ranked_items: list[tuple[tuple[int, int, str, str], dict[str, object]]] = []
    for name, rating in players.items():
        bucket = stats[name]
        active_count = bucket.active_match_count
        voided_count = bucket.voided_match_count
        total_count = active_count + voided_count
        last_match_at = bucket.last_active_at or bucket.last_any_at
        sort_key = (
            0 if total_count == 0 else 1,
            0 if active_count == 0 else 1,
            last_match_at or "",
            name,
        )
        ranked_items.append(
            (
                sort_key,
                {
                    "name": name,
                    "display_name": capwords(name),
                    "active_match_count": active_count,
                    "voided_match_count": voided_count,
                    "total_match_count": total_count,
                    "last_match_at": last_match_at,
                    "level": round(playerLevel(rating), 2),
                    "offense_level": round(trueskill.expose(rating[0]), 2),
                    "defense_level": round(trueskill.expose(rating[1]), 2),
                    "offense_mu": round(rating[0].mu, 2),
                    "offense_sigma": round(rating[0].sigma, 2),
                    "defense_mu": round(rating[1].mu, 2),
                    "defense_sigma": round(rating[1].sigma, 2),
                },
            )
        )

    ranked_items.sort(key=lambda entry: entry[0])
    return [item for _, item in ranked_items]


def _deletion_state_hash(
    player_name: str,
    players: Mapping[str, PlayerRating],
    baselines: Mapping[str, PlayerRating],
    ordered_records: Sequence[MatchRecord],
) -> str:
    payload = {
        "player": player_name,
        "players": {
            name: [
                float(rating[0].mu),
                float(rating[0].sigma),
                float(rating[1].mu),
                float(rating[1].sigma),
            ]
            for name, rating in sorted(players.items())
        },
        "baselines": {
            name: [
                float(rating[0].mu),
                float(rating[0].sigma),
                float(rating[1].mu),
                float(rating[1].sigma),
            ]
            for name, rating in sorted(baselines.items())
        },
        "matches": [
            [
                str(record.get("id", "")),
                str(record.get("status", "active")),
                int(record.get("version", 1)),
                [str(n).lower() for n in record.get("team1", [])],
                [str(n).lower() for n in record.get("team2", [])],
                int(record.get("score1", 0)),
                int(record.get("score2", 0)),
            ]
            for record in ordered_records
        ],
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _compute_deletion_preview(
    player_name: str,
    players: Mapping[str, PlayerRating],
    baselines: Mapping[str, PlayerRating],
    ordered_records: Sequence[MatchRecord],
) -> dict[str, object]:
    to_delete = [r for r in ordered_records if _record_involves_player(r, player_name)]
    remaining = [r for r in ordered_records if not _record_involves_player(r, player_name)]
    active_to_delete = [r for r in to_delete if r.get("status", "active") == "active"]
    voided_to_delete = [r for r in to_delete if r.get("status", "active") != "active"]

    remaining_baselines = {
        name: rating for name, rating in baselines.items() if name != player_name
    }
    projected_ratings, _ = replay_ratings_and_snapshots_from_records(remaining, remaining_baselines)

    affected_players: list[dict[str, object]] = []
    for name in sorted(remaining_baselines):
        current_rating = players[name]
        projected_rating = projected_ratings[name]
        if _ratings_match(current_rating, projected_rating):
            continue
        current_level = round(playerLevel(current_rating), 2)
        projected_level = round(playerLevel(projected_rating), 2)
        current_off = round(trueskill.expose(current_rating[0]), 2)
        projected_off = round(trueskill.expose(projected_rating[0]), 2)
        current_def = round(trueskill.expose(current_rating[1]), 2)
        projected_def = round(trueskill.expose(projected_rating[1]), 2)
        affected_players.append(
            {
                "name": name,
                "display_name": capwords(name),
                "current_level": current_level,
                "projected_level": projected_level,
                "level_delta": round(projected_level - current_level, 2),
                "current_offense_level": current_off,
                "projected_offense_level": projected_off,
                "offense_delta": round(projected_off - current_off, 2),
                "current_defense_level": current_def,
                "projected_defense_level": projected_def,
                "defense_delta": round(projected_def - current_def, 2),
                "current_offense_mu": round(current_rating[0].mu, 2),
                "projected_offense_mu": round(projected_rating[0].mu, 2),
                "current_defense_mu": round(current_rating[1].mu, 2),
                "projected_defense_mu": round(projected_rating[1].mu, 2),
            }
        )

    return {
        "player": player_name,
        "display_name": capwords(player_name),
        "active_matches_to_delete": len(active_to_delete),
        "voided_matches_to_delete": len(voided_to_delete),
        "total_matches_to_delete": len(to_delete),
        "affected_players": affected_players,
        "expected_state_hash": _deletion_state_hash(
            player_name, players, baselines, ordered_records
        ),
    }


class ShelveWriteStore(BaseWriteStore):
    uses_local_lock = True

    def __init__(self, db_dir: Path):
        self.db_dir = db_dir
        # Presence has no shelve-backed persistence: it mirrors the
        # long-standing in-process behavior of the phone API, where a
        # single long-running server process tracks who is "checked in"
        # for the lifetime of that process.
        self._active_presence: set[str] = set()

    def _playerdb_exists(self) -> bool:
        return any(self.db_dir.glob("playerdb*"))

    def readiness(self) -> dict[str, object]:
        if not self.db_dir.exists() or not self.db_dir.is_dir():
            return {"ok": False, "store": "shelve", "reason": "data_directory_unavailable"}
        try:
            self.list_player_keys()
        except Exception:
            return {"ok": False, "store": "shelve", "reason": "store_unavailable"}
        return {"ok": True, "store": "shelve"}

    def list_player_keys(self) -> list[str]:
        if not self._playerdb_exists():
            return []
        with shelve.open(str(self.db_dir / "playerdb")) as players:
            return sorted(players.keys())

    def get_player_ratings(self, names: Sequence[str]) -> dict[str, PlayerRating]:
        with shelve.open(str(self.db_dir / "playerdb")) as players:
            return {name: players[name] for name in names if name in players}

    def leaderboard_ratings(
        self, scope: str, system: RatingSystem = "trueskill"
    ) -> dict[str, PlayerRating] | dict[str, EloRating]:
        validate_rating_system(system)
        if system == "elo":
            return replay_scope_elo_ratings(self.db_dir, scope)
        if scope == "all":
            if not self._playerdb_exists():
                return {}
            with shelve.open(str(self.db_dir / "playerdb")) as players:
                return dict(players.items())
        return replay_scope_ratings(self.db_dir, scope)

    def query_match_counts(self, since: datetime) -> dict[str, int]:
        return match_counts_since(self._all_history_records().values(), since)

    def elo_leaderboard_data(self, scope: str) -> tuple[dict[str, EloRating], dict[str, int]]:
        return elo_leaderboard_from_records(self._active_shelve_records(), scope)

    def query_h2h(self, p1: str, p2: str) -> dict:
        return shelve_query_h2h(self.db_dir, p1, p2)

    def query_team_h2h(self, team1: Sequence[str], team2: Sequence[str]) -> dict:
        return shelve_query_team_h2h(self.db_dir, team1, team2)

    def query_player_stats(
        self, scope: str = "all", system: RatingSystem = "trueskill"
    ) -> dict[str, dict]:
        return shelve_query_player_stats(self.db_dir, scope, system=system)

    def query_player_profile(
        self,
        player: str,
        scope: str = "all",
        recent_limit: int = 5,
        system: RatingSystem = "trueskill",
    ) -> dict[str, object]:
        return shelve_query_player_profile(
            self.db_dir, player, scope=scope, recent_limit=recent_limit, system=system
        )

    def query_rating_snapshots(self, player: str, n: int = 10) -> list[dict]:
        return shelve_query_rating_snapshots(self.db_dir, player, n)

    def _active_shelve_records(self) -> list[MatchRecord]:
        records = self._all_history_records()
        return [
            records[match_id]
            for match_id in sorted(records)
            if records[match_id].get("status", "active") == "active"
        ]

    def query_analytics(
        self,
        scope: str = "all",
        system: RatingSystem = "trueskill",
        mode: MatchMode = "all",
    ) -> dict[str, object]:
        validate_scope(scope)
        validate_rating_system(system)
        validate_match_mode(mode)
        all_records = self._active_shelve_records()
        scoped_records = records_in_scope(all_records, scope)
        return build_analytics_from_records(
            all_records, scoped_records, scope=scope, system=system, mode=mode
        )

    def query_public_h2h(
        self,
        p1: str,
        p2: str,
        scope: str = "all",
        system: RatingSystem = "trueskill",
        mode: MatchMode = "all",
    ) -> dict[str, object]:
        validate_scope(scope)
        validate_rating_system(system)
        validate_match_mode(mode)
        all_records = self._active_shelve_records()
        scoped_records = records_in_scope(all_records, scope)
        return build_public_h2h_from_records(
            all_records, scoped_records, p1, p2, scope=scope, system=system, mode=mode
        )

    def list_match_events(self, match_id: str) -> list[dict[str, object]]:
        if not any(self.db_dir.glob("match_events*")):
            return []
        with shelve.open(str(self.db_dir / "match_events")) as events:
            matching = [
                dict(event) for event in events.values() if event.get("match_id") == match_id
            ]
        return sorted(
            matching,
            key=lambda event: (str(event.get("created_at", "")), str(event.get("id", ""))),
        )

    def list_match_lifecycle(
        self,
        limit: int = 50,
        include_voided: bool = True,
    ) -> list[dict[str, object]]:
        records = self._all_history_records()
        result: list[dict[str, object]] = []
        for match_id in reversed(sorted(records)):
            record = records[match_id]
            status = record.get("status", "active")
            if not include_voided and status != "active":
                continue
            result.append(
                {
                    "id": match_id,
                    "timestamp": record.get("timestamp", ""),
                    "team1": list(record.get("team1", [])),
                    "team2": list(record.get("team2", [])),
                    "score1": int(record.get("score1", 0)),
                    "score2": int(record.get("score2", 0)),
                    "status": status,
                    "version": int(record.get("version", 1)),
                    "submitted_by": record.get("submitted_by"),
                    "events": self.list_match_events(match_id),
                    **(
                        {"tournament_fixture": record["tournament_fixture"]}
                        if "tournament_fixture" in record
                        else {}
                    ),
                }
            )
            if len(result) >= limit:
                break
        return result

    def list_active_presence(self) -> list[str]:
        return sorted(self._active_presence)

    def set_presence(self, name: str, active: bool) -> None:
        if active:
            self._active_presence.add(name)
        else:
            self._active_presence.discard(name)

    def clear_presence(self) -> None:
        self._active_presence.clear()

    def add_player(self, player_name: str) -> dict[str, object]:
        db_path = self.db_dir / "playerdb"
        with shelve.open(str(db_path)) as players:
            if player_name in players:
                raise ValueError("player already exists")
            players[player_name] = (trueskill.Rating(), trueskill.Rating())

        with shelve.open(str(self.db_dir / "recentplayers")) as recent:
            names = recent.get("names", [])
            merged = [player_name] + [n for n in names if n != player_name]
            recent["names"] = merged

        with shelve.open(str(self.db_dir / "rating_baselines")) as baselines:
            baselines[player_name] = (trueskill.Rating(), trueskill.Rating())

        return {"ok": True, "name": player_name.title()}

    def submit_match(
        self,
        team1: list[str],
        team2: list[str],
        score1: int,
        score2: int,
        source: str,
        actor_subject: str = "legacy:shared-credential",
        idempotency_key: str | None = None,
        tournament_fixture: TournamentFixtureRef | None = None,
    ) -> MatchWriteResult:
        db_path = self.db_dir / "playerdb"
        logfile_path = self.db_dir / "logfile.log"
        winning_team = team1 if score1 > score2 else team2

        if idempotency_key and any(self.db_dir.glob("match_history*")):
            with shelve.open(str(self.db_dir / "match_history")) as history:
                for existing_id in history:
                    record = history[existing_id]
                    if record.get("idempotency_key") == idempotency_key:
                        if (
                            list(record["team1"]) != team1
                            or list(record["team2"]) != team2
                            or int(record["score1"]) != score1
                            or int(record["score2"]) != score2
                            or record.get("tournament_fixture") != tournament_fixture
                        ):
                            raise MatchIdempotencyMismatch(
                                "idempotency key was already used for another match"
                            )
                        return {
                            "ok": True,
                            "team1": list(record["team1"]),
                            "team2": list(record["team2"]),
                            "score1": int(record["score1"]),
                            "score2": int(record["score2"]),
                            "winner": list(record["winner"]),
                            "match_id": existing_id,
                        }

        if tournament_fixture is not None:
            if idempotency_key and any(self.db_dir.glob("match_events*")):
                with shelve.open(str(self.db_dir / "match_events"), flag="r") as events:
                    if any(event.get("request_id") == idempotency_key for event in events.values()):
                        raise LifecycleConflict(
                            "idempotency key was already used for a match event"
                        )
            require_scoreable(
                self._tournament_entry(tournament_fixture["tournament_id"]),
                self._all_history_records().values(),
                tournament_fixture["fixture_id"],
                team1,
                team2,
            )

        before_ratings: dict[str, PlayerRating] = {}
        match_id = None
        try:
            with shelve.open(str(db_path)) as players:
                before_ratings = {name: players[name] for name in team1 + team2}
                updated = calculate_rating_update(players, team1, team2, score1, score2)
                for name in team1 + team2:
                    players[name] = updated[name]
                after_ratings = {name: players[name] for name in team1 + team2}
            append_match_log(
                str(logfile_path),
                team1,
                team2,
                winning_team,
                before_ratings,
                after_ratings,
            )
            match_id = append_match_history(
                self.db_dir,
                team1,
                team2,
                winning_team,
                score1,
                score2,
                before_ratings,
                after_ratings,
                source=source,
                actor_subject=actor_subject,
                idempotency_key=idempotency_key,
                tournament_fixture=tournament_fixture,
            )
            with shelve.open(str(self.db_dir / "match_events")) as events:
                event_id = uuid4().hex
                events[event_id] = {
                    "id": event_id,
                    "match_id": match_id,
                    "event_type": "submit",
                    "actor_subject": actor_subject,
                    "reason": None,
                    "request_id": idempotency_key,
                    "from_status": None,
                    "to_status": "active",
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
        except Exception:
            if before_ratings:
                with shelve.open(str(db_path)) as players:
                    for name, rating in before_ratings.items():
                        players[name] = rating
            if match_id is not None:
                with shelve.open(str(self.db_dir / "match_history")) as history:
                    del history[match_id]
            raise

        return {
            "ok": True,
            "team1": team1,
            "team2": team2,
            "score1": score1,
            "score2": score2,
            "winner": winning_team,
            "match_id": match_id,
        }

    def _all_history_records(self) -> dict[str, MatchRecord]:
        if not any(self.db_dir.glob("match_history*")):
            return {}
        with shelve.open(str(self.db_dir / "match_history")) as history:
            return {match_id: history[match_id] for match_id in history}

    def _tournament_entries(self) -> list[TournamentEntry]:
        if not any(self.db_dir.glob("tournaments*")):
            return []
        with shelve.open(str(self.db_dir / "tournaments"), flag="r") as entries:
            return list(entries.values())

    def _tournament_entry(self, tournament_id: str) -> TournamentEntry:
        if not any(self.db_dir.glob("tournaments*")):
            raise TournamentNotFound(tournament_id)
        with shelve.open(str(self.db_dir / "tournaments"), flag="r") as entries:
            if tournament_id not in entries:
                raise TournamentNotFound(tournament_id)
            return entries[tournament_id]

    def preview_tournament(self, setup: dict[str, object]) -> dict[str, object]:
        ratings = self._read_all_players() if self._playerdb_exists() else {}
        entry = new_preview(ratings, setup)
        with shelve.open(str(self.db_dir / "tournaments")) as entries:
            entries[entry["id"]] = entry
        return tournament_view(entry, (), ratings=ratings)

    def change_tournament(
        self, tournament_id: str, action: TournamentAction, actor_subject: str
    ) -> dict[str, object] | None:
        entry = self._tournament_entry(tournament_id)
        records = self._all_history_records().values()
        updated = transition(entry, action, actor_subject, self.list_player_keys(), records)
        with shelve.open(str(self.db_dir / "tournaments")) as entries:
            if updated is None:
                del entries[tournament_id]
            elif updated != entry:
                entries[tournament_id] = updated
        if updated is None:
            return None
        return tournament_view(updated, records, ratings=self._read_all_players())

    def tournament_views(self, tournament_id: str | None = None) -> list[dict[str, object]]:
        entries = (
            self._tournament_entries()
            if tournament_id is None
            else [self._tournament_entry(tournament_id)]
        )
        ratings = self._read_all_players() if tournament_id is not None else None
        return project_tournament_views(
            entries,
            self._all_history_records().values(),
            summary=tournament_id is None,
            ratings=ratings,
        )

    def _baseline_ratings(
        self,
        records: dict[str, MatchRecord],
        current: dict[str, PlayerRating],
    ) -> dict[str, PlayerRating]:
        baselines = self._read_baseline_ratings_readonly(records, current)
        with shelve.open(str(self.db_dir / "rating_baselines")) as baseline_store:
            for name, rating in baselines.items():
                baseline_store[name] = rating
        return baselines

    def _replayed_local_ratings(
        self,
        records: dict[str, MatchRecord],
        current: dict[str, PlayerRating],
    ) -> dict[str, PlayerRating]:
        baselines = self._baseline_ratings(records, current)
        ordered = [records[match_id] for match_id in sorted(records)]
        return replay_ratings_from_records(ordered, baselines)

    def change_match_status(
        self,
        match_id: str,
        target_status: str,
        actor_subject: str,
        reason: str,
        request_id: str,
        expected_version: int | None = None,
    ) -> MatchLifecycleResult:
        normalized_status = _parse_match_status(target_status)

        with shelve.open(str(self.db_dir / "match_events")) as events:
            for event in events.values():
                if event.get("request_id") == request_id:
                    if event["match_id"] != match_id or event["to_status"] != normalized_status:
                        raise LifecycleConflict(
                            "request ID was already used for another lifecycle change"
                        )
                    record = self._all_history_records()[event["match_id"]]
                    return {
                        "match_id": event["match_id"],
                        "status": record.get("status", "active"),
                        "version": int(record.get("version", 1)),
                        "idempotent": True,
                    }

        records = self._all_history_records()
        if match_id not in records:
            raise KeyError(match_id)
        record = records[match_id]
        current_status = record.get("status", "active")
        current_version = int(record.get("version", 1))
        if expected_version is not None and expected_version != current_version:
            raise LifecycleConflict("match version changed")
        if current_status == normalized_status:
            raise LifecycleConflict(f"match is already {normalized_status}")

        if link := record.get("tournament_fixture"):
            guard_correction(
                self._tournament_entry(link["tournament_id"]),
                records.values(),
                link,
                record,
                normalized_status,
            )

        with shelve.open(str(self.db_dir / "playerdb")) as players:
            current = dict(players.items())
        replayed_before = self._replayed_local_ratings(records, current)
        if set(replayed_before) != set(current) or any(
            not _ratings_match(replayed_before[name], current[name]) for name in current
        ):
            raise ReplayParityError("materialized ratings do not match active history replay")

        updated_record: MatchRecord = {
            **record,
            "status": normalized_status,
            "version": current_version + 1,
        }
        records[match_id] = updated_record
        replayed_after = self._replayed_local_ratings(records, current)

        try:
            with shelve.open(str(self.db_dir / "playerdb")) as players:
                for name, rating in replayed_after.items():
                    players[name] = rating
            with shelve.open(str(self.db_dir / "match_history")) as history:
                history[match_id] = updated_record
            with shelve.open(str(self.db_dir / "match_events")) as events:
                event_id = uuid4().hex
                events[event_id] = {
                    "id": event_id,
                    "match_id": match_id,
                    "event_type": "restore" if normalized_status == "active" else "void",
                    "actor_subject": actor_subject,
                    "reason": reason,
                    "request_id": request_id,
                    "from_status": current_status,
                    "to_status": normalized_status,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
        except Exception:
            with shelve.open(str(self.db_dir / "playerdb")) as players:
                for name, rating in current.items():
                    players[name] = rating
            with shelve.open(str(self.db_dir / "match_history")) as history:
                history[match_id] = record
            raise

        return {
            "match_id": match_id,
            "status": normalized_status,
            "version": current_version + 1,
            "idempotent": False,
        }

    def _read_all_players(self) -> dict[str, PlayerRating]:
        if not self._playerdb_exists():
            return {}
        with shelve.open(str(self.db_dir / "playerdb")) as players:
            return dict(players.items())

    def _read_baseline_ratings_readonly(
        self,
        records: Mapping[str, MatchRecord],
        current: Mapping[str, PlayerRating],
    ) -> dict[str, PlayerRating]:
        baselines: dict[str, PlayerRating] = {}
        if any(self.db_dir.glob("rating_baselines*")):
            with shelve.open(str(self.db_dir / "rating_baselines")) as baseline_store:
                baselines = dict(baseline_store.items())
        missing = set(current) - set(baselines)
        for match_id in sorted(records):
            for player in records[match_id].get("players", []):
                name = player["name"].lower()
                if name not in missing:
                    continue
                before = player["before"]
                baselines[name] = (
                    trueskill.Rating(
                        mu=float(before["offense_mu"]),
                        sigma=float(before["offense_sigma"]),
                    ),
                    trueskill.Rating(
                        mu=float(before["defense_mu"]),
                        sigma=float(before["defense_sigma"]),
                    ),
                )
                missing.remove(name)
        for name in missing:
            baselines[name] = current[name]
        return baselines

    def list_admin_players(self) -> list[dict[str, object]]:
        players = self._read_all_players()
        records = self._all_history_records()
        ordered = [records[match_id] for match_id in sorted(records)]
        return _build_admin_player_summaries(players, ordered)

    def preview_player_deletion(self, player_name: str) -> dict[str, object]:
        player_name = player_name.strip().lower()
        players = self._read_all_players()
        if player_name not in players:
            raise KeyError(player_name)
        guard_player_deletion(self._tournament_entries(), player_name)
        records = self._all_history_records()
        ordered = [records[match_id] for match_id in sorted(records)]
        baselines = self._read_baseline_ratings_readonly(records, players)
        return _compute_deletion_preview(player_name, players, baselines, ordered)

    def delete_player(
        self,
        player_name: str,
        *,
        actor_subject: str,
        reason: str,
        request_id: str,
        expected_state_hash: str,
    ) -> dict[str, object]:
        player_name = player_name.strip().lower()

        if any(self.db_dir.glob("player_events*")):
            with shelve.open(str(self.db_dir / "player_events")) as events:
                for event in events.values():
                    if event.get("request_id") == request_id:
                        if event.get("player_name") != player_name:
                            raise LifecycleConflict(
                                "request ID was already used for another player deletion"
                            )
                        deleted_ids = list(event.get("deleted_match_ids", []))
                        return {
                            "player": player_name,
                            "display_name": capwords(player_name),
                            "deleted_match_count": int(
                                event.get("deleted_match_count", len(deleted_ids))
                            ),
                            "deleted_match_ids": deleted_ids,
                            "idempotent": True,
                        }

        current_players = self._read_all_players()
        if player_name not in current_players:
            raise KeyError(player_name)
        guard_player_deletion(self._tournament_entries(), player_name)

        records = self._all_history_records()
        ordered_ids = sorted(records)
        ordered_records = [records[match_id] for match_id in ordered_ids]
        baselines = self._read_baseline_ratings_readonly(records, current_players)

        replayed_before = replay_ratings_from_records(ordered_records, baselines)
        if set(replayed_before) != set(current_players) or any(
            not _ratings_match(replayed_before[name], current_players[name])
            for name in current_players
        ):
            raise ReplayParityError("materialized ratings do not match active history replay")

        actual_hash = _deletion_state_hash(player_name, current_players, baselines, ordered_records)
        if expected_state_hash != actual_hash:
            raise LifecycleConflict("player deletion preview is stale; refresh and retry")

        deleted_match_ids = [
            match_id
            for match_id in ordered_ids
            if _record_involves_player(records[match_id], player_name)
        ]
        deleted_match_id_set = set(deleted_match_ids)
        remaining_records = [
            records[match_id] for match_id in ordered_ids if match_id not in deleted_match_id_set
        ]
        remaining_baselines = {
            name: rating for name, rating in baselines.items() if name != player_name
        }
        replayed_ratings, replayed_snapshots = replay_ratings_and_snapshots_from_records(
            remaining_records, remaining_baselines
        )

        # Capture pre-mutation snapshots for rollback on partial failure.
        had_baselines = any(self.db_dir.glob("rating_baselines*"))
        previous_baselines: dict[str, PlayerRating] = {}
        if had_baselines:
            with shelve.open(str(self.db_dir / "rating_baselines")) as baseline_store:
                previous_baselines = dict(baseline_store.items())

        had_recent = any(self.db_dir.glob("recentplayers*"))
        previous_recent: list[str] | None = None
        if had_recent:
            with shelve.open(str(self.db_dir / "recentplayers")) as recent_store:
                if "names" in recent_store:
                    previous_recent = list(recent_store["names"])

        had_history = any(self.db_dir.glob("match_history*"))
        had_match_events = any(self.db_dir.glob("match_events*"))
        previous_match_events: dict[str, dict[str, object]] = {}
        if had_match_events:
            with shelve.open(str(self.db_dir / "match_events")) as event_store:
                previous_match_events = dict(event_store.items())

        previous_presence = set(self._active_presence)

        try:
            with shelve.open(str(self.db_dir / "playerdb")) as players:
                if player_name in players:
                    del players[player_name]
                for name, rating in replayed_ratings.items():
                    players[name] = rating

            with shelve.open(str(self.db_dir / "rating_baselines")) as baseline_store:
                if player_name in baseline_store:
                    del baseline_store[player_name]
                for name, rating in remaining_baselines.items():
                    baseline_store[name] = rating

            if had_recent:
                with shelve.open(str(self.db_dir / "recentplayers")) as recent_store:
                    names = list(recent_store.get("names", []))
                    recent_store["names"] = [n for n in names if n != player_name]

            if had_history:
                with shelve.open(str(self.db_dir / "match_history")) as history:
                    for match_id in deleted_match_ids:
                        if match_id in history:
                            del history[match_id]
                    for match_id, snapshot in replayed_snapshots.items():
                        updated_record = dict(records[match_id])
                        updated_record["players"] = snapshot
                        history[match_id] = updated_record

            if had_match_events and deleted_match_id_set:
                with shelve.open(str(self.db_dir / "match_events")) as event_store:
                    keys_to_delete = [
                        key
                        for key, event in event_store.items()
                        if event.get("match_id") in deleted_match_id_set
                    ]
                    for key in keys_to_delete:
                        del event_store[key]

            self._active_presence.discard(player_name)

            with shelve.open(str(self.db_dir / "player_events")) as event_store:
                event_id = uuid4().hex
                event_store[event_id] = {
                    "id": event_id,
                    "player_name": player_name,
                    "event_type": "delete",
                    "actor_subject": actor_subject,
                    "reason": reason,
                    "request_id": request_id,
                    "deleted_match_count": len(deleted_match_ids),
                    "deleted_match_ids": deleted_match_ids,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
        except Exception:
            self._active_presence = previous_presence
            with shelve.open(str(self.db_dir / "playerdb")) as players:
                players.clear()
                for name, rating in current_players.items():
                    players[name] = rating
            if had_baselines:
                with shelve.open(str(self.db_dir / "rating_baselines")) as baseline_store:
                    baseline_store.clear()
                    for name, rating in previous_baselines.items():
                        baseline_store[name] = rating
            else:
                for path in self.db_dir.glob("rating_baselines*"):
                    path.unlink(missing_ok=True)
            if had_recent and previous_recent is not None:
                with shelve.open(str(self.db_dir / "recentplayers")) as recent_store:
                    recent_store["names"] = previous_recent
            if had_history:
                with shelve.open(str(self.db_dir / "match_history")) as history:
                    history.clear()
                    for match_id, record in records.items():
                        history[match_id] = record
            if had_match_events:
                with shelve.open(str(self.db_dir / "match_events")) as event_store:
                    event_store.clear()
                    for key, event in previous_match_events.items():
                        event_store[key] = event
            raise

        return {
            "player": player_name,
            "display_name": capwords(player_name),
            "deleted_match_count": len(deleted_match_ids),
            "deleted_match_ids": deleted_match_ids,
            "idempotent": False,
        }


class NeonWriteStore(BaseWriteStore):
    uses_local_lock = False

    def __init__(self, database_url: str):
        self.database_url = database_url
        try:
            import psycopg
        except ModuleNotFoundError as exc:
            raise RuntimeError("psycopg is required for Neon write store") from exc
        self._psycopg = psycopg

    def _connect(self):
        return self._psycopg.connect(self.database_url, autocommit=False)

    def readiness(self) -> dict[str, object]:
        return check_neon_readiness(self.database_url)

    @staticmethod
    def _tournament_entry(cur, tournament_id: str) -> TournamentEntry:
        cur.execute("SELECT entry FROM tournaments WHERE id = %s", (tournament_id,))
        row = cur.fetchone()
        if row is None:
            raise TournamentNotFound(tournament_id)
        return row[0]

    def _tournament_records(self, cur, tournament_ids: list[str]) -> list[MatchRecord]:
        if not tournament_ids:
            return []
        cur.execute(
            """
            SELECT id, status, version, submitted_by, idempotency_key, record_payload
            FROM match_history
            WHERE status = 'active'
              AND record_payload ? 'tournament_fixture'
              AND record_payload -> 'tournament_fixture' ->> 'tournament_id' = ANY(%s)
            """,
            (tournament_ids,),
        )
        return self._decode_history_rows(cur.fetchall())

    def _transaction_ratings_for_players(self, cur, names: set[str]) -> dict[str, PlayerRating]:
        if not names:
            return {}
        cur.execute(
            """
            SELECT name, offense_mu, offense_sigma, defense_mu, defense_sigma
            FROM players
            WHERE name = ANY(%s)
            ORDER BY name
            """,
            (sorted(names),),
        )
        return self._ratings_from_rows(cur.fetchall())

    def preview_tournament(self, setup: dict[str, object]) -> dict[str, object]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('fusball-rating-replay'))")
            ratings = self._transaction_ratings(cur)
            entry = new_preview(ratings, setup)
            cur.execute(
                "INSERT INTO tournaments (id, entry) VALUES (%s, %s::jsonb)",
                (entry["id"], json.dumps(entry)),
            )
        return tournament_view(entry, (), ratings=ratings)

    def change_tournament(
        self, tournament_id: str, action: TournamentAction, actor_subject: str
    ) -> dict[str, object] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('fusball-rating-replay'))")
            entry = self._tournament_entry(cur, tournament_id)
            players = []
            if entry["state"] == "draft" and action == "confirm":
                cur.execute("SELECT name FROM players")
                players = [row[0] for row in cur.fetchall()]
            records = self._tournament_records(cur, [tournament_id])
            updated = transition(entry, action, actor_subject, players, records)
            if updated is None:
                cur.execute("DELETE FROM tournaments WHERE id = %s", (tournament_id,))
            elif updated != entry:
                cur.execute(
                    "UPDATE tournaments SET entry = %s::jsonb WHERE id = %s",
                    (json.dumps(updated), tournament_id),
                )
            ratings = (
                self._transaction_ratings_for_players(cur, enrolled(updated))
                if updated is not None
                else None
            )
        return None if updated is None else tournament_view(updated, records, ratings=ratings)

    def tournament_views(self, tournament_id: str | None = None) -> list[dict[str, object]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if tournament_id is None:
                cur.execute(
                    "SELECT entry FROM tournaments WHERE entry ->> 'state' <> 'draft' "
                    "ORDER BY entry ->> 'confirmed_at' DESC, id"
                )
                entries: list[TournamentEntry] = [row[0] for row in cur.fetchall()]
                ratings: dict[str, PlayerRating] | None = None
            else:
                entry = self._tournament_entry(cur, tournament_id)
                entries = [entry] if entry["state"] != "draft" else []
                ratings = (
                    self._transaction_ratings_for_players(cur, enrolled(entries[0]))
                    if entries
                    else None
                )
            records = self._tournament_records(cur, [entry["id"] for entry in entries])
        return project_tournament_views(
            entries, records, summary=tournament_id is None, ratings=ratings
        )

    @staticmethod
    def _guard_tournament_participant(cur, player_name: str) -> None:
        cur.execute(
            """
            SELECT 1 FROM tournaments
            WHERE entry ->> 'state' <> 'draft' AND entry -> 'draw' -> 'teams' @> %s::jsonb
            LIMIT 1
            """,
            (json.dumps([{"players": [player_name]}]),),
        )
        if cur.fetchone() is not None:
            raise LifecycleConflict(
                "Player is enrolled in a confirmed tournament and cannot be deleted."
            )

    def list_player_keys(self) -> list[str]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT name FROM players ORDER BY name")
                return [row[0] for row in cur.fetchall()]

    def get_player_ratings(self, names: Sequence[str]) -> dict[str, PlayerRating]:
        if not names:
            return {}
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT name, offense_mu, offense_sigma, defense_mu, defense_sigma
                    FROM players
                    WHERE name = ANY(%s)
                    """,
                    (list(names),),
                )
                rows = cur.fetchall()

        ratings: dict[str, PlayerRating] = {}
        for name, o_mu, o_sigma, d_mu, d_sigma in rows:
            ratings[name] = (
                trueskill.Rating(mu=float(o_mu), sigma=float(o_sigma)),
                trueskill.Rating(mu=float(d_mu), sigma=float(d_sigma)),
            )
        return ratings

    def leaderboard_ratings(
        self, scope: str, system: RatingSystem = "trueskill"
    ) -> dict[str, PlayerRating] | dict[str, EloRating]:
        validate_rating_system(system)
        if system == "elo":
            return replay_elo_from_records(self._records_for_scope(scope))
        if scope == "all":
            keys = self.list_player_keys()
            return self.get_player_ratings(keys)

        return replay_ratings_from_records(self._records_for_scope(scope))

    def _history_records(self) -> list[MatchRecord]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, status, version, submitted_by, idempotency_key,
                           record_payload
                    FROM match_history
                    ORDER BY ts ASC, id ASC
                    """
                )
                rows = cur.fetchall()

        return [
            record
            for record in self._decode_history_rows(rows)
            if record.get("status", "active") == "active"
        ]

    def elo_leaderboard_data(self, scope: str) -> tuple[dict[str, EloRating], dict[str, int]]:
        return elo_leaderboard_from_records(self._history_records(), scope)

    @staticmethod
    def _decode_history_rows(rows) -> list[MatchRecord]:
        records: list[MatchRecord] = []
        for match_id, status, version, submitted_by, idempotency_key, payload in rows:
            if isinstance(payload, str):
                try:
                    parsed = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    record = parsed
                else:
                    continue
            elif isinstance(payload, dict):
                record = payload
            else:
                continue
            record = dict(record)
            record["id"] = str(match_id)
            record["status"] = str(status)
            record["version"] = int(version)
            if submitted_by:
                record["submitted_by"] = str(submitted_by)
            if idempotency_key:
                record["idempotency_key"] = str(idempotency_key)
            records.append(cast(MatchRecord, record))
        return records

    @staticmethod
    def _ratings_from_rows(rows) -> dict[str, PlayerRating]:
        return {
            str(name): (
                trueskill.Rating(mu=float(o_mu), sigma=float(o_sigma)),
                trueskill.Rating(mu=float(d_mu), sigma=float(d_sigma)),
            )
            for name, o_mu, o_sigma, d_mu, d_sigma in rows
        }

    def _transaction_ratings(self, cur) -> dict[str, PlayerRating]:
        cur.execute(
            """
            SELECT name, offense_mu, offense_sigma, defense_mu, defense_sigma
            FROM players
            ORDER BY name
            """
        )
        return self._ratings_from_rows(cur.fetchall())

    def _transaction_baselines(self, cur) -> dict[str, PlayerRating]:
        cur.execute(
            """
            SELECT player_name, offense_mu, offense_sigma,
                   defense_mu, defense_sigma
            FROM rating_baselines
            ORDER BY player_name
            """
        )
        return self._ratings_from_rows(cur.fetchall())

    def _transaction_history(self, cur) -> list[MatchRecord]:
        cur.execute(
            """
            SELECT id, status, version, submitted_by, idempotency_key,
                   record_payload
            FROM match_history
            ORDER BY ts ASC, id ASC
            """
        )
        return self._decode_history_rows(cur.fetchall())

    def _load_transaction_replay_state(
        self,
        cur,
        *,
        current: dict[str, PlayerRating] | None = None,
    ) -> tuple[dict[str, PlayerRating], dict[str, PlayerRating], list[MatchRecord]]:
        players = current if current is not None else self._transaction_ratings(cur)
        baselines = self._transaction_baselines(cur)
        if set(baselines) != set(players):
            missing = sorted(set(players) - set(baselines))
            extra = sorted(set(baselines) - set(players))
            raise ReplayParityError(
                f"rating baseline coverage mismatch; missing={missing}, extra={extra}"
            )
        return players, baselines, self._transaction_history(cur)

    def _replayed_transaction_ratings(self, cur) -> dict[str, PlayerRating]:
        _, baselines, records = self._load_transaction_replay_state(cur)
        return replay_ratings_from_records(records, baselines)

    def _assert_transaction_replay_parity(
        self,
        cur,
        *,
        current: dict[str, PlayerRating] | None = None,
    ) -> tuple[dict[str, PlayerRating], dict[str, PlayerRating], list[MatchRecord]]:
        players, baselines, records = self._load_transaction_replay_state(cur, current=current)
        replayed = replay_ratings_from_records(records, baselines)
        if set(replayed) != set(players):
            raise ReplayParityError("replayed player set does not match materialized players")
        mismatched = [name for name in players if not _ratings_match(players[name], replayed[name])]
        if mismatched:
            raise ReplayParityError(
                f"materialized ratings do not match active history replay: {mismatched}"
            )
        return players, baselines, records

    @staticmethod
    def _write_transaction_ratings(cur, ratings: dict[str, PlayerRating]) -> None:
        for name, rating in ratings.items():
            cur.execute(
                """
                UPDATE players
                SET offense_mu = %s,
                    offense_sigma = %s,
                    defense_mu = %s,
                    defense_sigma = %s,
                    updated_at = NOW()
                WHERE name = %s
                """,
                (
                    float(rating[0].mu),
                    float(rating[0].sigma),
                    float(rating[1].mu),
                    float(rating[1].sigma),
                    name,
                ),
            )

    def _records_for_scope(self, scope: str) -> list[MatchRecord]:
        return records_in_scope(self._history_records(), scope)

    def query_match_counts(self, since: datetime) -> dict[str, int]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, status, version, submitted_by, idempotency_key,
                           record_payload
                    FROM match_history
                    WHERE status = 'active' AND ts >= %s
                    """,
                    (since,),
                )
                records = self._decode_history_rows(cur.fetchall())
        return match_counts_since(records, since)

    def query_h2h(self, p1: str, p2: str) -> dict:
        p1, p2 = p1.lower(), p2.lower()
        p1_wins = p2_wins = draws = count = 0
        last_match: str | None = None

        for record in self._history_records():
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

    def query_team_h2h(self, team1: Sequence[str], team2: Sequence[str]) -> dict:
        return query_team_h2h_from_records(self._history_records(), team1, team2)

    def query_player_stats(
        self, scope: str = "all", system: RatingSystem = "trueskill"
    ) -> dict[str, dict]:
        if scope not in {"all", "this_quarter", "this_month", "this_week"}:
            raise ValueError(f"unsupported scope: {scope}")
        validate_rating_system(system)

        all_records = self._history_records()
        scoped_records = records_in_scope(all_records, scope)
        return query_player_stats_from_records(all_records, scoped_records, system=system)

    def query_player_profile(
        self,
        player: str,
        scope: str = "all",
        recent_limit: int = 5,
        system: RatingSystem = "trueskill",
    ) -> dict[str, object]:
        if scope not in {"all", "this_quarter", "this_month", "this_week"}:
            raise ValueError(f"unsupported scope: {scope}")
        validate_rating_system(system)
        all_records = self._history_records()
        scoped_records = records_in_scope(all_records, scope)
        return query_player_profile_from_records(
            all_records, scoped_records, player, recent_limit=recent_limit, system=system
        )

    def query_rating_snapshots(self, player: str, n: int = 10) -> list[dict]:
        return query_rating_snapshots_from_records(self._history_records(), player, n)

    def query_analytics(
        self,
        scope: str = "all",
        system: RatingSystem = "trueskill",
        mode: MatchMode = "all",
    ) -> dict[str, object]:
        validate_scope(scope)
        validate_rating_system(system)
        validate_match_mode(mode)
        all_records = self._history_records()
        scoped_records = records_in_scope(all_records, scope)
        return build_analytics_from_records(
            all_records, scoped_records, scope=scope, system=system, mode=mode
        )

    def query_public_h2h(
        self,
        p1: str,
        p2: str,
        scope: str = "all",
        system: RatingSystem = "trueskill",
        mode: MatchMode = "all",
    ) -> dict[str, object]:
        validate_scope(scope)
        validate_rating_system(system)
        validate_match_mode(mode)
        all_records = self._history_records()
        scoped_records = records_in_scope(all_records, scope)
        return build_public_h2h_from_records(
            all_records, scoped_records, p1, p2, scope=scope, system=system, mode=mode
        )

    def list_match_events(self, match_id: str) -> list[dict[str, object]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, event_type, actor_subject, reason, request_id,
                           from_status, to_status, created_at
                    FROM match_events
                    WHERE match_id = %s
                    ORDER BY created_at ASC, id ASC
                    """,
                    (match_id,),
                )
                rows = cur.fetchall()
        return [
            {
                "id": str(event_id),
                "event_type": str(event_type),
                "actor_subject": str(actor_subject),
                "reason": reason,
                "request_id": request_id,
                "from_status": from_status,
                "to_status": str(to_status),
                "created_at": created_at.isoformat(),
            }
            for (
                event_id,
                event_type,
                actor_subject,
                reason,
                request_id,
                from_status,
                to_status,
                created_at,
            ) in rows
        ]

    def list_match_lifecycle(
        self,
        limit: int = 50,
        include_voided: bool = True,
    ) -> list[dict[str, object]]:
        where = "" if include_voided else "WHERE status = 'active'"
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT id, status, version, submitted_by, idempotency_key,
                           record_payload
                    FROM match_history
                    {where}
                    ORDER BY ts DESC, id DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                records = self._decode_history_rows(cur.fetchall())

            match_ids = [record["id"] for record in records]
            events_by_match = self._list_match_events_for_ids(conn, match_ids)

        return [
            {
                "id": record["id"],
                "timestamp": record.get("timestamp", ""),
                "team1": list(record.get("team1", [])),
                "team2": list(record.get("team2", [])),
                "score1": int(record.get("score1", 0)),
                "score2": int(record.get("score2", 0)),
                "status": record.get("status", "active"),
                "version": int(record.get("version", 1)),
                "submitted_by": record.get("submitted_by"),
                "events": events_by_match.get(record["id"], []),
                **(
                    {"tournament_fixture": record["tournament_fixture"]}
                    if "tournament_fixture" in record
                    else {}
                ),
            }
            for record in records
        ]

    @staticmethod
    def _list_match_events_for_ids(
        conn, match_ids: list[str]
    ) -> dict[str, list[dict[str, object]]]:
        """Batch-load lifecycle events for many matches in a single query.

        `list_match_lifecycle` previously called `list_match_events` once per
        match (each opening its own connection), an N+1 query pattern that
        scales linearly with the requested page size. Loading every match's
        events in one round trip keeps the admin match list query count
        constant regardless of `limit`.
        """
        grouped: dict[str, list[dict[str, object]]] = {match_id: [] for match_id in match_ids}
        if not match_ids:
            return grouped

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT match_id, id, event_type, actor_subject, reason, request_id,
                       from_status, to_status, created_at
                FROM match_events
                WHERE match_id = ANY(%s)
                ORDER BY match_id, created_at ASC, id ASC
                """,
                (match_ids,),
            )
            rows = cur.fetchall()

        for (
            match_id,
            event_id,
            event_type,
            actor_subject,
            reason,
            request_id,
            from_status,
            to_status,
            created_at,
        ) in rows:
            grouped.setdefault(str(match_id), []).append(
                {
                    "id": str(event_id),
                    "event_type": str(event_type),
                    "actor_subject": str(actor_subject),
                    "reason": reason,
                    "request_id": request_id,
                    "from_status": from_status,
                    "to_status": str(to_status),
                    "created_at": created_at.isoformat(),
                }
            )
        return grouped

    def list_active_presence(self) -> list[str]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT player_name FROM player_presence WHERE expires_at > NOW() "
                    "ORDER BY player_name"
                )
                return [row[0] for row in cur.fetchall()]

    def set_presence(self, name: str, active: bool) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                if active:
                    cur.execute(
                        """
                        INSERT INTO player_presence (player_name, marked_active_at, expires_at)
                        VALUES (%s, NOW(), NOW() + %s * INTERVAL '1 second')
                        ON CONFLICT (player_name) DO UPDATE
                        SET marked_active_at = NOW(),
                            expires_at = NOW() + %s * INTERVAL '1 second'
                        """,
                        (name, PRESENCE_TTL_SECONDS, PRESENCE_TTL_SECONDS),
                    )
                else:
                    cur.execute(
                        "DELETE FROM player_presence WHERE player_name = %s",
                        (name,),
                    )
            conn.commit()

    def clear_presence(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM player_presence")
            conn.commit()

    def add_player(self, player_name: str) -> dict[str, object]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('fusball-rating-replay'))")
                cur.execute("SELECT 1 FROM players WHERE name = %s", (player_name,))
                if cur.fetchone():
                    raise ValueError("player already exists")

                offense = trueskill.Rating()
                defense = trueskill.Rating()
                cur.execute(
                    """
                    INSERT INTO players (
                        name, offense_mu, offense_sigma,
                        defense_mu, defense_sigma, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, NOW())
                    """,
                    (player_name, offense.mu, offense.sigma, defense.mu, defense.sigma),
                )
                cur.execute(
                    """
                    INSERT INTO rating_baselines (
                        player_name, offense_mu, offense_sigma,
                        defense_mu, defense_sigma, source
                    )
                    VALUES (%s, %s, %s, %s, %s, 'player_creation')
                    ON CONFLICT (player_name) DO NOTHING
                    """,
                    (player_name, offense.mu, offense.sigma, defense.mu, defense.sigma),
                )

                cur.execute("SELECT name FROM recent_players ORDER BY position")
                existing = [row[0] for row in cur.fetchall()]
                merged = [player_name] + [name for name in existing if name != player_name]
                cur.execute("DELETE FROM recent_players")
                for index, name in enumerate(merged, start=1):
                    cur.execute(
                        "INSERT INTO recent_players (position, name) VALUES (%s, %s)",
                        (index, name),
                    )

            conn.commit()

        return {"ok": True, "name": player_name.title()}

    @staticmethod
    def _rating_payload(rating: PlayerRating) -> RatingPayload:
        return {
            "offense_mu": float(rating[0].mu),
            "offense_sigma": float(rating[0].sigma),
            "defense_mu": float(rating[1].mu),
            "defense_sigma": float(rating[1].sigma),
        }

    def submit_match(
        self,
        team1: list[str],
        team2: list[str],
        score1: int,
        score2: int,
        source: str,
        actor_subject: str = "legacy:shared-credential",
        idempotency_key: str | None = None,
        tournament_fixture: TournamentFixtureRef | None = None,
    ) -> MatchWriteResult:
        winning_team = team1 if score1 > score2 else team2
        players_to_lock = team1 + team2

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('fusball-rating-replay'))")
                if idempotency_key:
                    cur.execute(
                        """
                        SELECT id, record_payload
                        FROM match_history
                        WHERE idempotency_key = %s
                        """,
                        (idempotency_key,),
                    )
                    existing = cur.fetchone()
                    if existing:
                        payload = dict(existing[1])
                        if (
                            list(payload["team1"]) != team1
                            or list(payload["team2"]) != team2
                            or int(payload["score1"]) != score1
                            or int(payload["score2"]) != score2
                            or payload.get("tournament_fixture") != tournament_fixture
                        ):
                            raise MatchIdempotencyMismatch(
                                "idempotency key was already used for another match"
                            )
                        return {
                            "ok": True,
                            "team1": list(payload["team1"]),
                            "team2": list(payload["team2"]),
                            "score1": int(payload["score1"]),
                            "score2": int(payload["score2"]),
                            "winner": list(payload["winner"]),
                            "match_id": str(existing[0]),
                        }

                if tournament_fixture is not None:
                    if idempotency_key:
                        cur.execute(
                            "SELECT 1 FROM match_events WHERE request_id = %s", (idempotency_key,)
                        )
                        if cur.fetchone() is not None:
                            raise LifecycleConflict(
                                "idempotency key was already used for a match event"
                            )
                    tournament_id = tournament_fixture["tournament_id"]
                    require_scoreable(
                        self._tournament_entry(cur, tournament_id),
                        self._tournament_records(cur, [tournament_id]),
                        tournament_fixture["fixture_id"],
                        team1,
                        team2,
                    )

                cur.execute(
                    """
                    SELECT name, offense_mu, offense_sigma, defense_mu, defense_sigma
                    FROM players
                    WHERE name = ANY(%s)
                    FOR UPDATE
                    """,
                    (players_to_lock,),
                )
                rows = cur.fetchall()
                if len(rows) != len(players_to_lock):
                    existing = {row[0] for row in rows}
                    missing = [name for name in players_to_lock if name not in existing]
                    raise ValueError(f"missing players: {', '.join(missing)}")

                current: dict[str, PlayerRating] = {}
                for name, o_mu, o_sigma, d_mu, d_sigma in rows:
                    current[name] = (
                        trueskill.Rating(mu=float(o_mu), sigma=float(o_sigma)),
                        trueskill.Rating(mu=float(d_mu), sigma=float(d_sigma)),
                    )

                before_ratings = {name: current[name] for name in players_to_lock}
                updated = calculate_rating_update(current, team1, team2, score1, score2)

                for name in players_to_lock:
                    rating = updated[name]
                    cur.execute(
                        """
                        UPDATE players
                        SET offense_mu = %s,
                            offense_sigma = %s,
                            defense_mu = %s,
                            defense_sigma = %s,
                            updated_at = NOW()
                        WHERE name = %s
                        """,
                        (
                            float(rating[0].mu),
                            float(rating[0].sigma),
                            float(rating[1].mu),
                            float(rating[1].sigma),
                            name,
                        ),
                    )

                after_ratings = {name: updated[name] for name in players_to_lock}
                timestamp_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                history_id = f"{timestamp_iso}_{uuid4().hex[:8]}"

                ordered_players = [name for name in players_to_lock]
                players_payload: list[MatchPlayerPayload] = []
                for name in ordered_players:
                    players_payload.append(
                        {
                            "name": name,
                            "before": self._rating_payload(before_ratings[name]),
                            "after": self._rating_payload(after_ratings[name]),
                        }
                    )

                record_payload: MatchRecord = {
                    "id": history_id,
                    "timestamp": timestamp_iso,
                    "source": source,
                    "team1": team1,
                    "team2": team2,
                    "winner": winning_team,
                    "score1": int(score1),
                    "score2": int(score2),
                    "players": players_payload,
                    "status": "active",
                    "version": 1,
                    "submitted_by": actor_subject,
                }
                if idempotency_key:
                    record_payload["idempotency_key"] = idempotency_key
                if tournament_fixture is not None:
                    record_payload["tournament_fixture"] = tournament_fixture

                cur.execute(
                    """
                    INSERT INTO match_history (
                        id, ts, source, team1, team2, winner,
                        score1, score2, players_payload, record_payload,
                        status, version, submitted_by, idempotency_key
                    )
                    VALUES (
                        %s, %s, %s, %s::jsonb, %s::jsonb,
                        %s::jsonb, %s, %s, %s::jsonb, %s::jsonb,
                        'active', 1, %s, %s
                    )
                    """,
                    (
                        history_id,
                        datetime.now(timezone.utc),
                        source,
                        json.dumps(team1),
                        json.dumps(team2),
                        json.dumps(winning_team),
                        int(score1),
                        int(score2),
                        json.dumps(players_payload),
                        json.dumps(record_payload),
                        actor_subject,
                        idempotency_key,
                    ),
                )
                cur.execute(
                    """
                    INSERT INTO match_events (
                        id, match_id, event_type, actor_subject, reason,
                        request_id, from_status, to_status
                    )
                    VALUES (%s, %s, 'submit', %s, NULL, %s, NULL, 'active')
                    """,
                    (
                        uuid4().hex,
                        history_id,
                        actor_subject,
                        idempotency_key,
                    ),
                )

            conn.commit()

        return {
            "ok": True,
            "team1": team1,
            "team2": team2,
            "score1": score1,
            "score2": score2,
            "winner": winning_team,
            "match_id": history_id,
        }

    def change_match_status(
        self,
        match_id: str,
        target_status: str,
        actor_subject: str,
        reason: str,
        request_id: str,
        expected_version: int | None = None,
    ) -> MatchLifecycleResult:
        normalized_status = _parse_match_status(target_status)

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('fusball-rating-replay'))")
                cur.execute(
                    """
                    SELECT match_id, to_status
                    FROM match_events
                    WHERE request_id = %s
                    """,
                    (request_id,),
                )
                existing_event = cur.fetchone()
                if existing_event:
                    if (
                        str(existing_event[0]) != match_id
                        or str(existing_event[1]) != normalized_status
                    ):
                        raise LifecycleConflict(
                            "request ID was already used for another lifecycle change"
                        )
                    cur.execute(
                        "SELECT status, version FROM match_history WHERE id = %s",
                        (existing_event[0],),
                    )
                    existing_match = cur.fetchone()
                    if existing_match is None:
                        raise RuntimeError("idempotent lifecycle event has no match")
                    return {
                        "match_id": str(existing_event[0]),
                        "status": _parse_match_status(str(existing_match[0])),
                        "version": int(existing_match[1]),
                        "idempotent": True,
                    }

                _, _, records = self._assert_transaction_replay_parity(cur)
                cur.execute(
                    """
                    SELECT status, version
                    FROM match_history
                    WHERE id = %s
                    FOR UPDATE
                    """,
                    (match_id,),
                )
                row = cur.fetchone()
                if row is None:
                    raise KeyError(match_id)

                current_status = str(row[0])
                current_version = int(row[1])
                if expected_version is not None and expected_version != current_version:
                    raise LifecycleConflict("match version changed")
                if current_status == normalized_status:
                    raise LifecycleConflict(f"match is already {normalized_status}")

                record = next(record for record in records if record["id"] == match_id)
                if link := record.get("tournament_fixture"):
                    guard_correction(
                        self._tournament_entry(cur, link["tournament_id"]),
                        records,
                        link,
                        record,
                        normalized_status,
                    )

                next_version = current_version + 1
                cur.execute(
                    """
                    UPDATE match_history
                    SET status = %s, version = %s
                    WHERE id = %s
                    """,
                    (normalized_status, next_version, match_id),
                )
                cur.execute(
                    """
                    INSERT INTO match_events (
                        id, match_id, event_type, actor_subject, reason,
                        request_id, from_status, to_status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        uuid4().hex,
                        match_id,
                        "restore" if normalized_status == "active" else "void",
                        actor_subject,
                        reason,
                        request_id,
                        current_status,
                        normalized_status,
                    ),
                )

                replayed = self._replayed_transaction_ratings(cur)
                self._write_transaction_ratings(cur, replayed)

            conn.commit()

        return {
            "match_id": match_id,
            "status": normalized_status,
            "version": next_version,
            "idempotent": False,
        }

    def list_admin_players(self) -> list[dict[str, object]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                players = self._transaction_ratings(cur)
                records = self._transaction_history(cur)
        return _build_admin_player_summaries(players, records)

    def preview_player_deletion(self, player_name: str) -> dict[str, object]:
        player_name = player_name.strip().lower()
        with self._connect() as conn:
            with conn.cursor() as cur:
                players = self._transaction_ratings(cur)
                if player_name not in players:
                    raise KeyError(player_name)
                self._guard_tournament_participant(cur, player_name)
                players, baselines, records = self._load_transaction_replay_state(
                    cur, current=players
                )
        return _compute_deletion_preview(player_name, players, baselines, records)

    def delete_player(
        self,
        player_name: str,
        *,
        actor_subject: str,
        reason: str,
        request_id: str,
        expected_state_hash: str,
    ) -> dict[str, object]:
        player_name = player_name.strip().lower()

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('fusball-rating-replay'))")
                cur.execute(
                    """
                    SELECT player_name, deleted_match_count, deleted_match_ids
                    FROM player_events
                    WHERE request_id = %s
                    """,
                    (request_id,),
                )
                existing_event = cur.fetchone()
                if existing_event:
                    if str(existing_event[0]) != player_name:
                        raise LifecycleConflict(
                            "request ID was already used for another player deletion"
                        )
                    raw_ids = existing_event[2]
                    if isinstance(raw_ids, str):
                        deleted_ids = [str(mid) for mid in json.loads(raw_ids)]
                    else:
                        deleted_ids = [str(mid) for mid in (raw_ids or [])]
                    return {
                        "player": player_name,
                        "display_name": capwords(player_name),
                        "deleted_match_count": int(existing_event[1]),
                        "deleted_match_ids": deleted_ids,
                        "idempotent": True,
                    }

                current_players = self._transaction_ratings(cur)
                if player_name not in current_players:
                    raise KeyError(player_name)
                self._guard_tournament_participant(cur, player_name)

                current_players, baselines, ordered_records = (
                    self._assert_transaction_replay_parity(cur, current=current_players)
                )
                actual_hash = _deletion_state_hash(
                    player_name, current_players, baselines, ordered_records
                )
                if expected_state_hash != actual_hash:
                    raise LifecycleConflict("player deletion preview is stale; refresh and retry")

                deleted_match_ids = [
                    str(record["id"])
                    for record in ordered_records
                    if _record_involves_player(record, player_name)
                ]
                deleted_match_id_set = set(deleted_match_ids)
                remaining_records = [
                    record
                    for record in ordered_records
                    if str(record["id"]) not in deleted_match_id_set
                ]
                remaining_baselines = {
                    name: rating for name, rating in baselines.items() if name != player_name
                }
                replayed_ratings, replayed_snapshots = replay_ratings_and_snapshots_from_records(
                    remaining_records, remaining_baselines
                )

                if deleted_match_ids:
                    cur.execute(
                        "DELETE FROM match_events WHERE match_id = ANY(%s)",
                        (deleted_match_ids,),
                    )
                    cur.execute(
                        "DELETE FROM match_history WHERE id = ANY(%s)",
                        (deleted_match_ids,),
                    )

                cur.execute(
                    "DELETE FROM rating_baselines WHERE player_name = %s",
                    (player_name,),
                )
                cur.execute(
                    "DELETE FROM player_presence WHERE player_name = %s",
                    (player_name,),
                )
                cur.execute("SELECT name FROM recent_players ORDER BY position")
                remaining_recent = [
                    str(row[0]) for row in cur.fetchall() if str(row[0]) != player_name
                ]
                cur.execute("DELETE FROM recent_players")
                for index, name in enumerate(remaining_recent, start=1):
                    cur.execute(
                        "INSERT INTO recent_players (position, name) VALUES (%s, %s)",
                        (index, name),
                    )
                cur.execute("DELETE FROM players WHERE name = %s", (player_name,))

                self._write_transaction_ratings(cur, replayed_ratings)

                remaining_by_id = {str(record["id"]): record for record in remaining_records}
                for match_id, snapshot in replayed_snapshots.items():
                    updated_payload = dict(remaining_by_id[match_id])
                    updated_payload["players"] = snapshot
                    cur.execute(
                        """
                        UPDATE match_history
                        SET players_payload = %s::jsonb,
                            record_payload = %s::jsonb
                        WHERE id = %s
                        """,
                        (
                            json.dumps(snapshot),
                            json.dumps(updated_payload),
                            match_id,
                        ),
                    )

                cur.execute(
                    """
                    INSERT INTO player_events (
                        id, player_name, event_type, actor_subject, reason,
                        request_id, deleted_match_count, deleted_match_ids
                    )
                    VALUES (%s, %s, 'delete', %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        uuid4().hex,
                        player_name,
                        actor_subject,
                        reason,
                        request_id,
                        len(deleted_match_ids),
                        json.dumps(deleted_match_ids),
                    ),
                )

            conn.commit()

        return {
            "player": player_name,
            "display_name": capwords(player_name),
            "deleted_match_count": len(deleted_match_ids),
            "deleted_match_ids": deleted_match_ids,
            "idempotent": False,
        }


def create_write_store(config: WriteStoreConfig) -> BaseWriteStore:
    if config.database_url:
        return NeonWriteStore(config.database_url)
    return ShelveWriteStore(config.db_dir)
