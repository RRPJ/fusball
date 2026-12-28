from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.browser_helper import (
    BrowserConfigurationError,
    BrowserDumpResult,
    BrowserExecutionError,
    BrowserTimeoutError,
    assert_browser_test_passed,
    find_browser,
    is_browser_required,
    require_browser,
    run_headless_dom_dump,
)


class BrowserRequirementPolicyTests(unittest.TestCase):
    def test_skips_locally_when_no_browser_is_available(self) -> None:
        with self.assertRaises(unittest.SkipTest) as ctx:
            require_browser(
                self,
                env={},
                which=lambda _name: None,
                is_executable=lambda _path: False,
                platform="linux",
            )

        message = str(ctx.exception)
        self.assertIn("FUSBALL_BROWSER_BIN", message)
        self.assertIn("Chrome", message)
        self.assertIn("Edge", message)

    def test_fails_explicitly_when_ci_or_require_browser_is_truthy(self) -> None:
        for env in (
            {"CI": "true"},
            {"CI": "TRUE"},
            {"CI": "1"},
            {"CI": "yes"},
            {"FUSBALL_REQUIRE_BROWSER": "1"},
            {"FUSBALL_REQUIRE_BROWSER": "true"},
        ):
            with self.subTest(env=env):
                self.assertTrue(is_browser_required(env))
                with self.assertRaises(AssertionError) as ctx:
                    require_browser(
                        self,
                        env=env,
                        which=lambda _name: None,
                        is_executable=lambda _path: False,
                        platform="linux",
                    )
                self.assertNotIsInstance(ctx.exception, unittest.SkipTest)
                self.assertIn("FUSBALL_BROWSER_BIN", str(ctx.exception))

    def test_treats_falsy_ci_and_require_browser_values_as_optional(self) -> None:
        for env in (
            {"CI": "false"},
            {"CI": "0"},
            {"CI": ""},
            {"FUSBALL_REQUIRE_BROWSER": "0"},
            {"FUSBALL_REQUIRE_BROWSER": "false"},
        ):
            with self.subTest(env=env):
                self.assertFalse(is_browser_required(env))
                with self.assertRaises(unittest.SkipTest):
                    require_browser(
                        self,
                        env=env,
                        which=lambda _name: None,
                        is_executable=lambda _path: False,
                        platform="linux",
                    )


def _dump(stdout: str) -> BrowserDumpResult:
    return BrowserDumpResult(
        browser="/usr/bin/chromium",
        url="http://127.0.0.1:8123/phone",
        returncode=0,
        stdout=stdout,
        stderr="",
    )


class BrowserAssertionReportingTests(unittest.TestCase):
    def test_failing_marker_is_reported_without_the_dom(self) -> None:
        dom = (
            '<body data-test-result="fail: missing &quot;#score&quot;">'
            "<main>UNIQUE_DOM_CONTENT</main></body>"
        )

        with self.assertRaises(AssertionError) as ctx:
            assert_browser_test_passed(self, _dump(dom))

        message = str(ctx.exception)
        self.assertIn('fail: missing "#score"', message)
        self.assertNotIn("UNIQUE_DOM_CONTENT", message)

    def test_missing_marker_is_reported_with_a_bounded_snippet(self) -> None:
        dom = "<body><main>DOM_START" + "x" * 25_000 + "DOM_END</main></body>"

        with self.assertRaises(AssertionError) as ctx:
            assert_browser_test_passed(self, _dump(dom))

        message = str(ctx.exception)
        self.assertIn("data-test-result", message)
        self.assertIn("DOM_START", message)
        self.assertIn("truncated", message)
        self.assertNotIn("DOM_END", message)
        self.assertLess(len(message), 1000)


