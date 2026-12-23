from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import trueskill
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from phone_api import create_app  # noqa: E402
from services.analytics import (  # noqa: E402
    build_analytics_from_records,
    build_public_h2h_from_records,
)
from services.match_service import calculate_rating_update  # noqa: E402
from services.phone_write_store import NeonWriteStore, ShelveWriteStore  # noqa: E402


def _rating_dict(rating: tuple[trueskill.Rating, trueskill.Rating]) -> dict[str, float]:
    return {
        "offense_mu": float(rating[0].mu),
        "offense_sigma": float(rating[0].sigma),
        "defense_mu": float(rating[1].mu),
        "defense_sigma": float(rating[1].sigma),
    }


def _make_history(
    matches: list[tuple[str, list[str], list[str], int, int, str]],
) -> list[dict[str, object]]:
    """Build realistic ordered MatchRecord dicts by replaying TrueSkill ratings."""
    ratings: dict[str, tuple[trueskill.Rating, trueskill.Rating]] = {}
    records: list[dict[str, object]] = []
    for index, (ts, team1, team2, score1, score2, status) in enumerate(matches, start=1):
        t1 = [name.lower() for name in team1]
        t2 = [name.lower() for name in team2]
        participants = t1 + t2
        for name in participants:
            ratings.setdefault(name, (trueskill.Rating(), trueskill.Rating()))
        before = {name: ratings[name] for name in participants}
        if status == "active":
            updated = calculate_rating_update(ratings, t1, t2, score1, score2)
            for name in participants:
                ratings[name] = updated[name]
            after = {name: ratings[name] for name in participants}
        else:
            after = dict(before)
        winner = t1 if score1 > score2 else (t2 if score2 > score1 else [])
        records.append(
            {
                "id": f"{ts}_{index:04d}",
                "timestamp": ts,
                "source": "test",
                "team1": t1,
                "team2": t2,
                "winner": winner,
                "score1": score1,
                "score2": score2,
                "players": [
                    {
                        "name": name,
                        "before": _rating_dict(before[name]),
                        "after": _rating_dict(after[name]),
                    }
                    for name in participants
                ],
                "status": status,
                "version": 1,
                "submitted_by": "user_secret_clerk_sub",
                "idempotency_key": f"idem-{index}",
            }
        )
    return records


