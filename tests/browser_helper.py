from __future__ import annotations

import html
import os
import re
import shutil
import signal
import subprocess
import sys
import unittest
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from werkzeug.serving import BaseWSGIServer, WSGIRequestHandler, make_server

_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})
_SUPPORTED_BROWSERS_TEXT = "Google Chrome, Chromium, or Microsoft Edge"
_CHROME_PATH_NAMES = ("google-chrome", "chromium", "chromium-browser", "chrome")
_EDGE_PATH_NAMES = ("msedge",)
_STDERR_SNIPPET_LIMIT = 800
_DATA_TEST_RESULT_RE = re.compile(r'data-test-result="([^"]+)"')

DEFAULT_HEADLESS_FLAGS: tuple[str, ...] = (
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
    "--disable-features=msEdgeCollections,msEdgeSidebarV2,msHubApps,OptimizationHints,MediaRouter",
)


@dataclass(frozen=True)
class BrowserDumpResult:
    browser: str
    url: str
    returncode: int
    stdout: str
    stderr: str


class BrowserConfigurationError(AssertionError):
    pass


class BrowserExecutionError(AssertionError):
    pass


class BrowserTimeoutError(BrowserExecutionError):
    pass


class _QuietRequestHandler(WSGIRequestHandler):
    # Silences access lines only; server errors and tracebacks use other log methods.
    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        pass


def make_quiet_server(app: Any) -> BaseWSGIServer:
    return make_server("127.0.0.1", 0, app, threaded=True, request_handler=_QuietRequestHandler)


def _is_truthy(value: str | None) -> bool:
    return value is not None and value.strip().lower() in _TRUTHY_VALUES


def _default_is_executable(path: Path, *, env: Mapping[str, str]) -> bool:
    if not path.is_file() or not os.access(path, os.X_OK):
        return False
    if os.name == "nt":
        raw_pathext = env.get("PATHEXT") or os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
        allowed_exts = {ext.strip().lower() for ext in raw_pathext.split(";") if ext.strip()}
        return path.suffix.lower() in allowed_exts
    return True


def _unique_paths(candidates: list[Path]) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for candidate in candidates:
        key = str(candidate).lower()
        if key not in seen:
            seen.add(key)
            result.append(candidate)
    return result


def _windows_chrome_candidates(env: Mapping[str, str]) -> list[Path]:
    program_files = env.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = env.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    local_app_data = env.get("LOCALAPPDATA")
    candidates = [
        Path(program_files) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(program_files_x86) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(program_files) / "Chromium" / "Application" / "chrome.exe",
    ]
    if local_app_data:
        candidates.extend(
            [
                Path(local_app_data) / "Google" / "Chrome" / "Application" / "chrome.exe",
                Path(local_app_data) / "Chromium" / "Application" / "chrome.exe",
            ]
        )
    return _unique_paths(candidates)


