from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

REPO_ROOT = Path(__file__).resolve().parents[1]
VALID_MODES = ("all", "regression", "lint")

_UNITTEST_RUNNER_SNIPPET = (
    "import os, sys, unittest; "
    "sys.path.insert(0, os.getcwd()); "
    "prog = unittest.main(module=None, argv=['unittest', *sys.argv[1:]], exit=False); "
    "sys.stderr.write('ERROR: Zero unittest test cases were executed.\\n') "
    "if prog.result.testsRun == 0 else None; "
    "sys.exit(0 if prog.result.wasSuccessful() and prog.result.testsRun > 0 else 1)"
)

CommandRunner = Callable[[list[str], Path], subprocess.CompletedProcess[str]]
ToolChecker = Callable[[str], bool]


@dataclass(frozen=True)
class StepResult:
    name: str
    passed: bool
    detail: str = ""


def _default_command_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, check=False)


def _default_tool_checker(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def _discover_test_files(repo_root: Path) -> list[Path]:
    return sorted(p for p in repo_root.glob("test_*.py") if p.is_file())


def _lint_targets(test_files: Sequence[Path]) -> list[str]:
    return ["app", "api", *[p.name for p in test_files], "scripts"]


def run_checks(
    mode: str = "all",
    *,
    repo_root: Path = REPO_ROOT,
    python_executable: str = sys.executable,
    command_runner: CommandRunner = _default_command_runner,
    tool_checker: ToolChecker = _default_tool_checker,
    stream: TextIO | None = None,
) -> int:
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported check mode: {mode!r}")

    out = stream if stream is not None else sys.stdout
    test_files = _discover_test_files(repo_root)
    lint_targets = _lint_targets(test_files)

    results: list[StepResult] = []
    if mode in ("all", "regression"):
        print("==> Running smoke...", file=out, flush=True)
        smoke_cmd = [python_executable, str(repo_root / "scripts" / "smoke_check.py")]
        smoke_completed = command_runner(smoke_cmd, repo_root)
        results.append(StepResult(name="smoke", passed=smoke_completed.returncode == 0))

        print("==> Running unittest...", file=out, flush=True)
        if not test_files:
            detail = f"No top-level test_*.py modules discovered in {repo_root}"
            print(f"ERROR: {detail}", file=out, flush=True)
            results.append(StepResult(name="unittest", passed=False, detail=detail))
        else:
            unittest_cmd = [
                python_executable,
                "-c",
                _UNITTEST_RUNNER_SNIPPET,
                *[p.stem for p in test_files],
            ]
            unittest_completed = command_runner(unittest_cmd, repo_root)
            results.append(StepResult(name="unittest", passed=unittest_completed.returncode == 0))

    if mode in ("all", "lint"):
        for name, cmd in (
            ("ruff", [python_executable, "-m", "ruff", "check", *lint_targets]),
            ("black", [python_executable, "-m", "black", "--check", *lint_targets]),
        ):
            print(f"==> Running {name}...", file=out, flush=True)
            if not tool_checker(name):
                detail = (
                    f"'{name}' is not installed in {python_executable}. "
                    "Install dev dependencies with: pip install -r requirements-dev.txt"
                )
                print(f"ERROR: {detail}", file=out, flush=True)
                results.append(StepResult(name=name, passed=False, detail=detail))
                continue
            completed = command_runner(cmd, repo_root)
            results.append(StepResult(name=name, passed=completed.returncode == 0))

    print("\nVerification summary:", file=out, flush=True)
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        line = f"  [{status}] {result.name}"
        if result.detail:
            line = f"{line}: {result.detail}"
        print(line, file=out, flush=True)

    return 0 if all(r.passed for r in results) else 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run local and CI verification checks for Fusball."
    )
    parser.add_argument(
        "mode",
        nargs="?",
        default="all",
        choices=VALID_MODES,
        help="Checks to run: all (default), regression (smoke + unittest), or lint (ruff + black).",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    repo_root: Path = REPO_ROOT,
    python_executable: str = sys.executable,
    command_runner: CommandRunner = _default_command_runner,
    tool_checker: ToolChecker = _default_tool_checker,
    stream: TextIO | None = None,
) -> int:
    args = _build_parser().parse_args(argv)
    return run_checks(
        args.mode,
        repo_root=repo_root,
        python_executable=python_executable,
        command_runner=command_runner,
        tool_checker=tool_checker,
        stream=stream,
    )


if __name__ == "__main__":
    raise SystemExit(main())