class AnalyticsOverviewTests(unittest.TestCase):
    def test_empty_history_returns_zeroed_overview_without_errors(self) -> None:
        result = build_analytics_from_records([], [], scope="all", system="trueskill", mode="all")

        overview = result["overview"]
        self.assertEqual(overview["total_matches"], 0)
        self.assertEqual(overview["active_players"], 0)
        self.assertEqual(overview["singles_matches"], 0)
        self.assertEqual(overview["doubles_matches"], 0)
        self.assertEqual(overview["shutouts"]["count"], 0)
        self.assertEqual(overview["shutouts"]["pct"], 0.0)
        self.assertEqual(overview["thrillers"]["count"], 0)
        self.assertEqual(overview["thrillers"]["pct"], 0.0)
        self.assertEqual(overview["avg_goal_margin"], 0.0)
        self.assertIsNone(overview["prediction_accuracy"]["accuracy"])
        self.assertEqual(overview["prediction_accuracy"]["predicted_matches"], 0)
        self.assertEqual(result["volume"]["buckets"], [])
        self.assertEqual(result["match_timestamps"], [])
        self.assertEqual(
            [item["scoreline"] for item in result["scorelines"]],
            ["5-0", "5-1", "5-2", "5-3", "5-4"],
        )

    def test_overview_kpis_voided_exclusion_and_prediction_accuracy(self) -> None:
        records = _make_history(
            [
                # Match 1: equal defaults -> exact 50% toss-up, excluded from prediction accuracy.
                ("2026-01-10T10:00:00.000000Z", ["alice"], ["bob"], 5, 0, "active"),
                # Voided match: must be completely excluded.
                ("2026-01-11T10:00:00.000000Z", ["alice"], ["bob"], 0, 5, "voided"),
                # Match 2: alice favored vs bob, alice wins 5-4 (thriller) -> correct prediction.
                ("2026-01-15T14:30:00.000000Z", ["alice"], ["bob"], 5, 4, "active"),
                # Match 3: [alice, carol] favored over [bob, dave], underdog wins 5-2 -> upset.
                (
                    "2026-02-02T18:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    2,
                    5,
                    "active",
                ),
            ]
        )

        for system in ("trueskill", "elo"):
            with self.subTest(system=system):
                result = build_analytics_from_records(
                    records, records, scope="all", system=system, mode="all"
                )
                overview = result["overview"]
                self.assertEqual(overview["total_matches"], 3)
                self.assertEqual(overview["active_players"], 4)
                self.assertEqual(overview["singles_matches"], 2)
                self.assertEqual(overview["doubles_matches"], 1)
                self.assertEqual(overview["shutouts"]["count"], 1)
                self.assertAlmostEqual(overview["shutouts"]["pct"], 1 / 3, places=3)
                self.assertEqual(overview["thrillers"]["count"], 1)
                self.assertAlmostEqual(overview["thrillers"]["pct"], 1 / 3, places=3)
                # Margins: 5, 1, 3 -> avg 3.0
                self.assertAlmostEqual(overview["avg_goal_margin"], 3.0, places=3)
                # Match 1 is 50% toss-up; match 2 favorite won; match 3 underdog won -> 1/2 = 0.5
                pred = overview["prediction_accuracy"]
                self.assertEqual(pred["predicted_matches"], 2)
                self.assertEqual(pred["correct"], 1)
                self.assertEqual(pred["toss_ups"], 1)
                self.assertAlmostEqual(pred["accuracy"], 0.5, places=4)
                # Scorelines
                by_score = {item["scoreline"]: item["count"] for item in result["scorelines"]}
                self.assertEqual(by_score["5-0"], 1)
                self.assertEqual(by_score["5-4"], 1)
                self.assertEqual(by_score["5-2"], 1)
                self.assertEqual(by_score["5-1"], 0)
                self.assertEqual(by_score["5-3"], 0)
                # Volume bucketed by month for scope=all
                self.assertEqual(result["volume"]["granularity"], "month")
                self.assertEqual(
                    [(b["key"], b["total"]) for b in result["volume"]["buckets"]],
                    [("2026-01", 2), ("2026-02", 1)],
                )
                self.assertEqual(len(result["match_timestamps"]), 3)

    def test_volume_granularity_matches_scope(self) -> None:
        records = _make_history(
            [
                ("2026-03-02T10:00:00.000000Z", ["alice"], ["bob"], 5, 3, "active"),
                ("2026-03-04T11:00:00.000000Z", ["alice"], ["bob"], 5, 1, "active"),
            ]
        )
        week_res = build_analytics_from_records(
            records, records, scope="this_week", system="trueskill", mode="all"
        )
        month_res = build_analytics_from_records(
            records, records, scope="this_month", system="trueskill", mode="all"
        )
        quarter_res = build_analytics_from_records(
            records, records, scope="this_quarter", system="trueskill", mode="all"
        )
        self.assertEqual(week_res["volume"]["granularity"], "day")
        self.assertEqual(month_res["volume"]["granularity"], "day")
        self.assertEqual(quarter_res["volume"]["granularity"], "week")
        self.assertEqual(len(month_res["volume"]["buckets"]), 2)
        self.assertEqual(len(quarter_res["volume"]["buckets"]), 1)

    def test_malformed_record_does_not_stall_elo_scoping(self) -> None:
        valid = _make_history(
            [
                ("2026-01-01T10:00:00.000000Z", ["alice"], ["bob"], 5, 1, "active"),
                ("2026-01-03T10:00:00.000000Z", ["alice"], ["bob"], 5, 2, "active"),
            ]
        )
        malformed = {
            "id": "2026-01-02T10:00:00.000000Z_bad",
            "timestamp": "2026-01-02T10:00:00.000000Z",
            "team1": ["alice", "carol"],
            "team2": ["bob"],
            "winner": ["alice", "carol"],
            "score1": 5,
            "score2": 0,
            "players": [],
            "status": "active",
        }
        mixed = [valid[0], malformed, valid[1]]
        elo_res = build_analytics_from_records(mixed, mixed, scope="all", system="elo", mode="all")
        self.assertEqual(elo_res["overview"]["total_matches"], 2)
        self.assertEqual(len(elo_res["trajectories"]["series"]["alice"]), 2)


