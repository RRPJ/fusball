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
MYPY_TARGETS = ("app/services", "app/blueprints")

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


@dataclass(frozen=True)
class _RunContext:
    repo_root: Path
    python_executable: str
    command_runner: CommandRunner
    tool_checker: ToolChecker
    stream: TextIO


def _default_command_runner(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, check=False)


def _default_tool_checker(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def _discover_test_files(repo_root: Path) -> list[Path]:
    return sorted(p for p in repo_root.glob("test_*.py") if p.is_file())


def _lint_targets(test_files: Sequence[Path]) -> list[str]:
    return ["app", "api", *[p.name for p in test_files], "tests", "scripts"]


def _announce_step(name: str, stream: TextIO) -> None:
    print(f"==> Running {name}...", file=stream, flush=True)


def _run_command_step(name: str, cmd: list[str], ctx: _RunContext) -> StepResult:
    completed = ctx.command_runner(cmd, ctx.repo_root)
    return StepResult(name=name, passed=completed.returncode == 0)


def _fail_step(name: str, detail: str, stream: TextIO) -> StepResult:
    print(f"ERROR: {detail}", file=stream, flush=True)
    return StepResult(name=name, passed=False, detail=detail)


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

    ctx = _RunContext(
        repo_root=repo_root,
        python_executable=python_executable,
        command_runner=command_runner,
        tool_checker=tool_checker,
        stream=stream if stream is not None else sys.stdout,
    )
    test_files = _discover_test_files(ctx.repo_root)
    lint_targets = _lint_targets(test_files)

    results: list[StepResult] = []
    if mode in ("all", "regression"):
        _announce_step("smoke", ctx.stream)
        smoke_cmd = [ctx.python_executable, str(ctx.repo_root / "scripts" / "smoke_check.py")]
        results.append(_run_command_step("smoke", smoke_cmd, ctx))

        _announce_step("unittest", ctx.stream)
        if not test_files:
            results.append(
                _fail_step(
                    "unittest",
                    f"No top-level test_*.py modules discovered in {ctx.repo_root}",
                    ctx.stream,
                )
            )
        else:
            unittest_cmd = [
                ctx.python_executable,
                "-c",
                _UNITTEST_RUNNER_SNIPPET,
                *[p.stem for p in test_files],
            ]
            results.append(_run_command_step("unittest", unittest_cmd, ctx))

    if mode in ("all", "lint"):
        for name, cmd in (
            ("ruff", [ctx.python_executable, "-m", "ruff", "check", *lint_targets]),
            ("black", [ctx.python_executable, "-m", "black", "--check", *lint_targets]),
            ("mypy", [ctx.python_executable, "-m", "mypy", *MYPY_TARGETS]),
        ):
            _announce_step(name, ctx.stream)
            if not ctx.tool_checker(name):
                results.append(
                    _fail_step(
                        name,
                        f"'{name}' is not installed in {ctx.python_executable}. "
                        "Install dev dependencies with: pip install -r requirements-dev.txt",
                        ctx.stream,
                    )
                )
                continue
            results.append(_run_command_step(name, cmd, ctx))

    print("\nVerification summary:", file=ctx.stream, flush=True)
    for result in results:
        status = "PASS" if result.passed else "FAIL"
        line = f"  [{status}] {result.name}"
        if result.detail:
            line = f"{line}: {result.detail}"
        print(line, file=ctx.stream, flush=True)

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
        help=(
            "Checks to run: all (default), regression (smoke + unittest), "
            "or lint (ruff + black + mypy)."
        ),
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
