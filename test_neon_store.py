from __future__ import annotations

import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import trueskill

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from services.auth import NeonUserRoleStore  # noqa: E402
from services.neon_data_safety import (  # noqa: E402
    build_export_artifact,
    restore_export_artifact,
)
from services.neon_migrations import apply_migrations, discover_migrations  # noqa: E402
from services.phone_write_store import NeonWriteStore  # noqa: E402
from services.store_contracts import LifecycleConflict, ReplayParityError  # noqa: E402

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "TEST_DATABASE_URL is required for Neon store integration tests")
class NeonWriteStoreIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        assert DATABASE_URL is not None
        self.database_url = DATABASE_URL
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("DROP TABLE IF EXISTS tournaments")
                cur.execute("DROP TABLE IF EXISTS player_events")
                cur.execute("DROP TABLE IF EXISTS player_presence")
                cur.execute("DROP TABLE IF EXISTS match_events")
                cur.execute("DROP TABLE IF EXISTS recent_players")
                cur.execute("DROP TABLE IF EXISTS match_history")
                cur.execute("DROP TABLE IF EXISTS rating_baselines")
                cur.execute("DROP TABLE IF EXISTS app_users")
                cur.execute("DROP TABLE IF EXISTS players")
                cur.execute("DROP TABLE IF EXISTS schema_migrations")
            apply_migrations(conn)
            with conn.cursor() as cur:
                default = trueskill.Rating()
                cur.executemany(
                    """
                    INSERT INTO players (
                        name, offense_mu, offense_sigma, defense_mu, defense_sigma
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    [
                        (name, default.mu, default.sigma, default.mu, default.sigma)
                        for name in ("alice", "bob")
                    ],
                )
                cur.execute(
                    """
                    INSERT INTO rating_baselines (
                        player_name, offense_mu, offense_sigma,
                        defense_mu, defense_sigma, source
                    )
                    SELECT name, offense_mu, offense_sigma,
                           defense_mu, defense_sigma, 'test'
                    FROM players
                    """
                )

    def test_tournament_result_rolls_back_retries_and_restores_with_the_canonical_match(
        self,
    ) -> None:
        store = NeonWriteStore(self.database_url)
        store.add_player("chris")
        store.add_player("david")
        team1, team2 = ["alice", "bob"], ["chris", "david"]
        draft = store.preview_tournament(
            {
                "players": team1 + team2,
                "pairing": "chosen",
                "pairs": [team1, team2],
                "placement": "seeded",
                "group_stage": False,
                "knockout_stage": True,
            }
        )
        tournament_id = draft["id"]
        assert isinstance(tournament_id, str)
        store.change_tournament(tournament_id, "confirm", "test_operator")
        fixture = {"tournament_id": tournament_id, "fixture_id": "knockout-1-1"}
        before = store.get_player_ratings(team1 + team2)
        with psycopg.connect(self.database_url, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("ALTER TABLE match_events ADD CHECK (actor_subject <> 'reject_tournament')")
        with self.assertRaises(psycopg.errors.CheckViolation):
            store.submit_match(
                team1, team2, 5, 2, "tournament", "reject_tournament", "failed", fixture
            )
        self.assertEqual(store.get_player_ratings(team1 + team2), before)
        self.assertEqual(store.tournament_views(tournament_id)[0]["status"], "ongoing")
        self.assertEqual(store.list_match_lifecycle(), [])

        def submit(key):
            return NeonWriteStore(self.database_url).submit_match(
                team1, team2, 5, 2, "tournament", "test_operator", key, fixture
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, retry = list(pool.map(submit, ("same-key", "same-key")))
        self.assertEqual(first, retry)
        with self.assertRaisesRegex(LifecycleConflict, "already has an active result"):
            submit("different-key")
        self.assertEqual(len(store.list_match_lifecycle()), 1)
        completed = store.tournament_views(tournament_id)
        self.assertEqual(completed[0]["champion"], 1)
        with self.assertRaisesRegex(LifecycleConflict, "enrolled in a confirmed tournament"):
            store.preview_player_deletion("bob")

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            artifact = build_export_artifact(conn)
            self.assertTrue(artifact["integrity"]["ok"], artifact["integrity"]["checks"])
            with conn.cursor() as cur:
                cur.execute(
                    """
                    TRUNCATE tournaments, player_events, player_presence, match_events,
                             recent_players, match_history, rating_baselines, app_users, players
                    """
                )
            result = restore_export_artifact(conn, artifact)
            self.assertTrue(result["ok"])
        self.assertEqual(store.tournament_views(tournament_id), completed)
        store.change_match_status(
            first["match_id"], "voided", "test_admin", "Score review", "void", 1
        )
        self.assertEqual(store.tournament_views(tournament_id)[0]["status"], "ongoing")
        store.change_match_status(
            first["match_id"], "active", "test_admin", "Score verified", "restore", 2
        )
        self.assertEqual(store.tournament_views(tournament_id), completed)

    def test_submit_match_rolls_back_ratings_when_history_insert_fails(self) -> None:
        store = NeonWriteStore(self.database_url)
        before = store.get_player_ratings(["alice", "bob"])

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("DROP TABLE match_history CASCADE")

        with self.assertRaises(psycopg.errors.UndefinedTable):
            store.submit_match(["alice"], ["bob"], 5, 3, source="test")

        after = store.get_player_ratings(["alice", "bob"])
        for name in ("alice", "bob"):
            self.assertAlmostEqual(after[name][0].mu, before[name][0].mu, places=10)
            self.assertAlmostEqual(after[name][0].sigma, before[name][0].sigma, places=10)
            self.assertAlmostEqual(after[name][1].mu, before[name][1].mu, places=10)
            self.assertAlmostEqual(after[name][1].sigma, before[name][1].sigma, places=10)

    def test_user_role_store_excludes_disabled_users(self) -> None:
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO app_users (
                        provider_subject, display_name, role, status
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    [
                        ("user_active", "Active Operator", "operator", "active"),
                        ("user_disabled", "Disabled Admin", "admin", "disabled"),
                    ],
                )

        role_store = NeonUserRoleStore(self.database_url)
        actor = role_store.resolve_actor("user_active")
        self.assertIsNotNone(actor)
        assert actor is not None
        self.assertEqual(actor.role, "operator")
        self.assertIsNone(role_store.resolve_actor("user_disabled"))

    def test_submit_match_persists_actor_event_and_idempotency(self) -> None:
        store = NeonWriteStore(self.database_url)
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
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT submitted_by, status FROM match_history")
                self.assertEqual(cur.fetchall(), [("user_operator", "active")])
                cur.execute("SELECT event_type, actor_subject, request_id FROM match_events")
                self.assertEqual(
                    cur.fetchall(),
                    [("submit", "user_operator", "request-1")],
                )

    def test_match_counts_skip_voided_matches_and_earlier_days(self) -> None:
        store = NeonWriteStore(self.database_url)
        submitted = store.submit_match(["alice"], ["bob"], 5, 3, source="test")
        earlier = datetime.now(timezone.utc) - timedelta(hours=1)
        later = datetime.now(timezone.utc) + timedelta(hours=1)

        self.assertEqual(store.query_match_counts(earlier), {"alice": 1, "bob": 1})
        self.assertEqual(store.query_match_counts(later), {})

        store.change_match_status(
            submitted["match_id"], "voided", "user_admin", "Incorrect result", "void-counts"
        )
        self.assertEqual(store.query_match_counts(earlier), {})

        store.change_match_status(
            submitted["match_id"], "active", "user_admin", "Correction reversed", "restore-counts"
        )
        self.assertEqual(store.query_match_counts(earlier), {"alice": 1, "bob": 1})

    def test_void_restore_replays_ratings_and_refuses_drift(self) -> None:
        store = NeonWriteStore(self.database_url)
        submitted = store.submit_match(
            ["alice"],
            ["bob"],
            5,
            3,
            source="test",
            idempotency_key="submit-1",
        )
        original = store.get_player_ratings(["alice", "bob"])

        voided = store.change_match_status(
            submitted["match_id"],
            "voided",
            "user_admin",
            "Incorrect result",
            "void-1",
            expected_version=1,
        )
        self.assertEqual(voided["status"], "voided")
        self.assertEqual(store.query_h2h("alice", "bob")["matches"], 0)

        restored = store.change_match_status(
            submitted["match_id"],
            "active",
            "user_admin",
            "Correction reversed",
            "restore-1",
            expected_version=2,
        )
        self.assertEqual(restored["status"], "active")
        after_restore = store.get_player_ratings(["alice", "bob"])
        for name in original:
            self.assertAlmostEqual(after_restore[name][0].mu, original[name][0].mu)
            self.assertAlmostEqual(after_restore[name][1].mu, original[name][1].mu)

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE players SET offense_mu = 99 WHERE name = 'alice'")
        with self.assertRaises(ReplayParityError):
            store.change_match_status(
                submitted["match_id"],
                "voided",
                "user_admin",
                "Blocked drift",
                "void-drift",
            )

    def test_lifecycle_transaction_rolls_back_status_and_event_on_rating_failure(self) -> None:
        store = NeonWriteStore(self.database_url)
        submitted = store.submit_match(
            ["alice"],
            ["bob"],
            5,
            3,
            source="test",
            idempotency_key="submit-rollback",
        )

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE OR REPLACE FUNCTION reject_rating_update() RETURNS trigger AS $$
                    BEGIN
                        RAISE EXCEPTION 'forced rating update failure';
                    END;
                    $$ LANGUAGE plpgsql
                    """
                )
                cur.execute(
                    """
                    CREATE TRIGGER reject_rating_update
                    BEFORE UPDATE ON players
                    FOR EACH ROW EXECUTE FUNCTION reject_rating_update()
                    """
                )

        with self.assertRaises(psycopg.errors.RaiseException):
            store.change_match_status(
                submitted["match_id"],
                "voided",
                "user_admin",
                "Must roll back",
                "void-rollback",
            )

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status, version FROM match_history WHERE id = %s",
                    (submitted["match_id"],),
                )
                self.assertEqual(cur.fetchone(), ("active", 1))
                cur.execute("SELECT event_type FROM match_events ORDER BY created_at, id")
                self.assertEqual(cur.fetchall(), [("submit",)])

    def test_export_restore_drill_preserves_checksums_and_replay(self) -> None:
        store = NeonWriteStore(self.database_url)
        store.submit_match(
            ["alice"],
            ["bob"],
            5,
            3,
            source="restore-drill",
            actor_subject="user_operator",
            idempotency_key="restore-drill-submit",
        )
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            artifact = build_export_artifact(conn)
            self.assertTrue(artifact["integrity"]["ok"])
            with conn.cursor() as cur:
                cur.execute(
                    """
                    TRUNCATE player_events, player_presence, match_events,
                             recent_players, match_history, rating_baselines,
                             app_users, players
                    """
                )

        with psycopg.connect(self.database_url, autocommit=False) as conn:
            restored = restore_export_artifact(conn, artifact)
            conn.commit()

        self.assertTrue(restored["ok"])
        self.assertEqual(
            restored["table_sha256"],
            artifact["integrity"]["table_sha256"],
        )

    def test_legacy_lifecycle_backfill_is_idempotent_and_replay_safe(self) -> None:
        store = NeonWriteStore(self.database_url)
        store.submit_match(
            ["alice"],
            ["bob"],
            5,
            3,
            source="legacy-backfill",
            idempotency_key="legacy-backfill-submit",
        )
        backfill = next(
            migration for migration in discover_migrations() if migration.version == "0004"
        )

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM match_events")
                cur.execute("DELETE FROM rating_baselines")
                cur.execute("UPDATE match_history SET submitted_by = NULL")
                cur.execute(backfill.sql)
                cur.execute(backfill.sql)
                cur.execute("SELECT COUNT(*) FROM rating_baselines")
                self.assertEqual(cur.fetchone()[0], 2)
                cur.execute("SELECT event_type, actor_subject, reason FROM match_events")
                self.assertEqual(
                    cur.fetchall(),
                    [
                        (
                            "submit",
                            "migration:neon-legacy",
                            "Backfilled existing Neon history",
                        )
                    ],
                )

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            artifact = build_export_artifact(conn)
        self.assertTrue(artifact["integrity"]["ok"])

    def test_presence_set_get_clear_and_expiry_filters_stale_rows(self) -> None:
        store = NeonWriteStore(self.database_url)

        self.assertEqual(store.list_active_presence(), [])

        store.set_presence("alice", True)
        store.set_presence("bob", True)
        self.assertEqual(store.list_active_presence(), ["alice", "bob"])

        # Re-marking active should refresh the expiry (upsert), not duplicate the row.
        store.set_presence("alice", True)
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM player_presence")
                self.assertEqual(cur.fetchone()[0], 2)

        store.set_presence("bob", False)
        self.assertEqual(store.list_active_presence(), ["alice"])

        # GET-time filtering: an expired row is excluded even before any
        # active cleanup/sweep runs.
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE player_presence SET expires_at = NOW() - INTERVAL '1 second' "
                    "WHERE player_name = 'alice'"
                )
        self.assertEqual(store.list_active_presence(), [])

        store.set_presence("alice", True)
        store.clear_presence()
        self.assertEqual(store.list_active_presence(), [])

    def test_list_match_lifecycle_batches_events_for_multiple_matches(self) -> None:
        store = NeonWriteStore(self.database_url)
        first = store.submit_match(
            ["alice"],
            ["bob"],
            5,
            3,
            source="test",
            actor_subject="user_operator",
            idempotency_key="lifecycle-batch-1",
        )
        second = store.submit_match(
            ["bob"],
            ["alice"],
            5,
            1,
            source="test",
            actor_subject="user_operator",
            idempotency_key="lifecycle-batch-2",
        )
        store.change_match_status(
            first["match_id"],
            "voided",
            "user_admin",
            "Incorrect result",
            "lifecycle-batch-void-1",
            expected_version=1,
        )

        items = {item["id"]: item for item in store.list_match_lifecycle(limit=10)}
        self.assertEqual(len(items), 2)

        first_events = items[first["match_id"]]["events"]
        self.assertEqual([event["event_type"] for event in first_events], ["submit", "void"])

        second_events = items[second["match_id"]]["events"]
        self.assertEqual([event["event_type"] for event in second_events], ["submit"])

    def test_elo_replay_excludes_voided_matches_and_omits_unplayed_players(self) -> None:
        from services.leaderboard import load_leaderboard

        store = NeonWriteStore(self.database_url)
        store.add_player("unplayed")
        submitted = store.submit_match(
            ["alice"],
            ["bob"],
            5,
            3,
            source="test",
            idempotency_key="elo-neon-1",
        )

        rows = load_leaderboard(store, scope="all", include_player_id=True, system="elo")
        self.assertEqual([row["player_id"] for row in rows], ["alice", "bob"])
        self.assertEqual(rows[0]["level"], 1518)
        self.assertEqual(rows[1]["level"], 1482)

        stats = store.query_player_stats(scope="this_week", system="elo")
        self.assertEqual(stats["alice"]["improved"], 18)
        self.assertEqual(stats["alice"]["form_score"], 0.6)
        self.assertEqual(stats["bob"]["form_score"], 0.4)
        profile = store.query_player_profile("alice", scope="all", system="elo")
        self.assertEqual(profile["trend"], {"offense": 18, "defense": 18})
        self.assertEqual(profile["summary"]["form_score"], 0.6)

        store.change_match_status(
            submitted["match_id"],
            "voided",
            "user_admin",
            "Void Elo test",
            "elo-neon-void-1",
            expected_version=1,
        )
        self.assertEqual(load_leaderboard(store, scope="all", system="elo"), [])
        self.assertIsNone(
            store.query_player_profile("alice", scope="all", system="elo")["summary"]["form_score"]
        )

    def test_delete_player_atomically_recomputes_snapshots_and_passes_export_restore(self) -> None:
        store = NeonWriteStore(self.database_url)
        store.add_player("carol")
        store.add_player("target")
        store.set_presence("target", True)

        m1 = store.submit_match(["alice"], ["target"], 5, 1, source="test", idempotency_key="dp-m1")
        m2 = store.submit_match(["bob"], ["target"], 5, 2, source="test", idempotency_key="dp-m2")
        store.change_match_status(
            m2["match_id"], "voided", "user_admin", "Void target match", "dp-vm2", 1
        )
        m3 = store.submit_match(["alice"], ["bob"], 5, 3, source="test", idempotency_key="dp-m3")
        m4 = store.submit_match(["bob"], ["carol"], 5, 4, source="test", idempotency_key="dp-m4")
        store.change_match_status(
            m4["match_id"], "voided", "user_admin", "Void unrelated", "dp-vm4", 1
        )

        # Admin players list places zero-active-match players first
        admin_players = store.list_admin_players()
        self.assertEqual(admin_players[0]["name"], "carol")

        preview = store.preview_player_deletion("target")
        self.assertEqual(preview["active_matches_to_delete"], 1)
        self.assertEqual(preview["voided_matches_to_delete"], 1)
        self.assertEqual(preview["total_matches_to_delete"], 2)
        affected_names = {entry["name"] for entry in preview["affected_players"]}
        self.assertEqual(affected_names, {"alice", "bob"})

        # Stale state hash rejected without mutating state
        with self.assertRaises(LifecycleConflict):
            store.delete_player(
                "target",
                actor_subject="user_admin",
                reason="Stale hash",
                request_id="dp-stale",
                expected_state_hash="wrong-hash",
            )
        self.assertIn("target", store.list_player_keys())

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT players_payload, record_payload FROM match_history WHERE id = %s",
                    (m4["match_id"],),
                )
                m4_before = cur.fetchone()

        deleted = store.delete_player(
            "target",
            actor_subject="user_admin",
            reason="Inactive account removal",
            request_id="dp-del-1",
            expected_state_hash=str(preview["expected_state_hash"]),
        )
        self.assertEqual(deleted["deleted_match_count"], 2)
        self.assertEqual(set(deleted["deleted_match_ids"]), {m1["match_id"], m2["match_id"]})
        self.assertFalse(deleted["idempotent"])

        # Idempotent replay succeeds even after removal; different player fails
        replayed = store.delete_player(
            "target",
            actor_subject="user_admin",
            reason="Inactive account removal",
            request_id="dp-del-1",
            expected_state_hash="stale-now",
        )
        self.assertTrue(replayed["idempotent"])
        self.assertEqual(replayed["deleted_match_count"], 2)
        with self.assertRaises(LifecycleConflict):
            store.delete_player(
                "carol",
                actor_subject="user_admin",
                reason="Reuse key",
                request_id="dp-del-1",
                expected_state_hash="any",
            )

        self.assertNotIn("target", store.list_player_keys())
        self.assertNotIn("target", store.list_active_presence())

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM match_history ORDER BY id")
                self.assertEqual(
                    {row[0] for row in cur.fetchall()},
                    {m3["match_id"], m4["match_id"]},
                )
                cur.execute(
                    "SELECT players_payload, record_payload FROM match_history WHERE id = %s",
                    (m4["match_id"],),
                )
                self.assertEqual(cur.fetchone(), m4_before)
                cur.execute(
                    "SELECT players_payload, record_payload FROM match_history WHERE id = %s",
                    (m3["match_id"],),
                )
                m3_players_payload, m3_record_payload = cur.fetchone()
                self.assertEqual(m3_record_payload["players"], m3_players_payload)
                m3_alice = {p["name"]: p for p in m3_players_payload}["alice"]
                self.assertAlmostEqual(m3_alice["before"]["offense_mu"], 25.0, places=10)

            artifact = build_export_artifact(conn)
            self.assertTrue(artifact["integrity"]["ok"], artifact["integrity"])
            self.assertEqual(artifact["integrity"]["table_counts"]["player_events"], 1)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    TRUNCATE player_events, player_presence, match_events,
                             recent_players, match_history, rating_baselines,
                             app_users, players
                    """
                )

        with psycopg.connect(self.database_url, autocommit=False) as conn:
            restored = restore_export_artifact(conn, artifact)
            conn.commit()
        self.assertTrue(restored["ok"])

        # Deleted player name can be re-created cleanly
        store.add_player("target")
        self.assertIn("target", store.list_player_keys())

        # Pre-existing rating drift aborts deletion with ReplayParityError
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE players SET offense_mu = 99 WHERE name = 'alice'")
        with self.assertRaises(ReplayParityError):
            store.delete_player(
                "target",
                actor_subject="user_admin",
                reason="Drift check",
                request_id="dp-drift",
                expected_state_hash="any",
            )
        self.assertIn("target", store.list_player_keys())

    def test_delete_player_rolls_back_entire_transaction_on_forced_failure(self) -> None:
        store = NeonWriteStore(self.database_url)
        store.add_player("target")
        store.set_presence("target", True)
        m1 = store.submit_match(
            ["alice"], ["target"], 5, 2, source="test", idempotency_key="dp-rb-1"
        )
        preview = store.preview_player_deletion("target")
        ratings_before = store.get_player_ratings(["alice", "bob", "target"])

        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE OR REPLACE FUNCTION reject_player_event_insert() RETURNS trigger AS $$
                    BEGIN
                        RAISE EXCEPTION 'forced player event insert failure';
                    END;
                    $$ LANGUAGE plpgsql
                    """
                )
                cur.execute(
                    """
                    CREATE TRIGGER reject_player_event_insert
                    BEFORE INSERT ON player_events
                    FOR EACH ROW EXECUTE FUNCTION reject_player_event_insert()
                    """
                )

        with self.assertRaises(psycopg.errors.RaiseException):
            store.delete_player(
                "target",
                actor_subject="user_admin",
                reason="Must roll back",
                request_id="dp-rb-del",
                expected_state_hash=str(preview["expected_state_hash"]),
            )

        self.assertIn("target", store.list_player_keys())
        self.assertIn("target", store.list_active_presence())
        ratings_after = store.get_player_ratings(["alice", "bob", "target"])
        for name in ("alice", "bob", "target"):
            self.assertAlmostEqual(ratings_after[name][0].mu, ratings_before[name][0].mu, places=10)
            self.assertAlmostEqual(ratings_after[name][1].mu, ratings_before[name][1].mu, places=10)
        with psycopg.connect(self.database_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM match_history WHERE id = %s", (m1["match_id"],))
                self.assertEqual(cur.fetchone(), (m1["match_id"],))
                cur.execute("SELECT COUNT(*) FROM player_events")
                self.assertEqual(cur.fetchone()[0], 0)

    def test_public_analytics_and_h2h_exclude_voided_matches_and_private_fields(self) -> None:
        import json

        store = NeonWriteStore(self.database_url)
        store.add_player("carol")
        store.add_player("dave")
        store.submit_match(
            ["alice", "carol"],
            ["bob", "dave"],
            5,
            0,
            source="test",
            actor_subject="user_clerk_private",
            idempotency_key="analytics-neon-1",
        )
        voided = store.submit_match(
            ["alice"],
            ["bob"],
            0,
            5,
            source="test",
            actor_subject="user_clerk_private",
            idempotency_key="analytics-neon-void",
        )
        store.change_match_status(
            voided["match_id"],
            "voided",
            "user_admin_private",
            "Voided for analytics test",
            "analytics-neon-void-req",
            expected_version=1,
        )

        analytics = store.query_analytics(scope="all", system="trueskill", mode="all")
        self.assertEqual(analytics["overview"]["total_matches"], 1)
        self.assertEqual(analytics["notable_matches"]["shutouts"][0]["team1"], ["Carol", "Alice"])
        serialized_analytics = json.dumps(analytics)
        self.assertNotIn("user_clerk_private", serialized_analytics)
        self.assertNotIn("user_admin_private", serialized_analytics)
        self.assertNotIn("analytics-neon-1", serialized_analytics)

        h2h = store.query_public_h2h("alice", "bob", scope="all", system="elo", mode="all")
        self.assertEqual(h2h["as_opponents"]["matches"], 1)
        self.assertEqual(h2h["as_opponents"]["p1_wins"], 1)
        serialized_h2h = json.dumps(h2h)
        self.assertNotIn("user_clerk_private", serialized_h2h)


if __name__ == "__main__":
    unittest.main()