class AnalyticsTrajectoryAndBreakdownTests(unittest.TestCase):
    def test_trajectories_have_no_10_match_cap_and_use_exposed_trueskill_or_int_elo(self) -> None:
        raw_matches = [
            (f"2026-01-{day:02d}T12:00:00.000000Z", ["alice"], ["bob"], 5, 2, "active")
            for day in range(1, 15)  # 14 matches (> 10 cap)
        ]
        records = _make_history(raw_matches)

        ts_res = build_analytics_from_records(
            records, records, scope="all", system="trueskill", mode="all"
        )
        alice_ts = ts_res["trajectories"]["series"]["alice"]
        self.assertEqual(len(alice_ts), 14)
        # Verify TrueSkill exposed level (mu - 3*sigma) on final match
        final_after = records[-1]["players"][0]["after"]
        expected_off = round(final_after["offense_mu"] - 3.0 * final_after["offense_sigma"], 2)
        expected_def = round(final_after["defense_mu"] - 3.0 * final_after["defense_sigma"], 2)
        expected_total = round((expected_off + expected_def) / 2.0, 2)
        self.assertAlmostEqual(alice_ts[-1]["offense"], expected_off, places=2)
        self.assertAlmostEqual(alice_ts[-1]["defense"], expected_def, places=2)
        self.assertAlmostEqual(alice_ts[-1]["total"], expected_total, places=2)

        elo_res = build_analytics_from_records(
            records, records, scope="all", system="elo", mode="all"
        )
        alice_elo = elo_res["trajectories"]["series"]["alice"]
        self.assertEqual(len(alice_elo), 14)
        for point in alice_elo:
            self.assertIsInstance(point["total"], int)
            self.assertIsInstance(point["offense"], int)
            self.assertIsInstance(point["defense"], int)
        self.assertGreater(alice_elo[-1]["total"], 1500)

    def test_match_mode_filters_matches_while_keeping_unified_ratings(self) -> None:
        # Match 1 is singles (shifts alice & bob); Match 2 uses unified ratings after Match 1.
        records = _make_history(
            [
                ("2026-01-01T10:00:00.000000Z", ["alice"], ["bob"], 5, 0, "active"),
                (
                    "2026-01-02T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    5,
                    3,
                    "active",
                ),
            ]
        )
        for system in ("trueskill", "elo"):
            with self.subTest(system=system):
                all_res = build_analytics_from_records(
                    records, records, scope="all", system=system, mode="all"
                )
                doubles_res = build_analytics_from_records(
                    records, records, scope="all", system=system, mode="doubles"
                )
                # Only the doubles match is plotted when mode=doubles
                self.assertEqual(len(doubles_res["trajectories"]["series"]["alice"]), 1)
                # Unified rating at the doubles match matches the all-mode trajectory point.
                self.assertEqual(
                    doubles_res["trajectories"]["series"]["alice"][0]["total"],
                    all_res["trajectories"]["series"]["alice"][1]["total"],
                )
                # A synthetic doubles-only Elo replay would start alice at 1500 instead.
                if system == "elo":
                    doubles_only_synthetic = build_analytics_from_records(
                        [records[1]], [records[1]], scope="all", system="elo", mode="doubles"
                    )
                    self.assertNotEqual(
                        doubles_res["trajectories"]["series"]["alice"][0]["total"],
                        doubles_only_synthetic["trajectories"]["series"]["alice"][0]["total"],
                    )

    def test_player_breakdown_positional_splits_shutouts_and_clutch(self) -> None:
        # Internal doubles team order is [offense, defense].
        records = _make_history(
            [
                # Match 1 (doubles): alice=off, carol=def WIN 5-0 vs bob=off, dave=def
                (
                    "2026-01-01T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    5,
                    0,
                    "active",
                ),
                # Match 2 (doubles): carol=off, alice=def LOSE 4-5 vs dave=off, bob=def
                (
                    "2026-01-02T10:00:00.000000Z",
                    ["carol", "alice"],
                    ["dave", "bob"],
                    4,
                    5,
                    "active",
                ),
                # Match 3 (singles): alice WIN 5-4 vs bob
                ("2026-01-03T10:00:00.000000Z", ["alice"], ["bob"], 5, 4, "active"),
            ]
        )
        res = build_analytics_from_records(
            records, records, scope="all", system="trueskill", mode="all"
        )
        by_id = {row["player_id"]: row for row in res["player_breakdown"]}

        alice = by_id["alice"]
        self.assertEqual(alice["name"], "Alice")
        self.assertEqual(alice["games"], 3)
        self.assertEqual(alice["wins"], 2)
        self.assertEqual(alice["losses"], 1)
        self.assertAlmostEqual(alice["avg_goal_diff"], (5 - 1 + 1) / 3, places=2)
        self.assertEqual(
            alice["doubles_offense"], {"games": 1, "wins": 1, "losses": 0, "win_rate": 1.0}
        )
        self.assertEqual(
            alice["doubles_defense"], {"games": 1, "wins": 0, "losses": 1, "win_rate": 0.0}
        )
        self.assertEqual(alice["singles"], {"games": 1, "wins": 1, "losses": 0, "win_rate": 1.0})
        self.assertEqual(alice["doubles"], {"games": 2, "wins": 1, "losses": 1, "win_rate": 0.5})
        self.assertEqual(alice["shutouts_won"], 1)
        self.assertEqual(alice["shutouts_suffered"], 0)
        self.assertEqual(alice["clutch_wins"], 1)
        self.assertEqual(alice["clutch_losses"], 1)

        bob = by_id["bob"]
        self.assertEqual(bob["shutouts_won"], 0)
        self.assertEqual(bob["shutouts_suffered"], 1)
        self.assertEqual(
            bob["doubles_offense"], {"games": 1, "wins": 0, "losses": 1, "win_rate": 0.0}
        )
        self.assertEqual(
            bob["doubles_defense"], {"games": 1, "wins": 1, "losses": 0, "win_rate": 1.0}
        )


