"""Focused persistence contracts shared by local and hosted adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Sequence, overload

from services.domain_models import (
    EloRating,
    MatchLifecycleResult,
    MatchMode,
    MatchWriteResult,
    PlayerRating,
    RatingSystem,
    TournamentFixtureRef,
)

if TYPE_CHECKING:
    from services.tournament_workflow import TournamentAction


class LifecycleConflict(ValueError):
    pass


class MatchIdempotencyMismatch(ValueError):
    pass


class ReplayParityError(RuntimeError):
    pass


@dataclass(frozen=True)
class WriteStoreConfig:
    db_dir: Path
    database_url: str | None


class PlayerRepository(ABC):
    @abstractmethod
    def list_player_keys(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def get_player_ratings(self, names: Sequence[str]) -> dict[str, PlayerRating]:
        raise NotImplementedError

    @overload
    def leaderboard_ratings(
        self,
        scope: str,
        system: Literal["trueskill"] = "trueskill",
    ) -> dict[str, PlayerRating]: ...

    @overload
    def leaderboard_ratings(
        self,
        scope: str,
        system: Literal["elo"],
    ) -> dict[str, EloRating]: ...

    @overload
    def leaderboard_ratings(
        self,
        scope: str,
        system: RatingSystem = "trueskill",
    ) -> dict[str, PlayerRating] | dict[str, EloRating]: ...

    @abstractmethod
    def leaderboard_ratings(
        self,
        scope: str,
        system: RatingSystem = "trueskill",
    ) -> dict[str, PlayerRating] | dict[str, EloRating]:
        raise NotImplementedError

    @abstractmethod
    def elo_leaderboard_data(self, scope: str) -> tuple[dict[str, EloRating], dict[str, int]]:
        raise NotImplementedError

    def missing_players(self, names: Sequence[str]) -> list[str]:
        known = set(self.list_player_keys())
        return [name for name in names if name not in known]

    @abstractmethod
    def list_admin_players(self) -> list[dict[str, object]]:
        raise NotImplementedError

    @abstractmethod
    def preview_player_deletion(self, player_name: str) -> dict[str, object]:
        raise NotImplementedError


class HistoryRepository(ABC):
    @abstractmethod
    def query_match_counts(self, since: datetime) -> dict[str, int]:
        """Return each player's active match count from `since` onwards."""
        raise NotImplementedError

    @abstractmethod
    def list_match_lifecycle(
        self,
        limit: int = 50,
        include_voided: bool = True,
    ) -> list[dict[str, object]]:
        raise NotImplementedError

    @abstractmethod
    def list_match_events(self, match_id: str) -> list[dict[str, object]]:
        raise NotImplementedError

    @abstractmethod
    def query_h2h(self, p1: str, p2: str) -> dict:
        raise NotImplementedError

    @abstractmethod
    def query_team_h2h(self, team1: Sequence[str], team2: Sequence[str]) -> dict:
        raise NotImplementedError

    @abstractmethod
    def query_player_stats(
        self,
        scope: str = "all",
        system: RatingSystem = "trueskill",
    ) -> dict[str, dict]:
        raise NotImplementedError

    @abstractmethod
    def query_player_profile(
        self,
        player: str,
        scope: str = "all",
        recent_limit: int = 5,
        system: RatingSystem = "trueskill",
    ) -> dict[str, object]:
        raise NotImplementedError

    @abstractmethod
    def query_rating_snapshots(self, player: str, n: int = 10) -> list[dict]:
        raise NotImplementedError

    @abstractmethod
    def query_analytics(
        self,
        scope: str = "all",
        system: RatingSystem = "trueskill",
        mode: MatchMode = "all",
    ) -> dict[str, object]:
        raise NotImplementedError

    @abstractmethod
    def query_public_h2h(
        self,
        p1: str,
        p2: str,
        scope: str = "all",
        system: RatingSystem = "trueskill",
        mode: MatchMode = "all",
    ) -> dict[str, object]:
        raise NotImplementedError


class MatchWriter(ABC):
    uses_local_lock = True

    @abstractmethod
    def add_player(self, player_name: str) -> dict[str, object]:
        raise NotImplementedError

    @abstractmethod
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
        raise NotImplementedError

    @abstractmethod
    def change_match_status(
        self,
        match_id: str,
        target_status: str,
        actor_subject: str,
        reason: str,
        request_id: str,
        expected_version: int | None = None,
    ) -> MatchLifecycleResult:
        raise NotImplementedError

    @abstractmethod
    def delete_player(
        self,
        player_name: str,
        *,
        actor_subject: str,
        reason: str,
        request_id: str,
        expected_state_hash: str,
    ) -> dict[str, object]:
        raise NotImplementedError


class PresenceRepository(ABC):
    """Tracks which players are currently marked present for lineup assignment.

    Implementations decide durability: the local shelve-backed store keeps
    presence in an in-process set for the lifetime of the running server
    (matching pre-existing behavior), while the Neon-backed store persists
    presence with an expiry so state survives across the ephemeral function
    instances used in hosted deployments.
    """

    @abstractmethod
    def list_active_presence(self) -> list[str]:
        """Return currently active (non-expired) player names."""
        raise NotImplementedError

    @abstractmethod
    def set_presence(self, name: str, active: bool) -> None:
        raise NotImplementedError

    @abstractmethod
    def clear_presence(self) -> None:
        raise NotImplementedError


class BaseWriteStore(PlayerRepository, HistoryRepository, MatchWriter, PresenceRepository):
    """Composite contract retained for the existing phone API composition root."""

    def preview_tournament(self, setup: dict[str, object]) -> dict[str, object]:
        raise NotImplementedError

    def change_tournament(
        self, tournament_id: str, action: TournamentAction, actor_subject: str
    ) -> dict[str, object] | None:
        raise NotImplementedError

    def tournament_views(self, tournament_id: str | None = None) -> list[dict[str, object]]:
        raise NotImplementedError