class BrowserDiscoveryTests(unittest.TestCase):
    def test_fusball_browser_bin_overrides_auto_discovery_when_valid(self) -> None:
        with TemporaryDirectory() as tmpdir:
            custom_name = "custom-chrome.exe" if os.name == "nt" else "custom-chrome"
            custom = Path(tmpdir) / custom_name
            custom.write_text("", encoding="utf-8")
            custom.chmod(0o755)

            resolved = require_browser(
                self,
                env={"FUSBALL_BROWSER_BIN": str(custom)},
                which=lambda _name: "/usr/bin/google-chrome",
                platform="linux",
            )

        self.assertEqual(resolved, str(custom))

    def test_invalid_fusball_browser_bin_fails_explicitly_even_outside_ci(self) -> None:
        with TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "does-not-exist.exe"
            subdir = Path(tmpdir) / "a-directory"
            subdir.mkdir()
            non_exec = Path(tmpdir) / "notes.txt"
            non_exec.write_text("not a binary", encoding="utf-8")
            non_exec.chmod(0o644)

            for invalid in (str(missing), str(subdir), str(non_exec), "   "):
                with self.subTest(invalid=invalid):
                    with self.assertRaises(BrowserConfigurationError):
                        find_browser(
                            env={"FUSBALL_BROWSER_BIN": invalid},
                            which=lambda name: (
                                "/usr/bin/google-chrome" if name == "google-chrome" else None
                            ),
                            platform="linux",
                        )
                    with self.assertRaises(AssertionError) as ctx:
                        require_browser(
                            self,
                            env={"FUSBALL_BROWSER_BIN": invalid},
                            which=lambda name: (
                                "/usr/bin/google-chrome" if name == "google-chrome" else None
                            ),
                            platform="linux",
                        )
                    self.assertNotIsInstance(ctx.exception, unittest.SkipTest)
                    self.assertIn("FUSBALL_BROWSER_BIN", str(ctx.exception))

    def test_auto_discovery_prefers_chrome_or_chromium_over_edge_on_path(self) -> None:
        available = {
            "msedge": "/usr/bin/msedge",
            "chromium": "/usr/bin/chromium",
        }
        available_paths = {Path(path) for path in available.values()}
        resolved = find_browser(
            env={},
            which=available.get,
            is_executable=lambda p: p in available_paths,
            platform="linux",
        )
        self.assertEqual(resolved, "/usr/bin/chromium")

    def test_auto_discovery_prefers_windows_chrome_install_over_edge_on_path_or_disk(self) -> None:
        chrome_path = Path(r"C:\Program Files") / "Google" / "Chrome" / "Application" / "chrome.exe"
        edge_path = (
            Path(r"C:\Program Files (x86)") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        )

        resolved = find_browser(
            env={
                "PROGRAMFILES": r"C:\Program Files",
                "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
            },
            which=lambda name: str(edge_path) if name == "msedge" else None,
            is_executable=lambda p: p in {chrome_path, edge_path},
            platform="win32",
        )
        self.assertEqual(resolved, str(chrome_path))

    def test_auto_discovery_falls_back_to_edge_when_chrome_unavailable(self) -> None:
        edge_path = (
            Path(r"C:\Program Files (x86)") / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        )

        resolved = find_browser(
            env={"PROGRAMFILES(X86)": r"C:\Program Files (x86)"},
            which=lambda _name: None,
            is_executable=lambda p: p == edge_path,
            platform="win32",
        )
        self.assertEqual(resolved, str(edge_path))


class _FakeProcess:
    def __init__(
        self,
        *,
        returncode: int = 0,
        stdout: str = "",
        stderr: str = "",
        timeout_exc: subprocess.TimeoutExpired | None = None,
        post_kill_stdout: str = "",
        post_kill_stderr: str = "",
        pid: int = 4242,
    ) -> None:
        self.pid = pid
        self.returncode: int | None = None if timeout_exc is not None else returncode
        self._stdout = stdout
        self._stderr = stderr
        self._timeout_exc = timeout_exc
        self._post_kill_stdout = post_kill_stdout
        self._post_kill_stderr = post_kill_stderr
        self.communicate_calls = 0
        self.killed = False

    def poll(self) -> int | None:
        return self.returncode

    def communicate(self, timeout: float | None = None) -> tuple[str, str]:
        self.communicate_calls += 1
        if self.communicate_calls == 1 and self._timeout_exc is not None:
            raise self._timeout_exc
        if self._timeout_exc is not None:
            self.returncode = 1
            return self._post_kill_stdout, self._post_kill_stderr
        return self._stdout, self._stderr

    def kill(self) -> None:
        self.killed = True
        self.returncode = 1