class AnalyticsDuosRivalriesRecordsAndH2HTests(unittest.TestCase):
    def test_duos_rivalries_min_threshold_synergy_and_singles_mode(self) -> None:
        # 3 doubles meetings between [alice, carol] and [bob, dave], plus 2 singles matches.
        records = _make_history(
            [
                # Build rating gap first: bob beats alice twice in singles so bob is favored later.
                ("2026-01-01T10:00:00.000000Z", ["bob"], ["alice"], 5, 1, "active"),
                ("2026-01-02T10:00:00.000000Z", ["bob"], ["alice"], 5, 2, "active"),
                # [alice, carol] wins 2 of 3 doubles vs [bob, dave] despite starting underdog.
                (
                    "2026-01-03T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    5,
                    3,
                    "active",
                ),
                (
                    "2026-01-04T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    5,
                    2,
                    "active",
                ),
                (
                    "2026-01-05T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    4,
                    5,
                    "active",
                ),
                # Only 2 meetings for [eve, frank] -> below min 3 threshold
                ("2026-01-06T10:00:00.000000Z", ["eve", "frank"], ["bob", "dave"], 5, 0, "active"),
                ("2026-01-07T10:00:00.000000Z", ["eve", "frank"], ["bob", "dave"], 5, 1, "active"),
            ]
        )
        for system in ("trueskill", "elo"):
            with self.subTest(system=system):
                res = build_analytics_from_records(
                    records, records, scope="all", system=system, mode="all"
                )
                duos = res["duos"]
                self.assertEqual(duos["min_matches"], 3)
                self.assertTrue(duos["available"])
                duo_pairs = [tuple(item["players"]) for item in duos["most_played"]]
                self.assertIn(("alice", "carol"), duo_pairs)
                self.assertIn(("bob", "dave"), duo_pairs)
                # [eve, frank] only has 2 matches -> excluded from qualifying duos
                self.assertNotIn(("eve", "frank"), duo_pairs)
                ac = next(
                    item
                    for item in duos["best_synergy"]
                    if tuple(item["players"]) == ("alice", "carol")
                )
                self.assertAlmostEqual(
                    ac["synergy"], round(ac["win_rate"] - ac["avg_expected_win_prob"], 4), places=3
                )

                rivalries = res["rivalries"]
                self.assertEqual(rivalries["min_matches"], 3)
                top_rivalry = rivalries["most_played"][0]
                # alice vs bob met 5 times (2 singles + 3 doubles)
                self.assertEqual({top_rivalry["p1"], top_rivalry["p2"]}, {"alice", "bob"})
                self.assertEqual(top_rivalry["matches"], 5)

        singles_res = build_analytics_from_records(
            records, records, scope="all", system="trueskill", mode="singles"
        )
        self.assertFalse(singles_res["duos"]["available"])
        self.assertEqual(singles_res["duos"]["best_win_rate"], [])

    def test_hall_of_records_thresholds_and_positive_only_awards(self) -> None:
        # 6 matches (5 thrillers) so Clutch Player & Goal Machine meet the min-5 threshold.
        # On match 6 bob upsets heavily favored alice (prob < 40%) -> Giant Killer & Biggest Upset!
        records = _make_history(
            [
                ("2026-01-01T10:00:00.000000Z", ["alice"], ["bob"], 5, 0, "active"),
                ("2026-01-02T10:00:00.000000Z", ["alice"], ["bob"], 5, 4, "active"),
                ("2026-01-03T10:00:00.000000Z", ["alice"], ["bob"], 5, 4, "active"),
                ("2026-01-04T10:00:00.000000Z", ["alice"], ["bob"], 5, 4, "active"),
                ("2026-01-05T10:00:00.000000Z", ["alice"], ["bob"], 5, 4, "active"),
                ("2026-01-06T10:00:00.000000Z", ["alice"], ["bob"], 4, 5, "active"),
            ]
        )
        for system in ("trueskill", "elo"):
            with self.subTest(system=system):
                res = build_analytics_from_records(
                    records, records, scope="all", system=system, mode="all"
                )
                awards = res["hall_of_records"]
                expected_keys = {
                    "longest_win_streak",
                    "biggest_upset",
                    "giant_killer",
                    "biggest_rating_gain",
                    "shutout_king",
                    "clutch_player",
                    "ironman",
                    "goal_machine",
                    "biggest_riser",
                    "peak_rating",
                }
                self.assertEqual(set(awards.keys()), expected_keys)
                self.assertEqual(awards["longest_win_streak"]["player_id"], "alice")
                self.assertEqual(awards["longest_win_streak"]["value"], 5)
                self.assertEqual(awards["shutout_king"]["player_id"], "alice")
                self.assertEqual(awards["shutout_king"]["value"], 1)
                self.assertEqual(awards["clutch_player"]["player_id"], "alice")
                self.assertEqual(awards["clutch_player"]["min_matches"], 5)
                self.assertEqual(awards["goal_machine"]["player_id"], "alice")
                self.assertEqual(awards["goal_machine"]["min_matches"], 5)
                self.assertEqual(awards["ironman"]["value"], 6)
                self.assertIsNotNone(awards["biggest_upset"])
                self.assertEqual(awards["biggest_upset"]["winner_team"], ["Bob"])
                self.assertLess(awards["biggest_upset"]["win_prob"], 0.5)
                self.assertEqual(awards["giant_killer"]["player_id"], "bob")
                self.assertEqual(awards["giant_killer"]["value"], 1)
                self.assertIsNotNone(awards["peak_rating"])
                self.assertIsNotNone(awards["biggest_riser"])
                self.assertIsNotNone(awards["biggest_rating_gain"])
                if system == "elo":
                    self.assertIsInstance(awards["peak_rating"]["value"], int)
                    self.assertIsInstance(awards["biggest_riser"]["value"], int)
                    self.assertIsInstance(awards["biggest_rating_gain"]["value"], int)

        # Sparse dataset (2 matches): rate awards requiring min 5 must return None cleanly.
        sparse = records[:2]
        sparse_res = build_analytics_from_records(
            sparse, sparse, scope="all", system="trueskill", mode="all"
        )
        self.assertIsNone(sparse_res["hall_of_records"]["clutch_player"])
        self.assertIsNone(sparse_res["hall_of_records"]["goal_machine"])

    def test_notable_matches_display_order_tabs_and_hygiene(self) -> None:
        # Internal order: team1=[alice (off), carol (def)], team2=[bob (off), dave (def)].
        # Display order is Defense + Offense: ["Carol", "Alice"] vs ["Dave", "Bob"].
        records = _make_history(
            [
                (
                    "2026-01-01T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    5,
                    0,
                    "active",
                ),
                (
                    "2026-01-02T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    4,
                    5,
                    "active",
                ),
            ]
        )
        res = build_analytics_from_records(
            records, records, scope="all", system="trueskill", mode="all"
        )
        notable = res["notable_matches"]
        self.assertEqual(
            set(notable.keys()), {"latest", "upsets", "swings", "thrillers", "shutouts"}
        )
        self.assertEqual(len(notable["latest"]), 2)
        self.assertEqual(len(notable["shutouts"]), 1)
        self.assertEqual(len(notable["thrillers"]), 1)
        self.assertEqual(len(notable["upsets"]), 1)

        shutout = notable["shutouts"][0]
        self.assertEqual(shutout["team1"], ["Carol", "Alice"])
        self.assertEqual(shutout["team2"], ["Dave", "Bob"])
        for forbidden in ("submitted_by", "idempotency_key", "version", "status", "source"):
            self.assertNotIn(forbidden, shutout)

    def test_public_h2h_opponents_partners_display_order_and_hygiene(self) -> None:
        records = _make_history(
            [
                # Opponents in singles: alice beats bob 5-0
                ("2026-01-01T10:00:00.000000Z", ["alice"], ["bob"], 5, 0, "active"),
                # Voided match between alice and bob -> must be excluded
                ("2026-01-01T12:00:00.000000Z", ["alice"], ["bob"], 0, 5, "voided"),
                # Opponents in doubles: [alice(off), carol(def)] loses 4-5 to [bob(off), dave(def)]
                (
                    "2026-01-02T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    4,
                    5,
                    "active",
                ),
                # Partners in doubles: [alice(off), bob(def)] beats [carol(off), dave(def)] 5-2
                (
                    "2026-01-03T10:00:00.000000Z",
                    ["alice", "bob"],
                    ["carol", "dave"],
                    5,
                    2,
                    "active",
                ),
            ]
        )
        h2h = build_public_h2h_from_records(
            records, records, "alice", "bob", scope="all", system="trueskill", mode="all"
        )
        opp = h2h["as_opponents"]
        self.assertEqual(opp["matches"], 2)
        self.assertEqual(opp["p1_wins"], 1)
        self.assertEqual(opp["p2_wins"], 1)
        self.assertEqual(opp["singles"]["p1_wins"], 1)
        self.assertEqual(opp["doubles"]["p2_wins"], 1)
        self.assertEqual(opp["p1_shutouts"], 1)
        self.assertEqual(opp["thrillers"], 1)
        self.assertEqual(opp["p2_thriller_wins"], 1)
        self.assertEqual(opp["goal_diff"], 4)  # (5-0) + (4-5) = +4
        # Most recent opponent meeting is the doubles match -> Defense + Offense order
        self.assertEqual(opp["recent_meetings"][0]["team1"], ["Carol", "Alice"])
        self.assertEqual(opp["recent_meetings"][0]["team2"], ["Dave", "Bob"])

        partners = h2h["as_partners"]
        self.assertEqual(partners["matches"], 1)
        self.assertEqual(partners["wins"], 1)
        self.assertEqual(partners["goal_diff"], 3)
        # Partner meeting team1=[alice(off), bob(def)] -> Defense + Offense: ["Bob", "Alice"]
        self.assertEqual(partners["recent_meetings"][0]["team"], ["Bob", "Alice"])
        self.assertEqual(partners["recent_meetings"][0]["opponents"], ["Dave", "Carol"])
        for meeting in opp["recent_meetings"] + partners["recent_meetings"]:
            for forbidden in ("submitted_by", "idempotency_key", "version", "status", "source"):
                self.assertNotIn(forbidden, meeting)


