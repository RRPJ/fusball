from __future__ import annotations

import shelve
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import trueskill

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from services.match_history import (  # noqa: E402
    append_match_history,
    replay_ratings_and_snapshots_from_records,
    replay_scope_ratings,
)
from services.match_log import append_match_log  # noqa: E402
from services.match_service import best_balanced_lineup, calculate_rating_update  # noqa: E402
from services.phone_write_store import ShelveWriteStore  # noqa: E402
from services.store_contracts import LifecycleConflict, ReplayParityError  # noqa: E402


def _lineup_quality(players: dict[str, tuple], lineup: list[str]) -> float:
    """Calculate quality for a lineup in slot order [A def, A off, B off, B def]."""
    team_a = (players[lineup[1]][0], players[lineup[0]][1])
    team_b = (players[lineup[2]][0], players[lineup[3]][1])
    return trueskill.quality([team_a, team_b])


class MatchFlowTests(unittest.TestCase):
    def assertRatingPairAlmostEqual(self, actual: tuple, expected: tuple) -> None:
        for actual_rating, expected_rating in zip(actual, expected):
            self.assertAlmostEqual(actual_rating.mu, expected_rating.mu, places=10)
            self.assertAlmostEqual(actual_rating.sigma, expected_rating.sigma, places=10)

    def test_rating_update_win_and_draw_cycles(self) -> None:
        players = {
            "alice": (trueskill.Rating(mu=25, sigma=8), trueskill.Rating(mu=25, sigma=8)),
            "bob": (trueskill.Rating(mu=25, sigma=8), trueskill.Rating(mu=25, sigma=8)),
            "carol": (trueskill.Rating(mu=25, sigma=8), trueskill.Rating(mu=25, sigma=8)),
            "dave": (trueskill.Rating(mu=25, sigma=8), trueskill.Rating(mu=25, sigma=8)),
        }

        updated_win = calculate_rating_update(
            players,
            ["alice", "bob"],
            ["carol", "dave"],
            5,
            2,
        )
        self.assertGreater(updated_win["alice"][0].mu, players["alice"][0].mu)
        self.assertGreater(updated_win["bob"][1].mu, players["bob"][1].mu)
        self.assertLess(updated_win["carol"][0].mu, players["carol"][0].mu)
        self.assertLess(updated_win["dave"][1].mu, players["dave"][1].mu)

        draw_players = {
            "eve": (trueskill.Rating(mu=30, sigma=6), trueskill.Rating(mu=30, sigma=6)),
            "frank": (trueskill.Rating(mu=30, sigma=6), trueskill.Rating(mu=30, sigma=6)),
        }
        updated_draw = calculate_rating_update(draw_players, ["eve"], ["frank"], 3, 3)

        self.assertAlmostEqual(updated_draw["eve"][0].mu, draw_players["eve"][0].mu, places=10)
        self.assertAlmostEqual(updated_draw["eve"][1].mu, draw_players["eve"][1].mu, places=10)
        self.assertAlmostEqual(updated_draw["frank"][0].mu, draw_players["frank"][0].mu, places=10)
        self.assertAlmostEqual(updated_draw["frank"][1].mu, draw_players["frank"][1].mu, places=10)

    def test_match_save_flow_persists_and_logs(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            db_path = str(tmp_path / "playerdb")
            log_path = str(tmp_path / "logfile.log")

            with shelve.open(db_path) as players:
                players["alice"] = (
                    trueskill.Rating(mu=34, sigma=6),
                    trueskill.Rating(mu=33, sigma=6),
                )
                players["bob"] = (
                    trueskill.Rating(mu=32, sigma=6),
                    trueskill.Rating(mu=31, sigma=6),
                )
                players["carol"] = (
                    trueskill.Rating(mu=29, sigma=7),
                    trueskill.Rating(mu=28, sigma=7),
                )
                players["dave"] = (
                    trueskill.Rating(mu=27, sigma=7),
                    trueskill.Rating(mu=26, sigma=7),
                )

            team1 = ["alice", "bob"]
            team2 = ["carol", "dave"]

            with shelve.open(db_path) as players:
                before_ratings = {name: players[name] for team in (team1, team2) for name in team}
                updated = calculate_rating_update(players, team1, team2, 5, 3)

                for name in team1 + team2:
                    players[name] = updated[name]

                after_ratings = {name: players[name] for team in (team1, team2) for name in team}

            append_match_log(log_path, team1, team2, team1, before_ratings, after_ratings)
            append_match_history(
                tmp_path,
                team1,
                team2,
                team1,
                5,
                3,
                before_ratings,
                after_ratings,
                source="test",
            )

            with shelve.open(db_path) as players:
                self.assertNotEqual(players["alice"][0].mu, before_ratings["alice"][0].mu)
                self.assertNotEqual(players["dave"][1].mu, before_ratings["dave"][1].mu)

            log_text = Path(log_path).read_text(encoding="utf-8")
            self.assertIn("match played between ['alice', 'bob'] and ['carol', 'dave']", log_text)
            self.assertIn("won by ['alice', 'bob']", log_text)
            for name in ("alice", "bob", "carol", "dave"):
                self.assertIn(f": {name}: offensive before:", log_text)
                self.assertIn(f": {name}: defensive before:", log_text)

            with shelve.open(str(tmp_path / "match_history")) as history:
                self.assertEqual(len(history), 1)
                key = next(iter(history.keys()))
                record = history[key]
                self.assertEqual(record["team1"], team1)
                self.assertEqual(record["team2"], team2)
                self.assertEqual(record["winner"], team1)
                self.assertEqual(record["score1"], 5)
                self.assertEqual(record["score2"], 3)
                self.assertEqual(record["source"], "test")
                self.assertEqual(len(record["players"]), 4)

    def test_auto_balance_lineup_behavior(self) -> None:
        players = {
            "ada": (trueskill.Rating(mu=20, sigma=7), trueskill.Rating(mu=38, sigma=6)),
            "bert": (trueskill.Rating(mu=39, sigma=6), trueskill.Rating(mu=18, sigma=7)),
            "cara": (trueskill.Rating(mu=22, sigma=7), trueskill.Rating(mu=36, sigma=6)),
            "dion": (trueskill.Rating(mu=37, sigma=6), trueskill.Rating(mu=21, sigma=7)),
        }

        current_layout = ["ada", "bert", "cara", "dion"]
        result = best_balanced_lineup(players, "ada", "bert", "cara", "dion")
        self.assertIsNotNone(result)

        assert result is not None
        self.assertEqual(sorted(result), sorted(current_layout))
        self.assertGreaterEqual(
            _lineup_quality(players, result), _lineup_quality(players, current_layout)
        )

        repeat = best_balanced_lineup(players, "ada", "bert", "cara", "dion")
        self.assertEqual(result, repeat)
        self.assertIsNone(best_balanced_lineup(players, "ada", "bert", "cara", "missing"))

    def test_replay_matches_materialized_ratings_after_sequential_matches(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            db_path = str(tmp_path / "playerdb")
            with shelve.open(db_path) as players:
                for name in ("alice", "bob", "carol", "dave"):
                    players[name] = (trueskill.Rating(), trueskill.Rating())

            store = ShelveWriteStore(tmp_path)
            store.submit_match(["alice"], ["bob"], 5, 3, source="test")
            store.submit_match(["carol", "alice"], ["dave", "bob"], 5, 4, source="test")

            replayed = replay_scope_ratings(tmp_path, "all")
            with shelve.open(db_path) as players:
                materialized = dict(players.items())

            self.assertEqual(set(replayed), set(materialized))
            for name in materialized:
                self.assertRatingPairAlmostEqual(replayed[name], materialized[name])

    def test_shelve_submit_is_idempotent_and_records_actor_event(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with shelve.open(str(tmp_path / "playerdb")) as players:
                players["alice"] = (trueskill.Rating(), trueskill.Rating())
                players["bob"] = (trueskill.Rating(), trueskill.Rating())

            store = ShelveWriteStore(tmp_path)
            first = store.submit_match(
                ["alice"],
                ["bob"],
                5,
                3,
                source="test",
                actor_subject="user_operator",
                idempotency_key="request-1",
            )
            second = store.submit_match(
                ["alice"],
                ["bob"],
                5,
                3,
                source="test",
                actor_subject="user_operator",
                idempotency_key="request-1",
            )

            self.assertEqual(first["match_id"], second["match_id"])
            with self.assertRaisesRegex(
                ValueError,
                "idempotency key was already used",
            ):
                store.submit_match(
                    ["alice"],
                    ["bob"],
                    5,
                    2,
                    source="test",
                    actor_subject="user_operator",
                    idempotency_key="request-1",
                )
            with shelve.open(str(tmp_path / "match_history")) as history:
                self.assertEqual(len(history), 1)
                record = history[first["match_id"]]
                self.assertEqual(record["submitted_by"], "user_operator")
                self.assertEqual(record["status"], "active")
            with shelve.open(str(tmp_path / "match_events")) as events:
                self.assertEqual(len(events), 1)
                event = next(iter(events.values()))
                self.assertEqual(event["actor_subject"], "user_operator")
                self.assertEqual(event["event_type"], "submit")

    def test_voided_records_are_excluded_from_replay(self) -> None:
        records = [
            {
                "timestamp": "2026-01-01T12:00:00.000000Z",
                "source": "test",
                "team1": ["alice"],
                "team2": ["bob"],
                "winner": ["alice"],
                "score1": 5,
                "score2": 3,
                "players": [],
                "status": "voided",
            }
        ]

        from services.match_history import replay_ratings_from_records

        self.assertEqual(replay_ratings_from_records(records), {})

    def test_void_and_restore_rebuild_ratings_symmetrically(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with shelve.open(str(tmp_path / "playerdb")) as players:
                for name in ("alice", "bob", "carol"):
                    players[name] = (trueskill.Rating(), trueskill.Rating())

            store = ShelveWriteStore(tmp_path)
            first = store.submit_match(
                ["alice"],
                ["bob"],
                5,
                3,
                source="test",
                idempotency_key="submit-1",
            )
            store.submit_match(
                ["alice"],
                ["carol"],
                5,
                4,
                source="test",
                idempotency_key="submit-2",
            )
            with shelve.open(str(tmp_path / "playerdb")) as players:
                original = dict(players.items())

            voided = store.change_match_status(
                first["match_id"],
                "voided",
                "user_admin",
                "Incorrect result",
                "void-1",
                expected_version=1,
            )
            self.assertEqual(voided["status"], "voided")
            repeated_void = store.change_match_status(
                first["match_id"],
                "voided",
                "user_admin",
                "Incorrect result",
                "void-1",
            )
            self.assertTrue(repeated_void["idempotent"])
            with shelve.open(str(tmp_path / "playerdb")) as players:
                after_void = dict(players.items())
            self.assertTrue(
                any(
                    not _ratings_match_for_test(after_void[name], original[name])
                    for name in original
                )
            )

            restored = store.change_match_status(
                first["match_id"],
                "active",
                "user_admin",
                "Correction reversed",
                "restore-1",
                expected_version=2,
            )
            self.assertEqual(restored["status"], "active")
            with shelve.open(str(tmp_path / "playerdb")) as players:
                after_restore = dict(players.items())
            for name in original:
                self.assertRatingPairAlmostEqual(after_restore[name], original[name])

    def test_lifecycle_refuses_materialized_rating_drift(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with shelve.open(str(tmp_path / "playerdb")) as players:
                players["alice"] = (trueskill.Rating(), trueskill.Rating())
                players["bob"] = (trueskill.Rating(), trueskill.Rating())

            store = ShelveWriteStore(tmp_path)
            result = store.submit_match(["alice"], ["bob"], 5, 3, source="test")
            with shelve.open(str(tmp_path / "playerdb")) as players:
                players["alice"] = (
                    trueskill.Rating(mu=99, sigma=1),
                    players["alice"][1],
                )

            with self.assertRaises(ReplayParityError):
                store.change_match_status(
                    result["match_id"],
                    "voided",
                    "user_admin",
                    "Should be blocked",
                    "void-drifted",
                )

            with shelve.open(str(tmp_path / "match_history")) as history:
                self.assertEqual(history[result["match_id"]]["status"], "active")

    def test_replay_with_snapshots_rewrites_active_matches_and_skips_voided(self) -> None:
        default = (trueskill.Rating(), trueskill.Rating())
        baselines = {"alice": default, "bob": default, "carol": default, "dave": default}
        records = [
            {
                "id": "m1",
                "timestamp": "2026-01-01T12:00:00.000000Z",
                "source": "test",
                "team1": ["alice"],
                "team2": ["bob"],
                "winner": ["alice"],
                "score1": 5,
                "score2": 2,
                "players": [],
                "status": "active",
            },
            {
                "id": "m2",
                "timestamp": "2026-01-02T12:00:00.000000Z",
                "source": "test",
                "team1": ["carol"],
                "team2": ["dave"],
                "winner": ["carol"],
                "score1": 5,
                "score2": 1,
                "players": [],
                "status": "voided",
            },
            {
                "id": "m3",
                "timestamp": "2026-01-03T12:00:00.000000Z",
                "source": "test",
                "team1": ["alice", "carol"],
                "team2": ["bob", "dave"],
                "winner": ["bob", "dave"],
                "score1": 3,
                "score2": 5,
                "players": [],
                "status": "active",
            },
        ]

        final_ratings, snapshots = replay_ratings_and_snapshots_from_records(records, baselines)

        self.assertEqual(set(snapshots.keys()), {"m1", "m3"})
        self.assertNotIn("m2", snapshots)

        # m1 starts from baseline defaults for alice and bob
        m1_by_name = {entry["name"]: entry for entry in snapshots["m1"]}
        self.assertEqual([entry["name"] for entry in snapshots["m1"]], ["alice", "bob"])
        self.assertAlmostEqual(m1_by_name["alice"]["before"]["offense_mu"], 25.0, places=10)
        self.assertGreater(m1_by_name["alice"]["after"]["offense_mu"], 25.0)

        # m3 starts from m1's after ratings for alice/bob and default baseline for carol/dave
        # (because voided m2 did not alter carol/dave)
        m3_by_name = {entry["name"]: entry for entry in snapshots["m3"]}
        self.assertEqual(
            [entry["name"] for entry in snapshots["m3"]],
            ["alice", "carol", "bob", "dave"],
        )
        self.assertAlmostEqual(
            m3_by_name["alice"]["before"]["offense_mu"],
            m1_by_name["alice"]["after"]["offense_mu"],
            places=10,
        )
        self.assertAlmostEqual(m3_by_name["carol"]["before"]["defense_mu"], 25.0, places=10)
        # Doubles [offense, defense]: alice played offense, carol played defense
        self.assertAlmostEqual(
            m3_by_name["alice"]["before"]["defense_mu"],
            m3_by_name["alice"]["after"]["defense_mu"],
            places=10,
        )
        self.assertAlmostEqual(
            m3_by_name["carol"]["before"]["offense_mu"],
            m3_by_name["carol"]["after"]["offense_mu"],
            places=10,
        )
        # Final ratings match m3 after snapshots
        self.assertAlmostEqual(
            final_ratings["alice"][0].mu,
            m3_by_name["alice"]["after"]["offense_mu"],
            places=10,
        )
        self.assertAlmostEqual(
            final_ratings["carol"][1].mu,
            m3_by_name["carol"]["after"]["defense_mu"],
            places=10,
        )

    def test_shelve_list_admin_players_sorts_zero_match_and_least_recent_first(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            store = ShelveWriteStore(tmp_path)
            for name in ("alice", "bob", "carol", "dave", "zoe"):
                store.add_player(name)

            # Match 1 (older): alice vs bob
            m1 = store.submit_match(["alice"], ["bob"], 5, 3, source="test")
            # Match 2 (newer): bob vs carol
            store.submit_match(["bob"], ["carol"], 5, 2, source="test")
            # Void match 1 so alice has 0 active / 1 voided
            store.change_match_status(
                m1["match_id"], "voided", "user_admin", "Mistake", "void-m1", expected_version=1
            )

            items = store.list_admin_players()
            names = [item["name"] for item in items]
            # dave & zoe have 0 matches -> first alphabetically
            # alice has 0 active / 1 voided -> next
            # bob & carol both played m2 -> alphabetical
            self.assertEqual(names, ["dave", "zoe", "alice", "bob", "carol"])

            by_name = {item["name"]: item for item in items}
            self.assertEqual(by_name["dave"]["total_match_count"], 0)
            self.assertIsNone(by_name["dave"]["last_match_at"])
            self.assertEqual(by_name["alice"]["active_match_count"], 0)
            self.assertEqual(by_name["alice"]["voided_match_count"], 1)
            self.assertEqual(by_name["alice"]["total_match_count"], 1)
            self.assertEqual(by_name["bob"]["active_match_count"], 1)
            self.assertEqual(by_name["bob"]["voided_match_count"], 1)
            self.assertEqual(by_name["bob"]["total_match_count"], 2)

    def test_shelve_preview_and_delete_zero_match_player_and_recreate(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            store = ShelveWriteStore(tmp_path)
            store.add_player("alice")
            store.add_player("idle")
            store.set_presence("idle", True)

            preview = store.preview_player_deletion("idle")
            self.assertEqual(preview["player"], "idle")
            self.assertEqual(preview["active_matches_to_delete"], 0)
            self.assertEqual(preview["voided_matches_to_delete"], 0)
            self.assertEqual(preview["total_matches_to_delete"], 0)
            self.assertEqual(preview["affected_players"], [])
            self.assertTrue(preview["expected_state_hash"])

            result = store.delete_player(
                "idle",
                actor_subject="user_admin",
                reason="Inactive test account",
                request_id="del-idle-1",
                expected_state_hash=str(preview["expected_state_hash"]),
            )
            self.assertEqual(result["player"], "idle")
            self.assertEqual(result["deleted_match_count"], 0)
            self.assertFalse(result["idempotent"])

            self.assertNotIn("idle", store.list_player_keys())
            self.assertNotIn("idle", store.list_active_presence())
            with shelve.open(str(tmp_path / "rating_baselines")) as baselines:
                self.assertNotIn("idle", baselines)
            with shelve.open(str(tmp_path / "recentplayers")) as recent:
                self.assertNotIn("idle", recent.get("names", []))
            with shelve.open(str(tmp_path / "player_events")) as events:
                self.assertEqual(len(events), 1)
                event = next(iter(events.values()))
                self.assertEqual(event["event_type"], "delete")
                self.assertEqual(event["player_name"], "idle")
                self.assertEqual(event["actor_subject"], "user_admin")
                self.assertEqual(event["reason"], "Inactive test account")
                self.assertEqual(event["request_id"], "del-idle-1")

            # Idempotent replay succeeds even after player is gone
            replay = store.delete_player(
                "idle",
                actor_subject="user_admin",
                reason="Inactive test account",
                request_id="del-idle-1",
                expected_state_hash="any-stale-hash",
            )
            self.assertTrue(replay["idempotent"])
            self.assertEqual(replay["deleted_match_count"], 0)

            # Reusing key for a different player fails with LifecycleConflict
            with self.assertRaises(LifecycleConflict):
                store.delete_player(
                    "alice",
                    actor_subject="user_admin",
                    reason="Wrong player reuse",
                    request_id="del-idle-1",
                    expected_state_hash="irrelevant",
                )

            # Freed name can be added again as a fresh player
            recreated = store.add_player("idle")
            self.assertTrue(recreated["ok"])
            self.assertIn("idle", store.list_player_keys())

    def test_shelve_delete_player_with_history_rewrites_active_snapshots_and_preserves_voided(
        self,
    ) -> None:
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            store = ShelveWriteStore(tmp_path)
            for name in ("alice", "bob", "carol", "target"):
                store.add_player(name)
            store.set_presence("target", True)

            # m1 (active, involves target)
            m1 = store.submit_match(["alice"], ["target"], 5, 1, source="test")
            # m2 (voided, involves target)
            m2 = store.submit_match(["bob"], ["target"], 5, 2, source="test")
            store.change_match_status(
                m2["match_id"], "voided", "user_admin", "Void target match", "v-m2", 1
            )
            # m3 (active, does NOT involve target; alice's rating depended on m1!)
            m3 = store.submit_match(["alice"], ["bob"], 5, 3, source="test")
            # m4 (voided, unrelated to target)
            m4 = store.submit_match(["bob"], ["carol"], 5, 4, source="test")
            store.change_match_status(
                m4["match_id"], "voided", "user_admin", "Void unrelated", "v-m4", 1
            )
            with shelve.open(str(tmp_path / "match_history")) as history:
                m4_before_delete = dict(history[m4["match_id"]])
            log_before = (tmp_path / "logfile.log").read_text(encoding="utf-8")

            preview = store.preview_player_deletion("target")
            self.assertEqual(preview["active_matches_to_delete"], 1)
            self.assertEqual(preview["voided_matches_to_delete"], 1)
            self.assertEqual(preview["total_matches_to_delete"], 2)
            affected_names = {entry["name"] for entry in preview["affected_players"]}
            self.assertIn("alice", affected_names)
            self.assertIn("bob", affected_names)
            self.assertNotIn("carol", affected_names)

            # Preview must not mutate state
            self.assertIn("target", store.list_player_keys())

            result = store.delete_player(
                "target",
                actor_subject="user_admin",
                reason="Left company",
                request_id="del-target-1",
                expected_state_hash=str(preview["expected_state_hash"]),
            )
            self.assertEqual(result["deleted_match_count"], 2)
            self.assertEqual(
                set(result["deleted_match_ids"]),
                {m1["match_id"], m2["match_id"]},
            )
            self.assertFalse(result["idempotent"])

            # Verify target and its matches/events are gone
            self.assertNotIn("target", store.list_player_keys())
            self.assertNotIn("target", store.list_active_presence())
            with shelve.open(str(tmp_path / "match_history")) as history:
                self.assertEqual(set(history.keys()), {m3["match_id"], m4["match_id"]})
                # Unrelated voided match m4 is completely untouched
                self.assertEqual(history[m4["match_id"]], m4_before_delete)
                # Remaining active match m3 has rewritten snapshots from baseline
                m3_after = history[m3["match_id"]]
                m3_alice = {p["name"]: p for p in m3_after["players"]}["alice"]
                self.assertAlmostEqual(m3_alice["before"]["offense_mu"], 25.0, places=10)

            with shelve.open(str(tmp_path / "match_events")) as events:
                event_match_ids = {ev["match_id"] for ev in events.values()}
                self.assertNotIn(m1["match_id"], event_match_ids)
                self.assertNotIn(m2["match_id"], event_match_ids)
                self.assertIn(m3["match_id"], event_match_ids)
                self.assertIn(m4["match_id"], event_match_ids)

            # Materialized ratings match fresh replay of remaining active match m3
            fresh_m3 = calculate_rating_update(
                {
                    "alice": (trueskill.Rating(), trueskill.Rating()),
                    "bob": (trueskill.Rating(), trueskill.Rating()),
                },
                ["alice"],
                ["bob"],
                5,
                3,
            )
            current_ratings = store.get_player_ratings(["alice", "bob", "carol"])
            self.assertRatingPairAlmostEqual(current_ratings["alice"], fresh_m3["alice"])
            self.assertRatingPairAlmostEqual(current_ratings["bob"], fresh_m3["bob"])
            self.assertRatingPairAlmostEqual(
                current_ratings["carol"],
                (trueskill.Rating(), trueskill.Rating()),
            )
            # Legacy logfile.log is untouched
            self.assertEqual((tmp_path / "logfile.log").read_text(encoding="utf-8"), log_before)

    def test_shelve_delete_player_rejects_stale_hash_drift_and_rolls_back_on_error(self) -> None:
        from unittest.mock import patch

        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            store = ShelveWriteStore(tmp_path)
            for name in ("alice", "bob", "carol"):
                store.add_player(name)
            store.submit_match(["alice"], ["bob"], 5, 3, source="test")

            preview = store.preview_player_deletion("carol")
            # Submit another match -> preview hash is now stale
            store.submit_match(["alice"], ["bob"], 5, 2, source="test")
            with self.assertRaises(LifecycleConflict):
                store.delete_player(
                    "carol",
                    actor_subject="user_admin",
                    reason="Stale test",
                    request_id="del-stale",
                    expected_state_hash=str(preview["expected_state_hash"]),
                )
            self.assertIn("carol", store.list_player_keys())

            # Unknown player raises KeyError
            with self.assertRaises(KeyError):
                store.preview_player_deletion("nobody")
            with self.assertRaises(KeyError):
                store.delete_player(
                    "nobody",
                    actor_subject="user_admin",
                    reason="Missing",
                    request_id="del-missing",
                    expected_state_hash="abc",
                )

            # Forced failure during deletion rolls back all state
            fresh_preview = store.preview_player_deletion("bob")
            store.set_presence("bob", True)
            ratings_before = store.get_player_ratings(["alice", "bob", "carol"])
            original_open = shelve.open

            def fail_on_player_events(filename, *args, **kwargs):
                if str(filename).endswith("player_events") and not getattr(
                    fail_on_player_events, "allowed_first_read", False
                ):
                    fail_on_player_events.allowed_first_read = True
                    return original_open(filename, *args, **kwargs)
                if str(filename).endswith("player_events"):
                    raise OSError("simulated disk failure")
                return original_open(filename, *args, **kwargs)

            # Pre-create player_events so first open is idempotency check and second is audit write
            with shelve.open(str(tmp_path / "player_events")):
                pass
            with patch("services.phone_write_store.shelve.open", side_effect=fail_on_player_events):
                with self.assertRaises(OSError):
                    store.delete_player(
                        "bob",
                        actor_subject="user_admin",
                        reason="Rollback test",
                        request_id="del-fail",
                        expected_state_hash=str(fresh_preview["expected_state_hash"]),
                    )
            self.assertIn("bob", store.list_player_keys())
            self.assertIn("bob", store.list_active_presence())
            ratings_after = store.get_player_ratings(["alice", "bob", "carol"])
            for name in ("alice", "bob", "carol"):
                self.assertRatingPairAlmostEqual(ratings_after[name], ratings_before[name])

            # Rollback also cleans up newly created rating_baselines* when none existed beforehand
            for baseline_file in tmp_path.glob("rating_baselines*"):
                baseline_file.unlink()
            for event_file in tmp_path.glob("player_events*"):
                event_file.unlink()
            no_baseline_preview = store.preview_player_deletion("carol")

            def fail_on_new_player_events(filename, *args, **kwargs):
                if str(filename).endswith("player_events"):
                    raise OSError("simulated disk failure")
                return original_open(filename, *args, **kwargs)

            with patch(
                "services.phone_write_store.shelve.open", side_effect=fail_on_new_player_events
            ):
                with self.assertRaises(OSError):
                    store.delete_player(
                        "carol",
                        actor_subject="user_admin",
                        reason="No-baseline rollback",
                        request_id="del-fail-nobaseline",
                        expected_state_hash=str(no_baseline_preview["expected_state_hash"]),
                    )
            self.assertEqual(list(tmp_path.glob("rating_baselines*")), [])
            self.assertIn("carol", store.list_player_keys())

            # Pre-existing drift aborts deletion with ReplayParityError
            with shelve.open(str(tmp_path / "playerdb")) as players:
                players["alice"] = (trueskill.Rating(mu=99, sigma=1), players["alice"][1])
            with self.assertRaises(ReplayParityError):
                store.delete_player(
                    "carol",
                    actor_subject="user_admin",
                    reason="Blocked by drift",
                    request_id="del-drift",
                    expected_state_hash="any",
                )
            self.assertIn("carol", store.list_player_keys())


def _ratings_match_for_test(left: tuple, right: tuple) -> bool:
    return all(
        abs(left_rating.mu - right_rating.mu) <= 1e-9
        and abs(left_rating.sigma - right_rating.sigma) <= 1e-9
        for left_rating, right_rating in zip(left, right)
    )


class EloCalculationAndReplayTests(unittest.TestCase):
    def test_singles_equal_match_margin_of_victory_and_symmetry(self) -> None:
        from services.elo import ELO_INITIAL_RATING, calculate_elo_update

        ratings = {
            "alice": (ELO_INITIAL_RATING, ELO_INITIAL_RATING),
            "bob": (ELO_INITIAL_RATING, ELO_INITIAL_RATING),
        }

        updated = calculate_elo_update(ratings, ["alice"], ["bob"], 5, 3)

        # Equal teams (R1=R2=1500): E1=0.5, MOV=ln(3), delta=32*ln(3)*0.5=17.577796618689757
        self.assertAlmostEqual(updated["alice"][0], 1517.5777966186898, places=9)
        self.assertAlmostEqual(updated["alice"][1], 1517.5777966186898, places=9)
        self.assertAlmostEqual(updated["bob"][0], 1482.4222033813102, places=9)
        self.assertAlmostEqual(updated["bob"][1], 1482.4222033813102, places=9)

        # Larger margin yields larger delta than closer win.
        blowout = calculate_elo_update(ratings, ["alice"], ["bob"], 5, 0)
        close = calculate_elo_update(ratings, ["alice"], ["bob"], 5, 4)
        self.assertAlmostEqual(blowout["alice"][0], 1528.6681515076489, places=9)
        self.assertAlmostEqual(close["alice"][0], 1511.0903548889592, places=9)
        self.assertGreater(blowout["alice"][0], updated["alice"][0])
        self.assertGreater(updated["alice"][0], close["alice"][0])

    def test_favorite_dampening_underdog_upset_and_draws(self) -> None:
        from services.elo import calculate_elo_update

        ratings = {
            "alice": (1700.0, 1700.0),
            "bob": (1500.0, 1500.0),
        }

        fav_win = calculate_elo_update(ratings, ["alice"], ["bob"], 5, 0)
        # E1=0.7597469266, MOV=ln(6)*(2.2/2.4), delta=+12.627287762896811
        self.assertAlmostEqual(fav_win["alice"][0], 1712.627287762897, places=9)
        self.assertAlmostEqual(fav_win["bob"][0], 1487.372712237103, places=9)

        upset = calculate_elo_update(ratings, ["alice"], ["bob"], 0, 5)
        # R_winner-R_loser=-200, MOV=ln(6)*(2.2/2.0), delta=-47.91718800135136
        self.assertAlmostEqual(upset["alice"][0], 1652.0828119986486, places=9)
        self.assertAlmostEqual(upset["bob"][0], 1547.9171880013514, places=9)

        draw = calculate_elo_update(ratings, ["alice"], ["bob"], 3, 3)
        # Draw uses MOV=1.0: delta=32*(0.5 - 0.7597469266479578)=-8.311901652734651
        self.assertAlmostEqual(draw["alice"][0], 1691.6880983472654, places=9)
        self.assertAlmostEqual(draw["bob"][0], 1508.3119016527346, places=9)

    def test_doubles_uses_active_slot_ratings_and_updates_only_active_slots(self) -> None:
        from services.elo import calculate_elo_update

        ratings = {
            "alice": (1600.0, 1400.0),
            "bob": (1300.0, 1700.0),
            "carol": (1500.0, 1900.0),
            "dave": (1800.0, 1500.0),
        }

        # Internal [offense, defense]: R1=(1600+1700)/2=1650, R2=(1500+1500)/2=1500.
        updated = calculate_elo_update(ratings, ["alice", "bob"], ["carol", "dave"], 5, 2)

        # Verify inactive slots are completely untouched.
        self.assertEqual(updated["alice"][1], 1400.0)
        self.assertEqual(updated["bob"][0], 1300.0)
        self.assertEqual(updated["carol"][1], 1900.0)
        self.assertEqual(updated["dave"][0], 1800.0)

        # Active slots change symmetrically by exact delta.
        delta = updated["alice"][0] - 1600.0
        self.assertGreater(delta, 0.0)
        self.assertAlmostEqual(updated["bob"][1] - 1700.0, delta, places=10)
        self.assertAlmostEqual(updated["carol"][0] - 1500.0, -delta, places=10)
        self.assertAlmostEqual(updated["dave"][1] - 1500.0, -delta, places=10)
        # Expected for R1=1650, R2=1500, 5-2: delta=12.318373224079249
        self.assertAlmostEqual(delta, 12.318373224079249, places=9)

    def test_replay_elo_preserves_float_precision_and_excludes_voided_matches(self) -> None:
        from services.elo import calculate_elo_update, replay_elo_from_records

        records = [
            {
                "id": "m1",
                "timestamp": "2026-01-01T10:00:00.000000Z",
                "team1": ["alice"],
                "team2": ["bob"],
                "score1": 5,
                "score2": 3,
                "status": "active",
            },
            {
                "id": "m2",
                "timestamp": "2026-01-02T10:00:00.000000Z",
                "team1": ["carol"],
                "team2": ["dave"],
                "score1": 5,
                "score2": 0,
                "status": "voided",
            },
            {
                "id": "m3",
                "timestamp": "2026-01-03T10:00:00.000000Z",
                "team1": ["alice"],
                "team2": ["bob"],
                "score1": 5,
                "score2": 4,
                "status": "active",
            },
        ]

        replayed = replay_elo_from_records(records)
        self.assertEqual(set(replayed.keys()), {"alice", "bob"})

        # Exact chained float calculation (no intermediate rounding).
        step1 = calculate_elo_update(
            {"alice": (1500.0, 1500.0), "bob": (1500.0, 1500.0)}, ["alice"], ["bob"], 5, 3
        )
        step2 = calculate_elo_update(step1, ["alice"], ["bob"], 5, 4)
        self.assertAlmostEqual(replayed["alice"][0], step2["alice"][0], places=12)
        self.assertAlmostEqual(replayed["bob"][0], step2["bob"][0], places=12)

    def test_elo_leaderboard_rounding_tie_ranks_omits_unplayed_and_trueskill_fields(self) -> None:
        from services.leaderboard import load_leaderboard

        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with shelve.open(str(tmp_path / "playerdb")) as players:
                for name in ("alice", "bob", "carol", "dave", "unplayed"):
                    players[name] = (trueskill.Rating(), trueskill.Rating())

            store = ShelveWriteStore(tmp_path)
            # Symmetric doubles match: alice/bob win 5-3 over carol/dave.
            # alice (off) and bob (def) gain identical delta -> tied rank "1-2".
            # carol (off) and dave (def) lose identical delta -> tied rank "3-4".
            # unplayed has zero active matches -> omitted from Elo leaderboard.
            store.submit_match(["alice", "bob"], ["carol", "dave"], 5, 3, source="test")

            rows = load_leaderboard(
                store, limit=50, scope="all", include_player_id=True, system="elo"
            )
            names = [row["player_id"] for row in rows]
            self.assertEqual(set(names), {"alice", "bob", "carol", "dave"})
            self.assertNotIn("unplayed", names)

            by_id = {row["player_id"]: row for row in rows}
            # Each player starts at 1500; delta = 16 * ln(3) ≈ 17.5778.
            # alice: off=1517.5778 -> 1518, def=1500 -> 1500, total=1508.7889 -> 1509.
            # bob:   off=1500 -> 1500, def=1517.5778 -> 1518, total=1508.7889 -> 1509.
            self.assertEqual(by_id["alice"]["rank"], "1-2")
            self.assertEqual(by_id["bob"]["rank"], "1-2")
            self.assertEqual(by_id["carol"]["rank"], "3-4")
            self.assertEqual(by_id["dave"]["rank"], "3-4")

            self.assertIs(type(by_id["alice"]["level"]), int)
            self.assertIs(type(by_id["alice"]["offense_level"]), int)
            self.assertIs(type(by_id["alice"]["defense_level"]), int)
            self.assertEqual(by_id["alice"]["level"], 1509)
            self.assertEqual(by_id["alice"]["offense_level"], 1518)
            self.assertEqual(by_id["alice"]["defense_level"], 1500)
            self.assertEqual(by_id["bob"]["offense_level"], 1500)
            self.assertEqual(by_id["bob"]["defense_level"], 1518)
            self.assertEqual(by_id["carol"]["level"], 1491)

            for row in rows:
                for forbidden in ("offense_mu", "offense_sigma", "defense_mu", "defense_sigma"):
                    self.assertNotIn(forbidden, row)

    def test_elo_scope_semantics_improved_profile_deltas_and_void_restore_parity(self) -> None:
        from services.elo import calculate_elo_update, elo_total
        from services.leaderboard import load_leaderboard
        from services.match_history import (
            query_player_profile_from_records,
            query_player_stats_from_records,
        )
        from services.phone_write_store import NeonWriteStore

        # Two matches: m1 outside scope (last month), m2 inside scope (this week, doubles).
        m1 = {
            "id": "m1",
            "timestamp": "2026-01-05T10:00:00.000000Z",
            "team1": ["alice"],
            "team2": ["bob"],
            "winner": ["alice"],
            "score1": 5,
            "score2": 3,
            "players": [],
            "status": "active",
        }
        m2 = {
            "id": "m2",
            "timestamp": "2026-03-10T10:00:00.000000Z",
            "team1": ["alice", "carol"],
            "team2": ["bob", "dave"],
            "winner": ["alice", "carol"],
            "score1": 5,
            "score2": 2,
            "players": [],
            "status": "active",
        }
        all_records = [m1, m2]
        scoped_records = [m2]

        # Compute independent expected all-time Elo across m1 -> m2.
        r0 = {n: (1500.0, 1500.0) for n in ("alice", "bob", "carol", "dave")}
        after_m1 = {**r0, **calculate_elo_update(r0, ["alice"], ["bob"], 5, 3)}
        after_m2 = {
            **after_m1,
            **calculate_elo_update(after_m1, ["alice", "carol"], ["bob", "dave"], 5, 2),
        }

        expected_alice_improved = round(elo_total(after_m2["alice"]) - elo_total(after_m1["alice"]))
        expected_alice_m2_off_delta = round(after_m2["alice"][0] - after_m1["alice"][0])

        stats = query_player_stats_from_records(all_records, scoped_records, system="elo")
        self.assertIs(type(stats["alice"]["improved"]), int)
        self.assertEqual(stats["alice"]["improved"], expected_alice_improved)

        profile = query_player_profile_from_records(
            all_records, scoped_records, "alice", recent_limit=5, system="elo"
        )
        self.assertEqual(len(profile["recent_matches"]), 1)
        m2_delta = profile["recent_matches"][0]["delta"]
        self.assertIs(type(m2_delta["offense"]), int)
        self.assertIs(type(m2_delta["defense"]), int)
        self.assertEqual(m2_delta["offense"], expected_alice_m2_off_delta)
        self.assertEqual(m2_delta["defense"], 0)
        self.assertEqual(profile["trend"], {"offense": expected_alice_m2_off_delta, "defense": 0})

        # Verify void/restore and Shelve vs Neon read parity using identical history records.
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with shelve.open(str(tmp_path / "playerdb")) as players:
                for name in ("alice", "bob", "carol", "dave"):
                    players[name] = (trueskill.Rating(), trueskill.Rating())

            shelve_store = ShelveWriteStore(tmp_path)
            first = shelve_store.submit_match(["alice"], ["bob"], 5, 3, source="test")
            shelve_store.submit_match(["alice", "carol"], ["bob", "dave"], 5, 2, source="test")

            before_void = load_leaderboard(shelve_store, system="elo")
            shelve_store.change_match_status(
                first["match_id"],
                "voided",
                "user_admin",
                "Mistake",
                "void-elo-1",
                expected_version=1,
            )
            after_void = load_leaderboard(shelve_store, system="elo")
            self.assertNotEqual(before_void, after_void)

            shelve_store.change_match_status(
                first["match_id"],
                "active",
                "user_admin",
                "Restore",
                "restore-elo-1",
                expected_version=2,
            )
            after_restore = load_leaderboard(shelve_store, system="elo")
            self.assertEqual(before_void, after_restore)

            # Parity check: NeonWriteStore over identical active records matches ShelveWriteStore.
            active_records = [
                record
                for _, record in sorted(shelve_store._all_history_records().items())
                if record.get("status", "active") == "active"
            ]

            class StubNeonStore(NeonWriteStore):
                def __init__(self, records):
                    self._records = records

                def _history_records(self):
                    return list(self._records)

            neon_store = StubNeonStore(active_records)
            for scope in ("all", "this_quarter", "this_month", "this_week"):
                self.assertEqual(
                    load_leaderboard(
                        shelve_store, scope=scope, include_player_id=True, system="elo"
                    ),
                    load_leaderboard(neon_store, scope=scope, include_player_id=True, system="elo"),
                )
                self.assertEqual(
                    shelve_store.query_player_stats(scope=scope, system="elo"),
                    neon_store.query_player_stats(scope=scope, system="elo"),
                )
                self.assertEqual(
                    shelve_store.query_player_profile("alice", scope=scope, system="elo"),
                    neon_store.query_player_profile("alice", scope=scope, system="elo"),
                )


class FormScoreTests(unittest.TestCase):
    def test_form_score_uses_last_five_neutral_fill_with_system_and_store_parity(self) -> None:
        from services.match_history import (
            query_player_profile_from_records,
            query_player_stats_from_records,
        )
        from services.phone_write_store import NeonWriteStore

        def make_record(idx: int, winner: str, loser: str) -> dict:
            rating = {
                "offense_mu": 25.0,
                "offense_sigma": 8.333,
                "defense_mu": 25.0,
                "defense_sigma": 8.333,
            }
            return {
                "id": f"m{idx:02d}",
                "timestamp": f"2026-06-01T10:{idx:02d}:00.000000Z",
                "team1": [winner],
                "team2": [loser],
                "winner": [winner],
                "score1": 5,
                "score2": 3,
                "status": "active",
                "players": [
                    {"name": winner, "before": rating, "after": rating},
                    {"name": loser, "before": rating, "after": rating},
                ],
            }

        # Build independent outcomes for each player against dedicated sparring partners:
        # - hot:    WWWWW (1.0)
        # - four:   WWWW (0.9)
        # - three:  WWW (0.8)
        # - slip:   WWWWL (0.8)
        # - climb:  LWW (0.6)
        # - single: W (0.6)
        # - split:  LLWW (0.5)
        # - cold:   WWWWWWLLLLL (11 matches: win_rate=0.545, recent_form_5="LLLLL", form_score=0.0)
        patterns = {
            "hot": "WWWWW",
            "four": "WWWW",
            "three": "WWW",
            "slip": "WWWWL",
            "climb": "LWW",
            "single": "W",
            "split": "LLWW",
            "cold": "WWWWWWLLLLL",
        }
        expected_form_scores = {
            "hot": ("WWWWW", 1.0),
            "four": ("WWWW", 0.9),
            "three": ("WWW", 0.8),
            "slip": ("WWWWL", 0.8),
            "climb": ("LWW", 0.6),
            "single": ("W", 0.6),
            "split": ("LLWW", 0.5),
            "cold": ("LLLLL", 0.0),
        }

        records: list[dict] = []
        idx = 1
        for player, seq in patterns.items():
            opponent = f"opp_{player}"
            for outcome in seq:
                if outcome == "W":
                    records.append(make_record(idx, player, opponent))
                else:
                    records.append(make_record(idx, opponent, player))
                idx += 1

        ts_stats = query_player_stats_from_records(records, records, system="trueskill")
        elo_stats = query_player_stats_from_records(records, records, system="elo")

        for player, (expected_form, expected_score) in expected_form_scores.items():
            self.assertEqual(ts_stats[player]["recent_form_5"], expected_form)
            self.assertEqual(ts_stats[player]["form_score"], expected_score)
            self.assertEqual(elo_stats[player]["recent_form_5"], expected_form)
            self.assertEqual(elo_stats[player]["form_score"], expected_score)

        # All-period win_rate is preserved and independent of the 5-match form_score.
        self.assertEqual(ts_stats["cold"]["win_rate"], round(6 / 11, 3))
        self.assertEqual(ts_stats["cold"]["form_score"], 0.0)

        # 0-match player profile has form_score=None and empty recent_form_5 in both systems.
        for system in ("trueskill", "elo"):
            inactive_profile = query_player_profile_from_records(
                records, records, "inactive_player", system=system
            )
            self.assertEqual(inactive_profile["summary"]["recent_form_5"], "")
            self.assertIsNone(inactive_profile["summary"]["form_score"])
            active_profile = query_player_profile_from_records(
                records, records, "climb", system=system
            )
            self.assertEqual(active_profile["summary"]["recent_form_5"], "LWW")
            self.assertEqual(active_profile["summary"]["form_score"], 0.6)

        # ShelveWriteStore and NeonWriteStore produce identical form_score values across systems.
        with TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            with shelve.open(str(tmp_path / "playerdb")) as players:
                for name in ("alice", "bob", "zoe"):
                    players[name] = (trueskill.Rating(), trueskill.Rating())

            shelve_store = ShelveWriteStore(tmp_path)
            shelve_store.submit_match(["alice"], ["bob"], 5, 3, source="test")
            shelve_store.submit_match(["bob"], ["alice"], 5, 2, source="test")
            shelve_store.submit_match(["alice"], ["bob"], 5, 1, source="test")

            active_records = [
                record
                for _, record in sorted(shelve_store._all_history_records().items())
                if record.get("status", "active") == "active"
            ]

            class StubNeonStore(NeonWriteStore):
                def __init__(self, store_records):
                    self._records = store_records

                def _history_records(self):
                    return list(self._records)

            neon_store = StubNeonStore(active_records)
            for system in ("trueskill", "elo"):
                shelve_stats = shelve_store.query_player_stats(scope="all", system=system)
                neon_stats = neon_store.query_player_stats(scope="all", system=system)
                self.assertEqual(shelve_stats["alice"]["recent_form_5"], "WLW")
                self.assertEqual(shelve_stats["alice"]["form_score"], 0.6)
                self.assertEqual(shelve_stats["bob"]["recent_form_5"], "LWL")
                self.assertEqual(shelve_stats["bob"]["form_score"], 0.4)
                self.assertEqual(shelve_stats, neon_stats)

                shelve_zoe = shelve_store.query_player_profile("zoe", scope="all", system=system)
                neon_zoe = neon_store.query_player_profile("zoe", scope="all", system=system)
                self.assertIsNone(shelve_zoe["summary"]["form_score"])
                self.assertEqual(shelve_zoe, neon_zoe)


if __name__ == "__main__":
    unittest.main()