class HeadlessDomDumpTests(unittest.TestCase):
    def test_passes_isolation_flags_and_per_run_profile_dir_and_returns_dom(self) -> None:
        captured: dict[str, object] = {}

        def fake_popen(cmd: list[str], **kwargs: object) -> _FakeProcess:
            captured["cmd"] = cmd
            captured["kwargs"] = kwargs
            return _FakeProcess(returncode=0, stdout='<body data-test-result="pass"></body>')

        result = run_headless_dom_dump(
            "http://127.0.0.1:9999/phone",
            browser="/usr/bin/chromium",
            virtual_time_budget_ms=12000,
            window_size="390,844",
            timeout=45,
            popen_factory=fake_popen,
        )

        self.assertEqual(result.returncode, 0)
        self.assertIn('data-test-result="pass"', result.stdout)
        cmd = captured["cmd"]
        assert isinstance(cmd, list)
        self.assertEqual(cmd[0], "/usr/bin/chromium")
        for flag in (
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-crash-reporter",
            "--window-size=390,844",
            "--virtual-time-budget=12000",
            "--dump-dom",
        ):
            self.assertIn(flag, cmd)
        features_arg = next(arg for arg in cmd if arg.startswith("--disable-features="))
        for feature in ("msEdgeCollections", "OptimizationHints", "MediaRouter"):
            self.assertIn(feature, features_arg)
        user_data_arg = next(arg for arg in cmd if arg.startswith("--user-data-dir="))
        profile_path = Path(user_data_arg.removeprefix("--user-data-dir="))
        self.assertEqual(profile_path.name, "profile")
        self.assertEqual(cmd[-1], "http://127.0.0.1:9999/phone")

    def test_nonzero_exit_fails_strictly_without_retrying_even_when_dom_passed(self) -> None:
        launch_count = 0

        def fake_popen(cmd: list[str], **kwargs: object) -> _FakeProcess:
            nonlocal launch_count
            launch_count += 1
            return _FakeProcess(
                returncode=1,
                stdout='<body data-test-result="pass"></body>',
                stderr="browser crashed on exit",
            )

        with self.assertRaises(BrowserExecutionError) as ctx:
            run_headless_dom_dump(
                "http://127.0.0.1:9999/phone",
                browser="/usr/bin/msedge",
                popen_factory=fake_popen,
            )

        self.assertEqual(launch_count, 1)
        message = str(ctx.exception)
        self.assertIn("/usr/bin/msedge", message)
        self.assertIn("http://127.0.0.1:9999/phone", message)
        self.assertIn("browser crashed on exit", message)

    def test_timeout_kills_process_tree_before_cleanup_with_structured_diagnostics_and_no_retry(
        self,
    ) -> None:
        launch_count = 0
        kill_events: list[tuple[int, bool]] = []
        observed_profile_dir: list[Path] = []
        noisy_stderr = "E" * 2000

        def fake_popen(cmd: list[str], **kwargs: object) -> _FakeProcess:
            nonlocal launch_count
            launch_count += 1
            user_data_arg = next(arg for arg in cmd if arg.startswith("--user-data-dir="))
            observed_profile_dir.append(Path(user_data_arg.removeprefix("--user-data-dir=")))
            return _FakeProcess(
                timeout_exc=subprocess.TimeoutExpired(
                    cmd=cmd,
                    timeout=30,
                    output='<body data-test-result="pass">done</body>',
                    stderr=noisy_stderr,
                ),
            )

        def fake_killer(proc: _FakeProcess) -> None:
            kill_events.append((proc.pid, observed_profile_dir[-1].parent.exists()))
            proc.kill()

        with self.assertRaises(BrowserTimeoutError) as ctx:
            run_headless_dom_dump(
                "http://127.0.0.1:8123/stats",
                browser="C:\\Edge\\msedge.exe",
                timeout=30,
                popen_factory=fake_popen,
                process_tree_killer=fake_killer,
            )

        self.assertEqual(launch_count, 1)
        self.assertEqual(kill_events, [(4242, True)])
        self.assertFalse(observed_profile_dir[0].parent.exists())

        message = str(ctx.exception)
        self.assertIn("C:\\Edge\\msedge.exe", message)
        self.assertIn("http://127.0.0.1:8123/stats", message)
        self.assertIn("30", message)
        self.assertIn("data-test-result", message)
        self.assertIn("pass", message)
        self.assertIn("truncated", message.lower())
        self.assertLess(len(message), 1800)

    def test_timeout_diagnostics_report_missing_stdout_and_missing_marker(self) -> None:
        def fake_popen(cmd: list[str], **kwargs: object) -> _FakeProcess:
            return _FakeProcess(
                timeout_exc=subprocess.TimeoutExpired(cmd=cmd, timeout=12, output=None, stderr=None)
            )

        with self.assertRaises(BrowserTimeoutError) as ctx:
            run_headless_dom_dump(
                "http://127.0.0.1:8123/phone",
                browser="/usr/bin/chromium",
                timeout=12,
                popen_factory=fake_popen,
                process_tree_killer=lambda proc: proc.kill(),
            )

        message = str(ctx.exception)
        self.assertIn("empty", message.lower())
        self.assertIn("not found", message.lower())

    def test_timeout_diagnostics_do_not_duplicate_posix_retained_buffer_output(self) -> None:
        pre_stdout = '<body data-test-result="pass">done</body>'
        pre_stderr = "UNIQUE_STDERR_LINE"

        def fake_popen(cmd: list[str], **kwargs: object) -> _FakeProcess:
            return _FakeProcess(
                timeout_exc=subprocess.TimeoutExpired(
                    cmd=cmd,
                    timeout=15,
                    output=pre_stdout,
                    stderr=pre_stderr,
                ),
                post_kill_stdout=pre_stdout + "\n",
                post_kill_stderr=pre_stderr + "\npost-kill",
            )

        with self.assertRaises(BrowserTimeoutError) as ctx:
            run_headless_dom_dump(
                "http://127.0.0.1:8123/posix-check",
                browser="/usr/bin/google-chrome",
                timeout=15,
                popen_factory=fake_popen,
                process_tree_killer=lambda proc: proc.kill(),
            )

        message = str(ctx.exception)
        self.assertIn(f"received ({len(pre_stdout) + 1} chars)", message)
        self.assertEqual(message.count("UNIQUE_STDERR_LINE"), 1)
        self.assertIn("post-kill", message)

    def test_real_subprocess_timeout_terminates_parent_and_child_and_captures_partial_output(
        self,
    ) -> None:
        with TemporaryDirectory(prefix="fusball-timeout-test-") as tmpdir:
            child_pid_file = Path(tmpdir) / "child.pid"
            hang_script = (
                "import pathlib, subprocess, sys, time; "
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
                f"pathlib.Path({str(child_pid_file)!r}).write_text("
                "str(child.pid), encoding='utf-8'); "
                "sys.stdout.write('<body data-test-result=\"pass\">partial</body>\\n'); "
                "sys.stdout.flush(); "
                "sys.stderr.write('hanging after dump\\n'); "
                "sys.stderr.flush(); "
                "time.sleep(30)"
            )

            def spawn_hanging_python(_cmd: list[str], **kwargs: object) -> subprocess.Popen[str]:
                return subprocess.Popen([sys.executable, "-c", hang_script], **kwargs)

            with self.assertRaises(BrowserTimeoutError) as ctx:
                run_headless_dom_dump(
                    "http://127.0.0.1:8123/hang-check",
                    browser="fake-browser",
                    timeout=1.0,
                    popen_factory=spawn_hanging_python,
                )

            message = str(ctx.exception)
            self.assertIn("fake-browser", message)
            self.assertIn("http://127.0.0.1:8123/hang-check", message)
            self.assertIn("data-test-result", message)
            self.assertIn("pass", message)
            self.assertIn("hanging after dump", message)

            self.assertTrue(child_pid_file.exists())
            child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
            if os.name == "nt":
                probe = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {child_pid}", "/NH"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotIn(str(child_pid), probe.stdout)
            else:
                with self.assertRaises(ProcessLookupError):
                    os.kill(child_pid, 0)


if __name__ == "__main__":
    unittest.main()