class _StubAuthenticator:
    def authenticate(self, _request):
        return None


class PublicStatsHttpAndParityTests(unittest.TestCase):
    def _seed_shelve(self, db_dir: Path) -> ShelveWriteStore:
        store = ShelveWriteStore(db_dir)
        for name in ("alice", "bob", "carol", "dave"):
            store.add_player(name)
        first = store.submit_match(
            ["alice", "carol"],
            ["bob", "dave"],
            5,
            0,
            source="phone",
            actor_subject="user_clerk_secret_123",
            idempotency_key="idem-secret-1",
        )
        store.submit_match(
            ["alice"],
            ["bob"],
            4,
            5,
            source="phone",
            actor_subject="user_clerk_secret_123",
            idempotency_key="idem-secret-2",
        )
        voided = store.submit_match(
            ["alice"],
            ["bob"],
            0,
            5,
            source="phone",
            actor_subject="user_clerk_secret_123",
            idempotency_key="idem-secret-3",
        )
        store.change_match_status(
            voided["match_id"],
            "voided",
            actor_subject="user_clerk_admin_999",
            reason="duplicate entry",
            request_id="req-void-1",
            expected_version=1,
        )
        self.assertTrue(first["ok"])
        return store

    def test_stats_page_and_public_api_work_anonymously_in_all_auth_modes(self) -> None:
        with TemporaryDirectory() as tmp:
            db_dir = Path(tmp)
            self._seed_shelve(db_dir)
            modes = [
                ("legacy", {"read_pin_hash": generate_password_hash("1234")}),
                (
                    "hybrid",
                    {
                        "read_pin_hash": generate_password_hash("1234"),
                        "authenticator": _StubAuthenticator(),
                    },
                ),
                ("clerk", {"authenticator": _StubAuthenticator()}),
            ]
            for auth_mode, kwargs in modes:
                with self.subTest(auth_mode=auth_mode):
                    app = create_app(
                        db_dir=db_dir,
                        operator_token="test-token",
                        auth_mode=auth_mode,
                        **kwargs,
                    )
                    client = app.test_client()

                    # HTML page /stats
                    page_resp = client.get("/stats")
                    self.assertEqual(page_resp.status_code, 200)
                    html = page_resp.get_data(as_text=True)
                    self.assertIn('<meta name="robots" content="noindex, nofollow">', html)
                    self.assertIn("css/stats.css?v=", html)
                    self.assertIn("js/stats.js?v=", html)

                    # Navigation links from / and /phone
                    home_html = client.get("/").get_data(as_text=True)
                    self.assertIn('href="/stats"', home_html)
                    phone_html = client.get("/phone").get_data(as_text=True)
                    self.assertIn("href='/stats'", phone_html)

                    # /api/public/analytics
                    analytics_resp = client.get(
                        "/api/public/analytics?scope=all&system=trueskill&mode=all"
                    )
                    self.assertEqual(analytics_resp.status_code, 200)
                    self.assertEqual(
                        analytics_resp.headers.get("X-Robots-Tag"), "noindex, nofollow"
                    )
                    body_text = analytics_resp.get_data(as_text=True)
                    self.assertNotIn("user_clerk_secret_123", body_text)
                    self.assertNotIn("user_clerk_admin_999", body_text)
                    self.assertNotIn("idem-secret-", body_text)
                    self.assertNotIn("duplicate entry", body_text)
                    self.assertNotIn("submitted_by", body_text)
                    payload = analytics_resp.get_json()
                    # Voided match excluded -> 2 active matches
                    self.assertEqual(payload["overview"]["total_matches"], 2)

                    # /api/public/h2h
                    h2h_resp = client.get(
                        "/api/public/h2h?p1=alice&p2=bob&scope=all&system=elo&mode=all"
                    )
                    self.assertEqual(h2h_resp.status_code, 200)
                    self.assertEqual(h2h_resp.headers.get("X-Robots-Tag"), "noindex, nofollow")
                    h2h_text = h2h_resp.get_data(as_text=True)
                    self.assertNotIn("user_clerk_secret_123", h2h_text)
                    self.assertNotIn("submitted_by", h2h_text)
                    h2h_data = h2h_resp.get_json()
                    self.assertEqual(h2h_data["as_opponents"]["matches"], 2)

                    # Protected /api/h2h must remain protected in clerk and PIN-protected modes
                    self.assertEqual(client.get("/api/h2h?p1=alice&p2=bob").status_code, 401)

    def test_public_analytics_and_h2h_validation_and_503_when_store_unavailable(self) -> None:
        with TemporaryDirectory() as tmp:
            app = create_app(db_dir=Path(tmp), operator_token="test-token")
            client = app.test_client()

            self.assertEqual(client.get("/api/public/analytics?scope=bad").status_code, 400)
            self.assertEqual(client.get("/api/public/analytics?system=bad").status_code, 400)
            self.assertEqual(client.get("/api/public/analytics?mode=bad").status_code, 400)

            self.assertEqual(client.get("/api/public/h2h?p1=alice").status_code, 400)
            self.assertEqual(client.get("/api/public/h2h?p1=alice&p2=alice").status_code, 400)
            self.assertEqual(
                client.get("/api/public/h2h?p1=alice&p2=bob&scope=bad").status_code, 400
            )
            self.assertEqual(
                client.get("/api/public/h2h?p1=alice&p2=bob&system=bad").status_code, 400
            )
            self.assertEqual(
                client.get("/api/public/h2h?p1=alice&p2=bob&mode=bad").status_code, 400
            )

        with patch("phone_api.create_write_store", side_effect=RuntimeError("db down")):
            unavail_client = create_app(operator_token="test-token").test_client()
            self.assertEqual(unavail_client.get("/api/public/analytics").status_code, 503)
            self.assertEqual(unavail_client.get("/api/public/h2h?p1=alice&p2=bob").status_code, 503)

    def test_shelve_and_neon_store_analytics_parity(self) -> None:
        with TemporaryDirectory() as tmp:
            shelve_store = self._seed_shelve(Path(tmp))
            active_records = [
                r
                for r in shelve_store._all_history_records().values()
                if r.get("status", "active") == "active"
            ]
            active_records.sort(key=lambda r: str(r.get("id", "")))

            # Construct a NeonWriteStore stub that supplies the exact same decoded active records.
            neon_stub = object.__new__(NeonWriteStore)
            neon_stub._history_records = lambda: list(active_records)  # type: ignore[method-assign]

            for system in ("trueskill", "elo"):
                for mode in ("all", "singles", "doubles"):
                    with self.subTest(system=system, mode=mode):
                        self.assertEqual(
                            shelve_store.query_analytics(scope="all", system=system, mode=mode),
                            neon_stub.query_analytics(scope="all", system=system, mode=mode),
                        )
                        self.assertEqual(
                            shelve_store.query_public_h2h(
                                "alice", "bob", scope="all", system=system, mode=mode
                            ),
                            neon_stub.query_public_h2h(
                                "alice", "bob", scope="all", system=system, mode=mode
                            ),
                        )


