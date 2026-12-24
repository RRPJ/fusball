from __future__ import annotations

import io
import os
import subprocess
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import check

REPO_ROOT = Path(__file__).resolve().parent
FAKE_PYTHON = "/fake/venv/python"


def _make_fake_repo(root: Path, test_files: list[str]) -> Path:
    for dirname in ("app", "api", "tests", "scripts"):
        (root / dirname).mkdir(parents=True, exist_ok=True)
    (root / "scripts" / "smoke_check.py").write_text("print('ok')\n", encoding="utf-8")
    for filename in test_files:
        (root / filename).write_text("", encoding="utf-8")
    return root


def _invoke_with_fake_repo(
    argv: list[str],
    test_files: list[str],
    *,
    setup_repo: Callable[[Path], None] | None = None,
    returncode_for: Callable[[list[str]], int] | None = None,
    tool_checker: Callable[[str], bool] | None = None,
) -> tuple[int, list[tuple[list[str], Path]], str, Path]:
    with TemporaryDirectory() as tmpdir:
        repo_root = _make_fake_repo(Path(tmpdir), test_files)
        if setup_repo is not None:
            setup_repo(repo_root)

        calls: list[tuple[list[str], Path]] = []

        def fake_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            calls.append((cmd, cwd))
            code = returncode_for(cmd) if returncode_for is not None else 0
            return subprocess.CompletedProcess(cmd, code)

        output = io.StringIO()
        exit_code = check.main(
            argv,
            repo_root=repo_root,
            python_executable=FAKE_PYTHON,
            command_runner=fake_runner,
            tool_checker=tool_checker if tool_checker is not None else (lambda _name: True),
            stream=output,
        )
        return exit_code, calls, output.getvalue(), repo_root


