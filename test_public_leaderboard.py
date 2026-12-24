from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import trueskill

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "app"))

from phone_api import create_app  # noqa: E402


class PublicLeaderboardTests(unittest.TestCase):
    def test_public_page_welcomes_visitors_and_links_to_phone(self) -> None:
        client = create_app(operator_token="test-token").test_client()

        page = client.get("/").get_data(as_text=True)

        self.assertIn("Matchday Gazette", page)
        self.assertIn("Hiscores", page)
        self.assertIn('href="/phone"', page)
        self.assertIn("css/public.css?v=", page)
        self.assertIn("Rating system", page)
        self.assertIn('data-system="trueskill"', page)
        self.assertIn('data-system="elo"', page)

    def test_rendered_page_at_phone_and_desktop_widths(self) -> None:
        edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
        browser = shutil.which("chromium") or shutil.which("google-chrome")
        if edge.is_file():
            browser = str(edge)
        if not browser:
            self.skipTest("Chromium or Microsoft Edge is required for the browser regression")

        page = create_app(operator_token="test-token").test_client().get("/").get_data(as_text=True)
        for asset in ("css/public.css", "js/public.js"):
            page = re.sub(
                rf"/static/{re.escape(asset)}\?v=[^\"']+",
                (ROOT / "app" / "static" / asset).as_uri(),
                page,
            )
        setup = """
        <script>
        window.fetch = async () => ({ok: true, json: async () => ({items: [
          {position: 1, name: 'A player', player_id: 'a player', level: 20,
           offense_level: 11, defense_level: 9}
        ]})});
        document.addEventListener('DOMContentLoaded', () => setTimeout(() => {
          const button = document.querySelector('[data-metric="total"]');
          button.focus();
          const outline = getComputedStyle(button).outlineStyle;
          const fail = document.documentElement.scrollWidth > window.innerWidth ||
            button.getBoundingClientRect().height < 44 || outline === 'none' ||
            !document.querySelector('#leaderboardBody').textContent.includes('A player') ||
            button.getAttribute('aria-pressed') !== 'true';
          window.parent.postMessage(fail ? 'fail' : 'pass', '*');
        }, 100));
        </script>
        """
        page = page.replace("</head>", setup + "</head>")
        with TemporaryDirectory(prefix=".public-layout-test-", dir=ROOT) as directory:
            html = Path(directory) / "page.html"
            html.write_text(page, encoding="utf-8")
            env = {**os.environ, "TEMP": directory, "TMP": directory, "TMPDIR": directory}
            for width in (390, 1280):
                with self.subTest(width=width):
                    wrapper = Path(directory) / f"wrapper-{width}.html"
                    wrapper.write_text(
                        "<!doctype html><body>"
                        "<script>window.addEventListener('message', e => "
                        "{ document.body.dataset.testResult = e.data; });</script>"
                        f'<iframe width="{width}" height="850" src="{html.as_uri()}"></iframe>'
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
                            "--virtual-time-budget=5000",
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

    def test_colliding_display_names_keep_separate_identifiers(self) -> None:
        class Store:
            uses_local_lock = False

            def leaderboard_ratings(self, scope: str):
                rating = (trueskill.Rating(), trueskill.Rating())
                return {"john smith": rating, "john  smith": rating}

            def query_player_stats(self, scope: str = "all"):
                return {"john smith": {"streak": 1}, "john  smith": {"streak": 3}}

            def query_player_profile(self, player: str, scope: str = "all", recent_limit: int = 5):
                return {
                    "player": player,
                    "summary": {"streak": self.query_player_stats()[player]["streak"]},
                }

        client = create_app(operator_token="test-token", write_store=Store()).test_client()
        public = client.get("/api/public/leaderboard").get_json()["items"]
        private = client.get("/api/leaderboard").get_json()["items"]
        private_with_ids = client.get("/api/leaderboard?include_player_id=1").get_json()["items"]
        stats = client.get("/api/public/stats").get_json()

        self.assertEqual({row["name"] for row in public}, {"John Smith"})
        self.assertEqual({row["player_id"] for row in public}, {"john smith", "john  smith"})
        self.assertTrue(all("player_id" not in row for row in private))
        self.assertEqual(
            {row["player_id"] for row in private_with_ids}, {"john smith", "john  smith"}
        )
        self.assertEqual(
            [
                {key: value for key, value in row.items() if key != "player_id"}
                for row in private_with_ids
            ],
            private,
        )
        for row in public:
            identifier = row["player_id"]
            profile = client.get(f"/api/public/player/{identifier}/profile").get_json()
            self.assertEqual(profile["player"], identifier)
            self.assertEqual(profile["summary"]["streak"], stats[identifier]["streak"])

    def test_browser_uses_identifiers_for_stats_and_profiles(self) -> None:
        edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
        browser = shutil.which("chromium") or shutil.which("google-chrome")
        if edge.is_file():
            browser = str(edge)
        if not browser:
            self.skipTest("Chromium or Microsoft Edge is required for the browser regression")

        with TemporaryDirectory(prefix=".public-ui-test-", dir=ROOT) as directory:
            env = {**os.environ, "TEMP": directory, "TMP": directory, "TMPDIR": directory}
            result = subprocess.run(
                [
                    browser,
                    "--headless",
                    "--disable-gpu",
                    "--no-sandbox",
                    "--disable-extensions",
                    f"--user-data-dir={directory}",
                    "--virtual-time-budget=5000",
                    "--dump-dom",
                    (ROOT / "tests" / "public_leaderboard.html").as_uri(),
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

    def test_browser_form_sorting_tiebreakers_display_and_legacy_snapshot(self) -> None:
        import json

        edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
        browser = shutil.which("chromium") or shutil.which("google-chrome")
        if edge.is_file():
            browser = str(edge)
        if not browser:
            self.skipTest("Chromium or Microsoft Edge is required for the browser regression")

        ordered_players = [
            "no_stats_pos1",
            "cold",
            "lww_early",
            "wwwll",
            "wlwwl",
            "wwl",
            "wlw",
            "lww_late",
            "single_w",
            "wllww",
            "wwwl",
            "empty_form_pos12",
            "ww",
            "lwww",
            "wwwwl",
            "www",
            "wwww",
            "hot",
            "wwll",
            "wl",
            "lw",
            "llww",
        ]
        items = [
            {
                "position": idx + 1,
                "name": pid,
                "player_id": pid,
                "level": 30 - idx,
                "offense_level": 30 - idx,
                "defense_level": 30 - idx,
            }
            for idx, pid in enumerate(ordered_players)
        ]

        def stat(win_rate: float, streak: int, form_score: float | None, form: str) -> dict:
            return {
                "win_rate": win_rate,
                "streak": streak,
                "improved": 0,
                "form_score": form_score,
                "recent_form_5": form,
            }

        stats = {
            "cold": stat(0.900, 0, 0.0, "LLLLL"),
            "hot": stat(0.500, 5, 1.0, "WWWWW"),
            "wwww": stat(0.500, 4, 0.9, "WWWW"),
            "www": stat(0.500, 3, 0.8, "WWW"),
            "wwwwl": stat(0.950, 0, 0.8, "WWWWL"),
            "lwww": stat(0.750, 3, 0.7, "LWWW"),
            "ww": stat(1.000, 2, 0.7, "WW"),
            "wwwl": stat(0.750, 0, 0.7, "WWWL"),
            "lww_early": stat(0.667, 2, 0.6, "LWW"),
            "lww_late": stat(0.667, 2, 0.6, "LWW"),
            "wllww": stat(0.600, 2, 0.6, "WLLWW"),
            "single_w": stat(1.000, 1, 0.6, "W"),
            "wlw": stat(0.667, 1, 0.6, "WLW"),
            "wwl": stat(0.667, 0, 0.6, "WWL"),
            "wlwwl": stat(0.600, 0, 0.6, "WLWWL"),
            "wwwll": stat(0.600, 0, 0.6, "WWWLL"),
            "llww": stat(0.500, 2, 0.5, "LLWW"),
            "lw": stat(0.500, 1, 0.5, "LW"),
            "wl": stat(0.500, 0, 0.5, "WL"),
            "wwll": stat(0.500, 0, 0.5, "WWLL"),
            "empty_form_pos12": stat(0.0, 0, None, ""),
        }
        legacy_snapshot = {
            "bySystem": {
                "trueskill": {
                    "metric": "form",
                    "scope": "all",
                    "system": "trueskill",
                    "savedAt": "legacy",
                    "items": [
                        {
                            "position": idx + 1,
                            "name": pid,
                            "player_id": pid,
                            "level": 25 - idx,
                            "offense_level": 25 - idx,
                            "defense_level": 25 - idx,
                        }
                        for idx, pid in enumerate(["none", "cold", "wwl", "wlw", "lww", "hot"])
                    ],
                    "stats": {
                        "cold": {
                            "win_rate": 0.95,
                            "streak": 0,
                            "improved": 0,
                            "recent_form_5": "LLLLL",
                        },
                        "wwl": {
                            "win_rate": 0.667,
                            "streak": 0,
                            "improved": 0,
                            "recent_form_5": "WWL",
                        },
                        "wlw": {
                            "win_rate": 0.667,
                            "streak": 1,
                            "improved": 0,
                            "recent_form_5": "WLW",
                        },
                        "lww": {
                            "win_rate": 0.667,
                            "streak": 2,
                            "improved": 0,
                            "recent_form_5": "LWW",
                        },
                        "hot": {
                            "win_rate": 0.50,
                            "streak": 5,
                            "improved": 0,
                            "recent_form_5": "WWWWW",
                        },
                    },
                }
            }
        }
        public_js_uri = (ROOT / "app" / "static" / "js" / "public.js").as_uri()
        harness = f"""<!doctype html>
<html>
<head><meta charset="utf-8"></head>
<body>
  <button data-metric="total"></button><button data-metric="offense"></button>
  <button data-metric="defense"></button><button data-metric="form"></button>
  <button data-metric="streak"></button><button data-metric="improved"></button>
  <button data-scope="all"></button><button data-scope="this_quarter"></button>
  <button data-scope="this_month"></button><button data-scope="this_week"></button>
  <button data-system="trueskill"></button><button data-system="elo"></button>
  <div id="metricHeader"></div><div id="hint"></div><div id="status"></div>
  <table><tbody id="leaderboardBody"></tbody></table>
  <script>
    const items = {json.dumps(items)};
    const stats = {json.dumps(stats)};
    const legacySnapshot = {json.dumps(legacy_snapshot)};
    localStorage.removeItem('fusball_public_leaderboard_snapshot_v2');
    window.fetch = async url => {{
      if (url.startsWith('/api/public/leaderboard')) {{
        return {{ok: true, json: async () => ({{items}})}};
      }}
      if (url.startsWith('/api/public/stats')) return {{ok: true, json: async () => stats}};
      throw new Error('unexpected url: ' + url);
    }};
  </script>
  <script src="{public_js_uri}"></script>
  <script>
    const wait = () => new Promise(resolve => setTimeout(resolve, 50));
    (async () => {{
      try {{
        await wait();
        document.querySelector('[data-metric="form"]').click();
        await wait();
        const rows = [...document.querySelectorAll('#leaderboardBody tr')];
        const actualIds = rows.map(r => r.querySelector('button').dataset.player);
        const expectedIds = [
          'hot', 'wwww', 'www', 'wwwwl', 'lwww', 'ww', 'wwwl',
          'lww_early', 'lww_late', 'wllww', 'single_w', 'wlw', 'wwl',
          'wlwwl', 'wwwll', 'llww', 'lw', 'wl', 'wwll', 'cold',
          'no_stats_pos1', 'empty_form_pos12'
        ];
        if (actualIds.join(',') !== expectedIds.join(',')) {{
          throw new Error('live form order mismatch: ' + actualIds.join(','));
        }}
        const cells = rows.map(r => r.lastElementChild.textContent.trim());
        const expectedCells = [
          'WWWWW', 'WWWW', 'WWW', 'WWWWL', 'LWWW', 'WW', 'WWWL',
          'LWW', 'LWW', 'WLLWW', 'W', 'WLW', 'WWL', 'WLWWL', 'WWWLL',
          'LLWW', 'LW', 'WL', 'WWLL', 'LLLLL', '—', '—'
        ];
        if (cells.join('|') !== expectedCells.join('|')) {{
          throw new Error('form display mismatch: ' + cells.join('|'));
        }}

        // Older cached snapshot without form_score degrades gracefully offline.
        localStorage.setItem(
          'fusball_public_leaderboard_snapshot_v2',
          JSON.stringify(legacySnapshot)
        );
        window.dispatchEvent(new Event('offline'));
        await wait();
        const staleRows = [...document.querySelectorAll('#leaderboardBody tr')];
        const staleIds = staleRows.map(r => r.querySelector('button').dataset.player);
        const staleCells = staleRows.map(r => r.lastElementChild.textContent.trim());
        if (staleIds.join(',') !== 'hot,lww,wlw,wwl,cold,none') {{
          throw new Error('legacy snapshot order mismatch: ' + staleIds.join(','));
        }}
        if (staleCells.join('|') !== 'WWWWW|LWW|WLW|WWL|LLLLL|—') {{
          throw new Error('legacy snapshot cells mismatch: ' + staleCells.join('|'));
        }}
        document.body.dataset.testResult = 'pass';
      }} catch (error) {{
        document.body.dataset.testResult = 'fail: ' + error.message;
      }}
    }})();
  </script>
</body>
</html>
"""
        with TemporaryDirectory(prefix=".public-form-test-", dir=ROOT) as directory:
            html_path = Path(directory) / "form_test.html"
            html_path.write_text(harness, encoding="utf-8")
            env = {**os.environ, "TEMP": directory, "TMP": directory, "TMPDIR": directory}
            result = subprocess.run(
                [
                    browser,
                    "--headless",
                    "--disable-gpu",
                    "--no-sandbox",
                    "--disable-extensions",
                    f"--user-data-dir={directory}",
                    "--virtual-time-budget=5000",
                    "--dump-dom",
                    html_path.as_uri(),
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