class StatsBrowserRegressionTests(unittest.TestCase):
    @staticmethod
    def _find_browser() -> str | None:
        edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
        if edge.is_file():
            return str(edge)
        return shutil.which("chromium") or shutil.which("google-chrome")

    def test_stats_page_renders_svgs_filters_h2h_and_error_retry_at_mobile_and_desktop(
        self,
    ) -> None:
        browser = self._find_browser()
        if not browser:
            self.skipTest("Chromium or Microsoft Edge is required for browser regression")

        records = _make_history(
            [
                (
                    "2026-01-01T10:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    5,
                    0,
                    "active",
                ),
                (
                    "2026-01-02T14:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    5,
                    4,
                    "active",
                ),
                (
                    "2026-01-03T18:00:00.000000Z",
                    ["alice", "carol"],
                    ["bob", "dave"],
                    4,
                    5,
                    "active",
                ),
                ("2026-01-04T19:00:00.000000Z", ["alice"], ["bob"], 5, 2, "active"),
            ]
        )
        payloads = {
            "doubles_elo": build_analytics_from_records(
                records, records, scope="all", system="elo", mode="doubles"
            ),
            "singles_elo": build_analytics_from_records(
                records, records, scope="all", system="elo", mode="singles"
            ),
            "h2h": build_public_h2h_from_records(
                records, records, "alice", "bob", scope="all", system="elo", mode="doubles"
            ),
        }

        page = (
            create_app(operator_token="test-token")
            .test_client()
            .get("/stats")
            .get_data(as_text=True)
        )
        for asset in ("css/public.css", "css/stats.css", "js/stats.js"):
            page = re.sub(
                rf"/static/{re.escape(asset)}\?v=[^\"']+",
                (ROOT / "app" / "static" / asset).as_uri(),
                page,
            )

        setup = f"""
        <script>
        const PAYLOADS = {json.dumps(payloads)};
        let failNext = false;
        let failNextH2H = false;
        window.fetch = async (url) => {{
          if (String(url).includes('/api/public/h2h')) {{
            if (failNextH2H) {{
              failNextH2H = false;
              return {{ok: false, status: 503, json: async () => ({{error: 'h2h unavailable'}})}};
            }}
            return {{ok: true, json: async () => PAYLOADS.h2h}};
          }}
          if (failNext) {{
            failNext = false;
            return {{ok: false, status: 503, json: async () => ({{error: 'store unavailable'}})}};
          }}
          if (String(url).includes('mode=singles')) {{
            return {{ok: true, json: async () => PAYLOADS.singles_elo}};
          }}
          return {{ok: true, json: async () => PAYLOADS.doubles_elo}};
        }};
        document.addEventListener('DOMContentLoaded', () => setTimeout(async () => {{
          try {{
            const hasSvgs = Boolean(
              document.querySelector('#volumeChart svg') &&
              document.querySelector('#scorelineChart svg') &&
              document.querySelector('#rhythmChart svg') &&
              document.querySelector('#trajectoryChart svg')
            );
            const eloBtn = document.querySelector('[data-system="elo"]');
            const eloActive = eloBtn.getAttribute('aria-pressed') === 'true';
            const modeNoteVisible = !document.getElementById('trajectoryModeNote').hidden;
            const selectedChips = document.querySelectorAll('.player-chip.selected').length;
            const polylines = document.querySelectorAll('#trajectoryChart polyline').length;
            const dedupedPlayers = selectedChips === 2 && polylines === 2;
            const thAriaSort = Boolean(document.querySelector('#breakdownTable th[aria-sort]'));
            const btnSortEl = document.querySelector('#breakdownTable button[aria-sort]');
            const btnAriaSort = Boolean(btnSortEl);
            const h2hText = document.getElementById('h2hResult').textContent;
            const h2hRendered = h2hText.includes('As opponents');
            const noOverflow = document.documentElement.scrollWidth <= window.innerWidth;

            // Switch to shutouts tab
            document.querySelector('[data-notable-tab="shutouts"]').click();
            const notableText = document.getElementById('notableList').textContent;
            const shutoutRendered = notableText.includes('Carol + Alice');

            // Trigger H2H failure -> stale H2H cleared + H2H Retry shown, then Retry recovers
            failNextH2H = true;
            document.getElementById('h2hSwapBtn').click();
            await new Promise(r => setTimeout(r, 80));
            const h2hCleared = document.getElementById('h2hResult').innerHTML === '';
            const h2hErrShown = !document.getElementById('h2hError').hidden;
            const h2hRetryShown = !document.getElementById('h2hRetryBtn').hidden;
            document.getElementById('h2hRetryBtn').click();
            await new Promise(r => setTimeout(r, 80));
            const h2hAfterRetry = document.getElementById('h2hResult').textContent;
            const h2hRecovered = h2hAfterRetry.includes('As opponents');

            // Switch to singles mode -> Duos note must appear
            document.querySelector('[data-mode="singles"]').click();
            await new Promise(r => setTimeout(r, 80));
            const duosText = document.getElementById('duosContainer').textContent;
            const singlesNote = duosText.includes('singles matches only');

            // Trigger analytics error -> Retry button & error banner appear
            failNext = true;
            document.querySelector('[data-mode="doubles"]').click();
            await new Promise(r => setTimeout(r, 80));
            const errHidden = document.getElementById('statsError').hidden;
            const retryHidden = document.getElementById('statsRetryBtn').hidden;
            const errorShown = !errHidden && !retryHidden;

            const ok = hasSvgs && eloActive && modeNoteVisible && dedupedPlayers &&
              thAriaSort && !btnAriaSort && h2hRendered && noOverflow &&
              shutoutRendered && h2hCleared && h2hErrShown && h2hRetryShown &&
              h2hRecovered && singlesNote && errorShown;
            window.parent.postMessage(ok ? 'pass' : JSON.stringify({{
              hasSvgs, eloActive, modeNoteVisible, dedupedPlayers,
              thAriaSort, btnAriaSort, h2hRendered, noOverflow,
              shutoutRendered, h2hCleared, h2hErrShown, h2hRetryShown,
              h2hRecovered, singlesNote, errorShown,
              scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth
            }}), '*');
          }} catch (err) {{
            window.parent.postMessage('err:' + String(err), '*');
          }}
        }}, 180));
        </script>
        """
        page = page.replace("</head>", setup + "</head>")

        with TemporaryDirectory(prefix=".stats-layout-test-", dir=ROOT) as directory:
            html = Path(directory) / "stats.html"
            html.write_text(page, encoding="utf-8")
            env = {**os.environ, "TEMP": directory, "TMP": directory, "TMPDIR": directory}
            query = (
                "?system=elo&scope=all&mode=doubles" "&players=alice,alice,bob&h2h1=alice&h2h2=bob"
            )
            for width in (390, 1280):
                with self.subTest(width=width):
                    wrapper = Path(directory) / f"wrapper-{width}.html"
                    iframe_src = f"{html.as_uri()}{query}"
                    wrapper.write_text(
                        "<!doctype html><body>"
                        "<script>window.addEventListener('message', e => "
                        "{ document.body.dataset.testResult = e.data; });</script>"
                        f'<iframe width="{width}" height="900" src="{iframe_src}"></iframe>'
                        "</body>",
                        encoding="utf-8",
                    )
                    result = subprocess.run(
                        [
                            browser,
                            "--headless",
                            "--disable-gpu",
                            "--no-sandbox",
                            "--disable-extensions",
                            f"--user-data-dir={directory}\\browser-{width}",
                            "--window-size=1400,1000",
                            "--virtual-time-budget=6000",
                            "--dump-dom",
                            wrapper.as_uri(),
                        ],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=60,
                        env=env,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('data-test-result="pass"', result.stdout, result.stdout)

    def test_public_js_profile_deep_links_to_stats(self) -> None:
        js_text = (ROOT / "app" / "static" / "js" / "public.js").read_text(encoding="utf-8")
        self.assertIn("/stats?player=${encodeURIComponent(data.player)}", js_text)


if __name__ == "__main__":
    unittest.main()