class CheckRunnerTests(unittest.TestCase):
    def test_default_mode_runs_all_checks_in_order_and_prints_summary(self) -> None:
        exit_code, calls, summary, repo_root = _invoke_with_fake_repo(
            [], ["test_beta.py", "test_alpha.py"]
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(calls), 5)
        self.assertTrue(all(cwd == repo_root for _, cwd in calls))

        smoke_cmd, unittest_cmd, ruff_cmd, black_cmd, mypy_cmd = [cmd for cmd, _ in calls]
        self.assertEqual(
            smoke_cmd,
            [FAKE_PYTHON, str(repo_root / "scripts" / "smoke_check.py")],
        )
        self.assertEqual(unittest_cmd[0], FAKE_PYTHON)
        self.assertEqual(unittest_cmd[-2:], ["test_alpha", "test_beta"])
        self.assertEqual(
            ruff_cmd,
            [
                FAKE_PYTHON,
                "-m",
                "ruff",
                "check",
                "app",
                "api",
                "test_alpha.py",
                "test_beta.py",
                "tests",
                "scripts",
            ],
        )
        self.assertEqual(
            black_cmd,
            [
                FAKE_PYTHON,
                "-m",
                "black",
                "--check",
                "app",
                "api",
                "test_alpha.py",
                "test_beta.py",
                "tests",
                "scripts",
            ],
        )
        self.assertEqual(
            mypy_cmd,
            [
                FAKE_PYTHON,
                "-m",
                "mypy",
                "app/services",
                "app/blueprints",
            ],
        )

        self.assertIn("PASS", summary)
        self.assertIn("smoke", summary)
        self.assertIn("unittest", summary)
        self.assertIn("ruff", summary)
        self.assertIn("black", summary)
        self.assertIn("mypy", summary)

    def test_regression_mode_runs_only_smoke_and_unittest_without_dev_tools(self) -> None:
        checked_tools: list[str] = []

        def fake_tool_checker(name: str) -> bool:
            checked_tools.append(name)
            return False

        exit_code, calls, summary, _ = _invoke_with_fake_repo(
            ["regression"], ["test_alpha.py"], tool_checker=fake_tool_checker
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(checked_tools, [])
        self.assertIn("smoke", summary)
        self.assertIn("unittest", summary)
        self.assertNotIn("ruff", summary)
        self.assertNotIn("black", summary)
        self.assertNotIn("mypy", summary)

    def test_lint_mode_runs_ruff_black_and_mypy_over_repo_targets(self) -> None:
        exit_code, calls, summary, _ = _invoke_with_fake_repo(["lint"], ["test_alpha.py"])

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            [cmd for cmd, _ in calls],
            [
                [
                    FAKE_PYTHON,
                    "-m",
                    "ruff",
                    "check",
                    "app",
                    "api",
                    "test_alpha.py",
                    "tests",
                    "scripts",
                ],
                [
                    FAKE_PYTHON,
                    "-m",
                    "black",
                    "--check",
                    "app",
                    "api",
                    "test_alpha.py",
                    "tests",
                    "scripts",
                ],
                [
                    FAKE_PYTHON,
                    "-m",
                    "mypy",
                    "app/services",
                    "app/blueprints",
                ],
            ],
        )
        self.assertNotIn("smoke", summary)
        self.assertNotIn("unittest", summary)
        self.assertIn("ruff", summary)
        self.assertIn("black", summary)
        self.assertIn("mypy", summary)

    def test_discovers_newly_added_top_level_tests_and_ignores_nested_directories(self) -> None:
        def populate(root: Path) -> None:
            (root / ".venv").mkdir()
            (root / ".venv" / "test_ignored.py").write_text("", encoding="utf-8")
            (root / "sandbox").mkdir()
            (root / "sandbox" / "test_sandbox.py").write_text("", encoding="utf-8")
            (root / "tests" / "browser_helper.py").write_text("", encoding="utf-8")
            (root / "test_added.py").write_text("", encoding="utf-8")

        exit_code, calls, _, _ = _invoke_with_fake_repo([], ["test_alpha.py"], setup_repo=populate)

        self.assertEqual(exit_code, 0)
        _, unittest_cmd, ruff_cmd, black_cmd, mypy_cmd = [cmd for cmd, _ in calls]
        self.assertEqual(unittest_cmd[-2:], ["test_added", "test_alpha"])
        self.assertNotIn("test_ignored", unittest_cmd)
        self.assertNotIn("test_sandbox", unittest_cmd)
        self.assertNotIn("browser_helper", unittest_cmd)
        self.assertEqual(
            ruff_cmd,
            [
                FAKE_PYTHON,
                "-m",
                "ruff",
                "check",
                "app",
                "api",
                "test_added.py",
                "test_alpha.py",
                "tests",
                "scripts",
            ],
        )
        self.assertEqual(
            black_cmd,
            [
                FAKE_PYTHON,
                "-m",
                "black",
                "--check",
                "app",
                "api",
                "test_added.py",
                "test_alpha.py",
                "tests",
                "scripts",
            ],
        )
        self.assertEqual(
            mypy_cmd,
            [
                FAKE_PYTHON,
                "-m",
                "mypy",
                "app/services",
                "app/blueprints",
            ],
        )

    def test_fails_when_zero_top_level_test_modules_are_discovered(self) -> None:
        exit_code, calls, summary, _ = _invoke_with_fake_repo(["regression"], [])

        self.assertNotEqual(exit_code, 0)
        self.assertEqual(len(calls), 1)
        self.assertIn("[PASS] smoke", summary)
        self.assertIn("[FAIL] unittest", summary)
        self.assertIn("No top-level test_*.py", summary)

    def test_runs_all_selected_steps_after_earlier_failure_and_exits_nonzero(self) -> None:
        exit_code, calls, summary, _ = _invoke_with_fake_repo(
            [],
            ["test_alpha.py"],
            returncode_for=lambda cmd: 1 if "smoke_check.py" in cmd[-1] or "ruff" in cmd else 0,
        )

        self.assertNotEqual(exit_code, 0)
        self.assertEqual(len(calls), 5)
        self.assertIn("[FAIL] smoke", summary)
        self.assertIn("[PASS] unittest", summary)
        self.assertIn("[FAIL] ruff", summary)
        self.assertIn("[PASS] black", summary)
        self.assertIn("[PASS] mypy", summary)

    def test_lint_mode_reports_actionable_error_when_tool_is_missing(self) -> None:
        exit_code, calls, summary, _ = _invoke_with_fake_repo(
            ["lint"],
            ["test_alpha.py"],
            tool_checker=lambda name: name == "black",
        )

        self.assertNotEqual(exit_code, 0)
        self.assertEqual(len(calls), 1)
        self.assertIn("black", calls[0][0])
        self.assertIn("[FAIL] ruff", summary)
        self.assertIn("[PASS] black", summary)
        self.assertIn("[FAIL] mypy", summary)
        self.assertIn("requirements-dev.txt", summary)

    def test_lint_mode_reports_actionable_error_when_only_mypy_is_missing(self) -> None:
        exit_code, calls, summary, _ = _invoke_with_fake_repo(
            ["lint"],
            ["test_alpha.py"],
            tool_checker=lambda name: name != "mypy",
        )

        self.assertNotEqual(exit_code, 0)
        self.assertEqual(len(calls), 2)
        self.assertIn("ruff", calls[0][0])
        self.assertIn("black", calls[1][0])
        self.assertIn("[PASS] ruff", summary)
        self.assertIn("[PASS] black", summary)
        self.assertIn("[FAIL] mypy", summary)
        self.assertIn("requirements-dev.txt", summary)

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