def _windows_edge_candidates(env: Mapping[str, str]) -> list[Path]:
    program_files_x86 = env.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    program_files = env.get("PROGRAMFILES", r"C:\Program Files")
    local_app_data = env.get("LOCALAPPDATA")
    candidates = [
        Path(program_files_x86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(program_files) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    if local_app_data:
        candidates.append(
            Path(local_app_data) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        )
    return _unique_paths(candidates)


def is_browser_required(env: Mapping[str, str] | None = None) -> bool:
    active_env = os.environ if env is None else env
    return _is_truthy(active_env.get("CI")) or _is_truthy(active_env.get("FUSBALL_REQUIRE_BROWSER"))


def find_browser(
    *,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    is_executable: Callable[[Path], bool] | None = None,
    platform: str = sys.platform,
) -> str | None:
    active_env = os.environ if env is None else env
    check_exec = (
        is_executable
        if is_executable is not None
        else (lambda path: _default_is_executable(path, env=active_env))
    )

    override = active_env.get("FUSBALL_BROWSER_BIN")
    if override is not None and override != "":
        candidate_raw = override.strip()
        if not candidate_raw:
            raise BrowserConfigurationError(
                f"FUSBALL_BROWSER_BIN is set to an invalid path: {override!r}"
            )
        candidate_path = Path(candidate_raw)
        has_separator = os.sep in candidate_raw or (
            os.altsep is not None and os.altsep in candidate_raw
        )
        if not has_separator and not check_exec(candidate_path):
            resolved_from_path = which(candidate_raw)
            if resolved_from_path and check_exec(Path(resolved_from_path)):
                return resolved_from_path
        if check_exec(candidate_path):
            return str(candidate_path)
        raise BrowserConfigurationError(
            f"FUSBALL_BROWSER_BIN points to a missing or non-executable browser: {override!r}"
        )

    for path_names, windows_candidates_fn in (
        (_CHROME_PATH_NAMES, _windows_chrome_candidates),
        (_EDGE_PATH_NAMES, _windows_edge_candidates),
    ):
        for name in path_names:
            found = which(name)
            if found and check_exec(Path(found)):
                return found
        if platform == "win32":
            for path in windows_candidates_fn(active_env):
                if check_exec(path):
                    return str(path)

    return None


def require_browser(
    test_case: unittest.TestCase,
    *,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    is_executable: Callable[[Path], bool] | None = None,
    platform: str = sys.platform,
) -> str:
    active_env = os.environ if env is None else env
    try:
        browser = find_browser(
            env=active_env,
            which=which,
            is_executable=is_executable,
            platform=platform,
        )
    except BrowserConfigurationError as exc:
        test_case.fail(str(exc))
        raise AssertionError("unreachable") from exc

    if browser is not None:
        return browser

    if is_browser_required(active_env):
        test_case.fail(
            f"No supported headless browser ({_SUPPORTED_BROWSERS_TEXT}) was found, "
            "and browser regression tests are required (CI or FUSBALL_REQUIRE_BROWSER is set). "
            "Install a supported browser or set FUSBALL_BROWSER_BIN."
        )
    test_case.skipTest(
        f"{_SUPPORTED_BROWSERS_TEXT} is required for browser regression tests; "
        "install one or set FUSBALL_BROWSER_BIN."
    )
    raise AssertionError("unreachable")


def _coerce_text(chunk: str | bytes | None) -> str:
    if chunk is None:
        return ""
    if isinstance(chunk, bytes):
        return chunk.decode("utf-8", errors="replace")
    return chunk


def _select_stream_output(initial: str | bytes | None, post: str | bytes | None) -> str:
    # Prefer post-kill communicate() output because CPython retains pre-timeout
    # chunks in the Popen buffer on both Windows and POSIX.
    post_text = _coerce_text(post)
    return post_text if post_text else _coerce_text(initial)


def _bound_snippet(text: str, limit: int = _STDERR_SNIPPET_LIMIT) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "<empty>"
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[:limit]}... (truncated, {len(cleaned)} chars total)"


def _describe_data_test_result(stdout: str) -> str:
    match = _DATA_TEST_RESULT_RE.search(stdout)
    if match:
        return f"found ({match.group(1)!r})"
    if "data-test-result" in stdout:
        return "found (unparsed attribute)"
    return "not found"


def assert_browser_test_passed(test_case: unittest.TestCase, result: BrowserDumpResult) -> None:
    # Fail with the reported value only: unittest's container assertions would print the whole DOM.
    match = _DATA_TEST_RESULT_RE.search(result.stdout)
    if match is None:
        test_case.fail(
            "Browser test set no data-test-result marker. "
            f"Output: {_bound_snippet(result.stdout)}"
        )
    reported = html.unescape(match.group(1))
    if reported != "pass":
        test_case.fail(f"Browser test reported: {reported}")


def _close_pipes(proc: Any) -> None:
    for stream in (getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def _terminate_process_tree(proc: Any) -> None:
    pid = getattr(proc, "pid", None)
    if pid is not None:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                pass
        else:
            try:
                os.killpg(pid, signal.SIGKILL)
                return
            except ProcessLookupError:
                return
            except OSError:
                pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def build_headless_command(
    browser: str,
    url: str,
    *,
    user_data_dir: Path,
    virtual_time_budget_ms: int = 15000,
    window_size: str | None = None,
) -> list[str]:
    cmd = [
        browser,
        *DEFAULT_HEADLESS_FLAGS,
        f"--user-data-dir={user_data_dir}",
    ]
    if window_size:
        cmd.append(f"--window-size={window_size}")
    cmd.extend(
        [
            f"--virtual-time-budget={virtual_time_budget_ms}",
            "--dump-dom",
            url,
        ]
    )
    return cmd


def run_headless_dom_dump(
    url: str,
    *,
    browser: str,
    virtual_time_budget_ms: int = 15000,
    window_size: str | None = None,
    timeout: float = 60.0,
    popen_factory: Callable[..., Any] = subprocess.Popen,
    process_tree_killer: Callable[[Any], None] | None = None,
) -> BrowserDumpResult:
    killer = _terminate_process_tree if process_tree_killer is None else process_tree_killer

    with TemporaryDirectory(prefix="fusball-browser-") as run_dir:
        run_path = Path(run_dir)
        profile_dir = run_path / "profile"
        temp_dir = run_path / "tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        proc_env = {
            **os.environ,
            "TEMP": str(temp_dir),
            "TMP": str(temp_dir),
            "TMPDIR": str(temp_dir),
        }
        cmd = build_headless_command(
            browser,
            url,
            user_data_dir=profile_dir,
            virtual_time_budget_ms=virtual_time_budget_ms,
            window_size=window_size,
        )
        popen_kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "env": proc_env,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        proc = popen_factory(cmd, **popen_kwargs)
        try:
            try:
                stdout_raw, stderr_raw = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                killer(proc)
                try:
                    post_stdout, post_stderr = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    _close_pipes(proc)
                    post_stdout, post_stderr = "", ""
                stdout = _select_stream_output(exc.stdout, post_stdout)
                stderr = _select_stream_output(exc.stderr, post_stderr)
                stdout_status = f"received ({len(stdout)} chars)" if stdout else "empty"
                marker_status = _describe_data_test_result(stdout)
                raise BrowserTimeoutError(
                    "Headless browser timed out.\n"
                    f"  browser: {browser}\n"
                    f"  url: {url}\n"
                    f"  timeout: {timeout:g}s\n"
                    f"  stdout: {stdout_status}\n"
                    f"  data-test-result: {marker_status}\n"
                    f"  stderr: {_bound_snippet(stderr)}"
                ) from exc
        finally:
            if proc.poll() is None:
                killer(proc)
            _close_pipes(proc)

        stdout = _coerce_text(stdout_raw)
        stderr = _coerce_text(stderr_raw)
        returncode = int(proc.returncode) if proc.returncode is not None else -1
        if returncode != 0:
            raise BrowserExecutionError(
                "Headless browser exited with non-zero status.\n"
                f"  browser: {browser}\n"
                f"  url: {url}\n"
                f"  returncode: {returncode}\n"
                f"  data-test-result: {_describe_data_test_result(stdout)}\n"
                f"  stderr: {_bound_snippet(stderr)}"
            )

        return BrowserDumpResult(
            browser=browser,
            url=url,
            returncode=returncode,
            stdout=stdout,
            stderr=stderr,
        )
