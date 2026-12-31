import shelve
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import trueskill

sys.path.insert(0, str(Path(__file__).parent / "app"))

from phone_api import create_app  # noqa: E402
from services.auth import AuthActor  # noqa: E402
from services.phone_write_store import ShelveWriteStore  # noqa: E402
from services.tournaments import FixtureResult, prepare_draw, project_tournament  # noqa: E402


class TournamentDrawTests(unittest.TestCase):
    def test_balanced_draw_minimizes_field_spread_and_breaks_ties_stably(self):
        means = {
            "a": (14, 5),
            "b": (9, 8),
            "c": (22, 7),
            "d": (5, 6),
            "e": (13, 4),
            "f": (3, 10),
            "g": (10, 4),
            "h": (17, 15),
        }
        ratings = {
            name: (trueskill.Rating(o), trueskill.Rating(d)) for name, (o, d) in means.items()
        }
        setup = {
            "players": list(reversed(means)),
            "pairing": "balanced",
            "placement": "seeded",
            "group_stage": False,
            "knockout_stage": True,
        }
        draw = prepare_draw(ratings, setup)
        strengths = [team["strength"] for team in draw["teams"]]
        self.assertEqual(sorted(strengths), [22, 23, 23, 26])
        self.assertEqual(prepare_draw(ratings, {**setup, "players": list(means)}), draw)

    def test_group_only_three_way_decider_leaves_group_totals_intact(self):
        names = list("abcdef")
        ratings = {name: (trueskill.Rating(), trueskill.Rating()) for name in names}
        draw = prepare_draw(
            ratings,
            {
                "players": names,
                "pairing": "chosen",
                "pairs": [["a", "b"], ["c", "d"], ["e", "f"]],
                "placement": "seeded",
                "group_stage": True,
                "knockout_stage": False,
            },
        )
        fixtures = project_tournament(draw, {}).fixtures
        scores = {
            fixture.id: FixtureResult(
                fixture.team1,
                fixture.team2,
                (1, 5) if fixture.team2 == 3 and fixture.team1 == 1 else (5, 1),
            )
            for fixture in fixtures.values()
        }
        tied = project_tournament(draw, scores)
        self.assertIsNone(tied.champion)
        deciders = [fixture for fixture in tied.fixtures.values() if fixture.stage == "decider"]
        self.assertEqual(len(deciders), 3)
        scores.update(
            {
                fixture.id: FixtureResult(
                    fixture.team1,
                    fixture.team2,
                    (1, 5) if (fixture.team1, fixture.team2) == (1, 3) else (5, 1),
                )
                for fixture in deciders
            }
        )
        repeated = project_tournament(draw, scores)
        self.assertIsNone(repeated.champion)
        self.assertEqual(repeated.groups, tied.groups)
        next_round = [
            f for f in repeated.fixtures.values() if f.stage == "decider" and f.score is None
        ]
        self.assertEqual(len(next_round), 3)
        scores.update(
            {
                fixture.id: FixtureResult(fixture.team1, fixture.team2, (5, 0))
                for fixture in next_round
            }
        )
        resolved = project_tournament(draw, scores)
        self.assertEqual(resolved.champion, 1)
        self.assertEqual(
            [
                (row["wins"], row["goal_difference"], row["goals_for"])
                for row in resolved.groups["A"]
            ],
            [(1, 0, 6)] * 3,
        )

    def test_allowed_formats_and_eight_team_crossovers(self):
        names = [f"player-{i:02}" for i in range(16)]
        ratings = {name: (trueskill.Rating(), trueskill.Rating()) for name in names}
        valid = {
            2: {("knockout", 0)},
            3: {("group", 0), ("both", 2)},
            4: {("group", 0), ("knockout", 0), ("both", 2), ("both", 4)},
            5: {("group", 0), ("both", 2), ("both", 4)},
            6: {("both", 1), ("both", 2)},
            7: {("both", 1), ("both", 2)},
            8: {("knockout", 0), ("both", 1), ("both", 2), ("both", 4)},
        }
        cases = [("none", 0), ("group", 0), ("knockout", 0), *(("both", n) for n in range(5))]
        for size in valid:
            for mode, qualifiers in cases:
                with self.subTest(size=size, mode=mode, qualifiers=qualifiers):
                    setup = {
                        "players": names[: size * 2],
                        "pairing": "balanced",
                        "placement": "seeded",
                        "group_stage": mode in ("group", "both"),
                        "knockout_stage": mode in ("knockout", "both"),
                        "qualifiers": qualifiers,
                    }
                    if (mode, qualifiers) not in valid[size]:
                        with self.assertRaisesRegex(ValueError, "without byes"):
                            prepare_draw(ratings, setup)
                        continue
                    draw = prepare_draw(ratings, setup)
                    initial = project_tournament(draw, {})
                    scores = {
                        f.id: FixtureResult(f.team1, f.team2, (5, 0))
                        for f in initial.fixtures.values()
                        if f.stage == "group"
                    }
                    bracket = project_tournament(draw, scores)
                    if mode == "both":
                        first_round = [
                            f for f in bracket.fixtures.values() if f.stage == "knockout"
                        ][: qualifiers if size >= 6 else qualifiers // 2]
                        self.assertTrue(all(f.team1 and f.team2 for f in first_round))
                        if size == 8 and qualifiers == 4:
                            self.assertEqual(
                                [(f.team1, f.team2) for f in first_round],
                                [(1, 7), (3, 5), (2, 8), (4, 6)],
                            )

    def test_a_tie_below_the_qualifying_ranks_does_not_create_deciders(self):
        names = list("abcdefgh")
        ratings = {name: (trueskill.Rating(), trueskill.Rating()) for name in names}
        draw = prepare_draw(
            ratings,
            {
                "players": names,
                "pairing": "balanced",
                "placement": "seeded",
                "group_stage": True,
                "knockout_stage": False,
            },
        )
        initial = project_tournament(draw, {})
        scores = {
            f.id: FixtureResult(
                f.team1, f.team2, (2, 5) if (f.team1, f.team2) == (2, 4) else (5, 2)
            )
            for f in initial.fixtures.values()
        }
        finished = project_tournament(draw, scores)
        self.assertEqual(finished.champion, 1)
        self.assertEqual([row["rank"] for row in finished.groups["A"]], [1, 2, 2, 2])
        self.assertFalse(any(f.stage == "decider" for f in finished.fixtures.values()))


class TournamentAuth:
    def authenticate(self, request):
        role = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if role in {"reader", "operator", "admin"}:
            return AuthActor(f"test_{role}", role.title(), role)
        return None


class TournamentApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db_dir = Path(directory.name)
        self.headers = {"X-Operator-Token": "local-test"}
        self.client = self.make_client()
        self.names = ["alice", "bob", "chris", "david"]
        for name in self.names:
            response = self.client.post("/api/players", json={"name": name}, headers=self.headers)
            self.assertEqual(response.status_code, 201)

    def make_client(self):
        return create_app(
            db_dir=self.db_dir,
            operator_token="local-test",
            auth_mode="hybrid",
            authenticator=TournamentAuth(),
            write_store=ShelveWriteStore(self.db_dir),
        ).test_client()

    def preview(self, **overrides):
        response = self.client.post(
            "/api/tournaments/preview",
            json={
                "players": self.names,
                "pairing": "chosen",
                "pairs": [self.names[:2], self.names[2:]],
                "group_stage": False,
                "knockout_stage": True,
                **overrides,
            },
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()

    def tournament_with_four_teams(self, **overrides):
        self.names += ["eric", "frank", "george", "henry"]
        for name in self.names[4:]:
            self.assertEqual(
                self.client.post(
                    "/api/players", json={"name": name}, headers=self.headers
                ).status_code,
                201,
            )
        draft = self.preview(
            pairs=[self.names[i : i + 2] for i in range(0, 8, 2)],
            placement="seeded",
            **overrides,
        )
        path = f"/api/tournaments/{draft['id']}"
        self.assertEqual(self.client.post(f"{path}/confirm", headers=self.headers).status_code, 200)
        return draft["id"]

    def view(self, tournament):
        return self.client.get(f"/api/public/tournaments/{tournament}").get_json()

    def score(self, tournament, fixture_id, scores, key):
        view = self.view(tournament)
        teams = {team["id"]: team["players"] for team in view["teams"]}
        fixture = next(f for f in view["fixtures"] if f["id"] == fixture_id)
        return self.client.post(
            f"/api/tournaments/{tournament}/fixtures/{fixture_id}/result",
            json={
                "team1": teams[fixture["team1"]],
                "team2": teams[fixture["team2"]],
                "score1": scores[0],
                "score2": scores[1],
            },
            headers={**self.headers, "Idempotency-Key": key},
        )

    def correction(self, match_id, action, version, key):
        return self.client.post(
            f"/api/admin/matches/{match_id}/{action}",
            json={"reason": "Correct fixture result", "expected_version": version},
            headers={"Authorization": "Bearer admin", "Idempotency-Key": key},
        )

    def test_confirmed_draw_is_public_and_scores_once_through_canonical_history(self):
        draft = self.preview()
        path = f"/api/tournaments/{draft['id']}"
        public = f"/api/public/tournaments/{draft['id']}"
        self.assertEqual(self.client.get(public).status_code, 404)
        client = self.make_client()
        self.assertEqual(client.post(f"{path}/confirm").status_code, 401)
        confirmed = client.post(f"{path}/confirm", headers=self.headers)
        self.assertEqual(confirmed.status_code, 200)
        view = client.get(public).get_json()
        self.assertEqual(draft["teams"], view["teams"])
        self.assertEqual(draft["fixtures"], view["fixtures"])
        fixture = view["fixtures"][0]
        teams = {team["id"]: team["players"] for team in view["teams"]}
        result = {
            "team1": list(reversed(teams[fixture["team1"]])),
            "team2": teams[fixture["team2"]],
            "score1": 5,
            "score2": 1,
        }
        submit_path = f"{path}/fixtures/{fixture['id']}/result"
        headers = {**self.headers, "Idempotency-Key": "result-first-attempt"}
        submission = client.post(submit_path, json=result, headers=headers)
        self.assertEqual(submission.status_code, 201, submission.get_json())
        retry = self.make_client().post(submit_path, json=result, headers=headers)
        self.assertEqual(retry.get_json(), submission.get_json())
        mismatched = client.post(submit_path, json={**result, "score2": 2}, headers=headers)
        self.assertEqual(mismatched.status_code, 400)
        conflict = client.post(
            submit_path, json=result, headers={**headers, "Idempotency-Key": "a-new-result"}
        )
        self.assertEqual(conflict.status_code, 409)
        view = client.get(public).get_json()
        self.assertEqual(view["champion"], fixture["team1"])
        self.assertEqual(view["status"], "completed")
        self.assertEqual(view["fixtures"][0]["score"], [5, 1])
        self.assertNotIn("submitted_by", str(view))
        analytics = client.get("/api/public/analytics").get_json()
        self.assertEqual(analytics["overview"]["total_matches"], 1)

    def test_partial_player_shelf_failure_rolls_back_before_a_fixture_retry(self):
        draft = self.preview()
        tournament = draft["id"]
        path = f"/api/tournaments/{tournament}"
        self.assertEqual(self.client.post(f"{path}/confirm", headers=self.headers).status_code, 200)
        store = ShelveWriteStore(self.db_dir)
        before = store.get_player_ratings(self.names)
        original_set = shelve.Shelf.__setitem__
        writes = 0

        def fail_second_write(shelf, key, value):
            nonlocal writes
            if key in self.names:
                writes += 1
                if writes == 2:
                    raise OSError("test interrupted player shelf write")
            return original_set(shelf, key, value)

        with patch.object(shelve.Shelf, "__setitem__", fail_second_write):
            with self.assertLogs("phone_api", level="ERROR"):
                failed = self.score(tournament, "knockout-1-1", (5, 2), "interrupted")
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(store.get_player_ratings(self.names), before)
        self.assertEqual(self.view(tournament)["status"], "ongoing")
        self.assertEqual(
            self.score(tournament, "knockout-1-1", (5, 2), "interrupted").status_code, 201
        )
        self.assertEqual(self.view(tournament)["status"], "completed")

    def test_semifinal_correction_reseeds_final_without_touching_other_semifinal(self):
        tournament = self.tournament_with_four_teams()
        semifinal = self.score(tournament, "knockout-2-1", (5, 2), "semi-one").get_json()
        self.assertEqual(
            self.score(tournament, "knockout-2-2", (5, 1), "semi-two").status_code, 201
        )
        final = self.score(tournament, "knockout-1-1", (5, 4), "original-final").get_json()
        self.assertEqual(
            self.correction(semifinal["match_id"], "void", 1, "too-soon").status_code, 409
        )
        self.assertEqual(
            self.correction(final["match_id"], "void", 1, "void-final").status_code, 200
        )
        self.assertEqual(
            self.correction(semifinal["match_id"], "void", 1, "void-semi").status_code, 200
        )
        self.assertEqual(
            self.score(tournament, "knockout-2-1", (2, 5), "replacement").status_code, 201
        )
        first, second, final_fixture = self.view(tournament)["fixtures"]
        self.assertEqual(first["score"], [2, 5])
        self.assertEqual(second["score"], [5, 1])
        self.assertEqual([final_fixture["team1"], final_fixture["team2"]], [4, 2])
        self.assertEqual(
            self.correction(final["match_id"], "restore", 2, "wrong-final").status_code, 409
        )

    def test_group_decider_blocks_its_prerequisites_but_not_independent_seeding(self):
        tournament = self.tournament_with_four_teams(group_stage=True, qualifiers=4)
        group_result = None
        for a, b in ((1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)):
            scores = (2, 5) if (a, b) == (2, 4) else (5, 0 if (a, b) == (1, 4) else 2)
            response = self.score(tournament, f"group-A-{a}-{b}", scores, f"group-{a}-{b}")
            self.assertEqual(response.status_code, 201, response.get_json())
            group_result = response.get_json()
        view = self.view(tournament)
        decider = next(f for f in view["fixtures"] if f["stage"] == "decider")
        self.assertEqual([decider["team1"], decider["team2"]], [2, 3])
        decider_result = self.score(tournament, decider["id"], (5, 2), "decider").get_json()
        self.assertEqual(
            self.score(tournament, decider["id"], (5, 2), "decider").get_json(), decider_result
        )
        self.assertEqual(
            self.correction(group_result["match_id"], "void", 1, "blocked-group").status_code, 409
        )
        self.assertEqual(
            self.score(tournament, "knockout-2-1", (5, 0), "independent").status_code, 201
        )
        seeded = self.score(tournament, "knockout-2-2", (5, 0), "dependent").get_json()
        self.assertEqual(
            self.correction(decider_result["match_id"], "void", 1, "blocked-decider").status_code,
            409,
        )
        self.assertEqual(
            self.correction(seeded["match_id"], "void", 1, "void-dependent").status_code, 200
        )
        self.assertEqual(
            self.correction(decider_result["match_id"], "void", 1, "void-decider").status_code, 200
        )
        knockout = [f for f in self.view(tournament)["fixtures"] if f["stage"] == "knockout"]
        self.assertEqual(knockout[0]["score"], [5, 0])
        self.assertIsNone(knockout[1]["team1"])

    def test_cancellation_keeps_results_public_and_allows_only_admin_corrections(self):
        tournament = self.tournament_with_four_teams()
        rated = self.score(tournament, "knockout-2-1", (5, 3), "rated-first").get_json()
        cancel = f"/api/tournaments/{tournament}/cancel"
        self.assertEqual(
            self.client.post(
                cancel, json={"confirm": True}, headers={"Authorization": "Bearer reader"}
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post(cancel, json={}, headers=self.headers).status_code, 400)
        self.assertEqual(
            self.client.post(
                cancel, json={"confirm": True}, headers={"Authorization": "Bearer operator"}
            ).status_code,
            200,
        )
        self.assertEqual(self.view(tournament)["fixtures"][0]["score"], [5, 3])
        self.assertIsNone(self.view(tournament)["champion"])
        self.assertEqual(
            self.score(tournament, "knockout-2-2", (5, 0), "too-late").status_code, 409
        )
        self.assertEqual(
            self.correction(rated["match_id"], "void", 1, "cancelled-void").status_code, 200
        )
        self.assertEqual(
            self.correction(rated["match_id"], "restore", 2, "cancelled-restore").status_code, 200
        )
        self.assertEqual(self.view(tournament)["status"], "cancelled")
        headers = {"Authorization": "Bearer admin"}
        deletion = self.client.get("/api/admin/players/alice/deletion-preview", headers=headers)
        self.assertEqual(deletion.status_code, 409)
        self.assertIn("confirmed tournament", deletion.get_json()["error"])
        self.client.post("/api/players", json={"name": "other"}, headers=self.headers)
        self.assertEqual(
            self.client.get(
                "/api/admin/players/other/deletion-preview", headers=headers
            ).status_code,
            200,
        )

    def test_invalid_rosters_and_incomplete_pairs_do_not_create_a_preview(self):
        for overrides in (
            {"players": self.names[:3]},
            {"players": [*self.names[:3], self.names[0]]},
            {"players": [*self.names[:3], "not registered"]},
            {"players": [str(i) for i in range(18)]},
            {"pairs": [self.names[:2]]},
        ):
            with self.subTest(overrides=overrides):
                response = self.client.post(
                    "/api/tournaments/preview",
                    json={
                        "players": self.names,
                        "pairing": "chosen",
                        "pairs": [self.names[:2], self.names[2:]],
                        "group_stage": False,
                        "knockout_stage": True,
                        **overrides,
                    },
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.preview()["status"], "draft")

    def test_discarded_preview_cannot_be_confirmed_and_confirmed_event_cannot_be_discarded(self):
        draft = self.preview()
        path = f"/api/tournaments/{draft['id']}"
        self.assertEqual(
            self.client.delete(f"{path}/preview", headers=self.headers).status_code, 204
        )
        self.assertEqual(self.client.post(f"{path}/confirm", headers=self.headers).status_code, 404)
        chosen = self.preview(placement="seeded")
        path = f"/api/tournaments/{chosen['id']}"
        self.assertEqual(self.client.post(f"{path}/confirm", headers=self.headers).status_code, 200)
        self.assertEqual(
            self.client.delete(f"{path}/preview", headers=self.headers).status_code, 409
        )

    def test_view_payload_includes_exposed_levels_spread_summary_and_fixture_metadata(self):
        from odds import playerLevel

        tournament = self.tournament_with_four_teams(group_stage=True, qualifiers=4)
        store = ShelveWriteStore(self.db_dir)
        ratings = store.get_player_ratings(self.names)

        # Verify summary list payload includes fields needed for operator summary cards
        summaries = self.client.get("/api/tournaments", headers=self.headers).get_json()["items"]
        self.assertEqual(len(summaries), 1)
        summary = summaries[0]
        self.assertEqual(summary["status"], "ongoing")
        self.assertIsNone(summary["champion"])
        self.assertTrue(summary["group_stage"])
        self.assertTrue(summary["knockout_stage"])
        self.assertEqual(summary["qualifiers"], 4)

        # Verify full view payload includes team average exposed level matching playerLevel
        view = self.view(tournament)
        expected_levels = []
        for team in view["teams"]:
            p1, p2 = team["players"]
            expected = round((playerLevel(ratings[p1]) + playerLevel(ratings[p2])) / 2, 2)
            self.assertEqual(team["average_level"], expected)
            expected_levels.append(expected)
        self.assertEqual(
            view["balance_spread"], round(max(expected_levels) - min(expected_levels), 2)
        )

        # Verify no raw rating internals leak on public route
        serialized = str(view).lower()
        for forbidden in ("_mu", "_sigma", "'strength'", "'mu'", "'sigma'"):
            self.assertNotIn(forbidden, serialized)

        # Verify additive fixture metadata avoids fragile ID-string parsing
        group_fixture = next(f for f in view["fixtures"] if f["stage"] == "group")
        self.assertEqual(group_fixture["state"], "ready")
        self.assertIsNone(group_fixture["winner"])
        self.assertEqual(group_fixture["group"], "A")
        self.assertIsNone(group_fixture["round"])
        self.assertIsNone(group_fixture["slot"])

        semi_1 = next(f for f in view["fixtures"] if f["id"] == "knockout-2-1")
        self.assertEqual(semi_1["state"], "waiting")
        self.assertIsNone(semi_1["group"])
        self.assertEqual(semi_1["round"], 2)
        self.assertEqual(semi_1["slot"], 1)

        final = next(f for f in view["fixtures"] if f["id"] == "knockout-1-1")
        self.assertEqual(final["round"], 1)
        self.assertEqual(final["slot"], 1)

        # Score one group match and verify completed state & winner
        scored = self.score(tournament, group_fixture["id"], (5, 2), "meta-score")
        self.assertEqual(scored.status_code, 201)
        after = self.view(tournament)
        after_fixture = next(f for f in after["fixtures"] if f["id"] == group_fixture["id"])
        self.assertEqual(after_fixture["state"], "completed")
        self.assertEqual(after_fixture["winner"], group_fixture["team1"])

    def test_view_group_rows_flag_pending_decider_ties_and_advancement(self):
        tournament = self.tournament_with_four_teams(group_stage=True, qualifiers=4)
        for a, b in ((1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)):
            scores = (2, 5) if (a, b) == (2, 4) else (5, 0 if (a, b) == (1, 4) else 2)
            self.assertEqual(
                self.score(tournament, f"group-A-{a}-{b}", scores, f"d-{a}-{b}").status_code, 201
            )
        tied = self.view(tournament)
        rows = {row["team"]: row for row in tied["groups"]["A"]}
        self.assertTrue(rows[1]["advances"])
        self.assertFalse(rows[1]["needs_decider"])
        self.assertTrue(rows[2]["needs_decider"])
        self.assertTrue(rows[2]["tied"])
        self.assertTrue(rows[3]["needs_decider"])
        self.assertTrue(rows[3]["tied"])
        self.assertFalse(rows[2]["advances"])
        self.assertFalse(rows[3]["advances"])

        decider = next(f for f in tied["fixtures"] if f["stage"] == "decider")
        self.assertEqual(decider["group"], "A")
        self.assertEqual(decider["state"], "ready")
        self.assertEqual(decider["round"], 1)
        self.assertEqual(
            self.score(tournament, decider["id"], (5, 2), "d-resolve").status_code, 201
        )
        resolved = {row["team"]: row for row in self.view(tournament)["groups"]["A"]}
        self.assertFalse(resolved[2]["needs_decider"])
        self.assertFalse(resolved[3]["needs_decider"])
        self.assertTrue(resolved[2]["advances"])
        self.assertTrue(resolved[3]["advances"])

    def test_spectator_page_renders_hierarchy_status_bracket_deciders_and_levels(self):
        # Set up an 8-player (4-team) group + knockout tournament with a pending decider
        tournament = self.tournament_with_four_teams(group_stage=True, qualifiers=4)
        for a, b in ((1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (3, 4)):
            scores = (2, 5) if (a, b) == (2, 4) else (5, 0 if (a, b) == (1, 4) else 2)
            self.assertEqual(
                self.score(tournament, f"group-A-{a}-{b}", scores, f"sp-{a}-{b}").status_code, 201
            )
        html = self.client.get(f"/tournaments/{tournament}").get_data(as_text=True)
        self.assertIn("tournament.css", html)
        self.assertIn("tg-hero--ongoing", html)
        self.assertIn("Refresh results", html)
        self.assertIn("Last updated", html)
        self.assertIn("Field balance", html)
        self.assertNotIn("fair", html.lower())
        # Compact standings headers + Decider indicator + cutoff note
        self.assertIn("title='Played'", html)
        self.assertIn("title='Wins'", html)
        self.assertIn("title='Goal difference'", html)
        self.assertIn("title='Goals for'", html)
        self.assertIn("Decider", html)
        self.assertIn("without changing original group totals", html)
        # Knockout bracket round grouping & Draw order positioned after competition sections
        self.assertIn("Semifinals", html)
        self.assertIn("Final", html)
        self.assertIn("Draw order", html)
        self.assertLess(html.index("Group A standings"), html.index("Draw order"))
        self.assertLess(html.index("Knockout stage"), html.index("Draw order"))
        # Average exposed level shown without leaking raw internals
        self.assertIn("Lvl ", html)
        for forbidden in ("_mu", "_sigma", "strength"):
            self.assertNotIn(forbidden, html.lower())
        # Team names displayed consistently as Player A + Player B
        self.assertIn("alice + bob", html)
        # Unscored TBD slots must never be highlighted as winners
        self.assertNotRegex(html, r"tg-team--winner'[^>]*>\s*<span[^>]*>To be decided</span>")

        # Complete decider + knockout -> Completed hero with Champion banner
        decider = next(f for f in self.view(tournament)["fixtures"] if f["stage"] == "decider")
        self.assertEqual(self.score(tournament, decider["id"], (5, 2), "sp-dec").status_code, 201)
        self.assertEqual(self.score(tournament, "knockout-2-1", (5, 1), "sp-s1").status_code, 201)
        self.assertEqual(self.score(tournament, "knockout-2-2", (5, 3), "sp-s2").status_code, 201)
        self.assertEqual(self.score(tournament, "knockout-1-1", (5, 4), "sp-fin").status_code, 201)
        done_html = self.client.get(f"/tournaments/{tournament}").get_data(as_text=True)
        self.assertIn("tg-hero--completed", done_html)
        self.assertIn("Champion:", done_html)
        self.assertIn("tg-team--winner", done_html)

        # Separate cancelled tournament renders muted banner with no champion
        cancelled = self.preview(
            pairs=[self.names[i : i + 2] for i in range(0, 8, 2)], placement="seeded"
        )
        cid = cancelled["id"]
        self.client.post(f"/api/tournaments/{cid}/confirm", headers=self.headers)
        self.client.post(
            f"/api/tournaments/{cid}/cancel", json={"confirm": True}, headers=self.headers
        )
        cancel_html = self.client.get(f"/tournaments/{cid}").get_data(as_text=True)
        self.assertIn("tg-hero--cancelled", cancel_html)
        self.assertIn("No champion was declared", cancel_html)
        self.assertNotIn("Champion:", cancel_html)
        self.assertNotRegex(
            cancel_html, r"tg-team--winner'[^>]*>\s*<span[^>]*>To be decided</span>"
        )
