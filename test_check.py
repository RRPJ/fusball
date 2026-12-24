from __future__ import annotations

import io
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

REPO_ROOT = Path(__file__).resolve().parent


def _make_fake_repo(root: Path, test_files: list[str]) -> Path:
    for dirname in ("app", "api", "scripts"):
        (root / dirname).mkdir(parents=True, exist_ok=True)
    (root / "scripts" / "smoke_check.py").write_text("print('ok')\n", encoding="utf-8")
    for filename in test_files:
        (root / filename).write_text("", encoding="utf-8")
    return root


class CheckRunnerTests(unittest.TestCase):
    def test_default_mode_runs_all_checks_in_order_and_prints_summary(self) -> None:
        from scripts import check

        with TemporaryDirectory() as tmpdir:
            repo_root = _make_fake_repo(Path(tmpdir), ["test_beta.py", "test_alpha.py"])
            calls: list[tuple[list[str], Path]] = []

            def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append((cmd, cwd))
                return subprocess.CompletedProcess(cmd, 0)

            output = io.StringIO()
            exit_code = check.main(
                [],
                repo_root=repo_root,
                python_executable="/fake/venv/python",
                command_runner=fake_runner,
                tool_checker=lambda name: True,
                stream=output,
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(cwd == repo_root for _, cwd in calls))

        smoke_cmd, unittest_cmd, ruff_cmd, black_cmd = [cmd for cmd, _ in calls]
        self.assertEqual(
            smoke_cmd,
            ["/fake/venv/python", str(repo_root / "scripts" / "smoke_check.py")],
        )
        self.assertEqual(unittest_cmd[0], "/fake/venv/python")
        self.assertEqual(unittest_cmd[-2:], ["test_alpha", "test_beta"])
        self.assertEqual(
            ruff_cmd,
            [
                "/fake/venv/python",
                "-m",
                "ruff",
                "check",
                "app",
                "api",
                "test_alpha.py",
                "test_beta.py",
                "scripts",
            ],
        )
        self.assertEqual(
            black_cmd,
            [
                "/fake/venv/python",
                "-m",
                "black",
                "--check",
                "app",
                "api",
                "test_alpha.py",
                "test_beta.py",
                "scripts",
            ],
        )

        summary = output.getvalue()
        self.assertIn("PASS", summary)
        self.assertIn("smoke", summary)
        self.assertIn("unittest", summary)
        self.assertIn("ruff", summary)
        self.assertIn("black", summary)

    def test_regression_mode_runs_only_smoke_and_unittest_without_dev_tools(self) -> None:
        from scripts import check

        with TemporaryDirectory() as tmpdir:
            repo_root = _make_fake_repo(Path(tmpdir), ["test_alpha.py"])
            calls: list[list[str]] = []
            checked_tools: list[str] = []

            def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0)

            def fake_tool_checker(name: str) -> bool:
                checked_tools.append(name)
                return False

            output = io.StringIO()
            exit_code = check.main(
                ["regression"],
                repo_root=repo_root,
                python_executable="/fake/venv/python",
                command_runner=fake_runner,
                tool_checker=fake_tool_checker,
                stream=output,
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(checked_tools, [])
        summary = output.getvalue()
        self.assertIn("smoke", summary)
        self.assertIn("unittest", summary)
        self.assertNotIn("ruff", summary)
        self.assertNotIn("black", summary)

    def test_lint_mode_runs_only_ruff_and_black_over_repo_targets(self) -> None:
        from scripts import check

        with TemporaryDirectory() as tmpdir:
            repo_root = _make_fake_repo(Path(tmpdir), ["test_alpha.py"])
            calls: list[list[str]] = []

            def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0)

            output = io.StringIO()
            exit_code = check.main(
                ["lint"],
                repo_root=repo_root,
                python_executable="/fake/venv/python",
                command_runner=fake_runner,
                tool_checker=lambda name: True,
                stream=output,
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            calls,
            [
                [
                    "/fake/venv/python",
                    "-m",
                    "ruff",
                    "check",
                    "app",
                    "api",
                    "test_alpha.py",
                    "scripts",
                ],
                [
                    "/fake/venv/python",
                    "-m",
                    "black",
                    "--check",
                    "app",
                    "api",
                    "test_alpha.py",
                    "scripts",
                ],
            ],
        )
        summary = output.getvalue()
        self.assertNotIn("smoke", summary)
        self.assertNotIn("unittest", summary)
        self.assertIn("ruff", summary)
        self.assertIn("black", summary)

    def test_discovers_newly_added_top_level_tests_and_ignores_nested_directories(self) -> None:
        from scripts import check

        with TemporaryDirectory() as tmpdir:
            repo_root = _make_fake_repo(Path(tmpdir), ["test_alpha.py"])
            (repo_root / ".venv").mkdir()
            (repo_root / ".venv" / "test_ignored.py").write_text("", encoding="utf-8")
            (repo_root / "sandbox").mkdir()
            (repo_root / "sandbox" / "test_sandbox.py").write_text("", encoding="utf-8")
            (repo_root / "test_added.py").write_text("", encoding="utf-8")

            calls: list[list[str]] = []

            def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0)

            exit_code = check.main(
                [],
                repo_root=repo_root,
                python_executable="/fake/venv/python",
                command_runner=fake_runner,
                tool_checker=lambda name: True,
                stream=io.StringIO(),
            )

        self.assertEqual(exit_code, 0)
        _, unittest_cmd, ruff_cmd, black_cmd = calls
        self.assertEqual(unittest_cmd[-2:], ["test_added", "test_alpha"])
        self.assertNotIn("test_ignored", unittest_cmd)
        self.assertNotIn("test_sandbox", unittest_cmd)
        self.assertEqual(
            ruff_cmd,
            [
                "/fake/venv/python",
                "-m",
                "ruff",
                "check",
                "app",
                "api",
                "test_added.py",
                "test_alpha.py",
                "scripts",
            ],
        )
        self.assertEqual(
            black_cmd,
            [
                "/fake/venv/python",
                "-m",
                "black",
                "--check",
                "app",
                "api",
                "test_added.py",
                "test_alpha.py",
                "scripts",
            ],
        )

    def test_fails_when_zero_top_level_test_modules_are_discovered(self) -> None:
        from scripts import check

        with TemporaryDirectory() as tmpdir:
            repo_root = _make_fake_repo(Path(tmpdir), [])
            calls: list[list[str]] = []

            def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0)

            output = io.StringIO()
            exit_code = check.main(
                ["regression"],
                repo_root=repo_root,
                python_executable="/fake/venv/python",
                command_runner=fake_runner,
                tool_checker=lambda name: True,
                stream=output,
            )

        self.assertNotEqual(exit_code, 0)
        self.assertEqual(len(calls), 1)
        summary = output.getvalue()
        self.assertIn("[PASS] smoke", summary)
        self.assertIn("[FAIL] unittest", summary)
        self.assertIn("No top-level test_*.py", summary)

    def test_runs_all_selected_steps_after_earlier_failure_and_exits_nonzero(self) -> None:
        from scripts import check

        with TemporaryDirectory() as tmpdir:
            repo_root = _make_fake_repo(Path(tmpdir), ["test_alpha.py"])
            calls: list[list[str]] = []

            def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                failed = "smoke_check.py" in cmd[-1] or "ruff" in cmd
                return subprocess.CompletedProcess(cmd, 1 if failed else 0)

            output = io.StringIO()
            exit_code = check.main(
                [],
                repo_root=repo_root,
                python_executable="/fake/venv/python",
                command_runner=fake_runner,
                tool_checker=lambda name: True,
                stream=output,
            )

        self.assertNotEqual(exit_code, 0)
        self.assertEqual(len(calls), 4)
        summary = output.getvalue()
        self.assertIn("[FAIL] smoke", summary)
        self.assertIn("[PASS] unittest", summary)
        self.assertIn("[FAIL] ruff", summary)
        self.assertIn("[PASS] black", summary)

    def test_lint_mode_reports_actionable_error_when_tool_is_missing(self) -> None:
        from scripts import check

        with TemporaryDirectory() as tmpdir:
            repo_root = _make_fake_repo(Path(tmpdir), ["test_alpha.py"])
            calls: list[list[str]] = []

            def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0)

            output = io.StringIO()
            exit_code = check.main(
                ["lint"],
                repo_root=repo_root,
                python_executable="/fake/venv/python",
                command_runner=fake_runner,
                tool_checker=lambda name: name == "black",
                stream=output,
            )

        self.assertNotEqual(exit_code, 0)
        self.assertEqual(len(calls), 1)
        self.assertIn("black", calls[0])
        summary = output.getvalue()
        self.assertIn("[FAIL] ruff", summary)
        self.assertIn("requirements-dev.txt", summary)
        self.assertIn("[PASS] black", summary)

    def test_cli_help_runs_from_outside_repo_root(self) -> None:
        with TemporaryDirectory() as other_cwd:
            completed = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / "check.py"), "--help"],
                cwd=other_cwd,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(completed.returncode, 0)
        self.assertIn("regression", completed.stdout)
        self.assertIn("lint", completed.stdout)

    def test_real_subprocess_regression_succeeds_from_another_cwd_and_fails_on_empty_suite(
        self,
    ) -> None:
        from scripts import check

        with TemporaryDirectory() as repo_tmp, TemporaryDirectory() as other_cwd:
            repo_root = _make_fake_repo(Path(repo_tmp), [])
            (repo_root / "test_sample.py").write_text(
                "import unittest\n\n"
                "class SampleTests(unittest.TestCase):\n"
                "    def test_ok(self) -> None:\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )

            previous_cwd = Path.cwd()
            try:
                os.chdir(other_cwd)
                pass_output = io.StringIO()
                pass_code = check.run_checks(
                    "regression",
                    repo_root=repo_root,
                    python_executable=sys.executable,
                    stream=pass_output,
                )

                (repo_root / "test_sample.py").unlink()
                (repo_root / "test_empty.py").write_text("# no tests here\n", encoding="utf-8")
                fail_output = io.StringIO()
                fail_code = check.run_checks(
                    "regression",
                    repo_root=repo_root,
                    python_executable=sys.executable,
                    stream=fail_output,
                )
            finally:
                os.chdir(previous_cwd)

        self.assertEqual(pass_code, 0)
        self.assertIn("[PASS] smoke", pass_output.getvalue())
        self.assertIn("[PASS] unittest", pass_output.getvalue())
        self.assertNotEqual(fail_code, 0)
        self.assertIn("[FAIL] unittest", fail_output.getvalue())


if __name__ == "__main__":
    unittest.main()
