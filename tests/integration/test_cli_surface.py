# -*- coding: utf-8 -*-
"""Integration tests for the QwenPaw CLI surface (coverage sprint 4).

Covers src/qwenpaw/cli/* (CLI & Diagnostics module, 4,390 uncovered
lines, integration coverage 1.9%).

Two tiers:
1. ``--help`` for every registered subcommand (exercises the lazy
   command loader + click wiring, no server needed).
2. Read-only subcommands pointed at the test server via --base-url
   (exercises the HTTP client paths).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from urllib.parse import urlparse

import pytest

_SUBCOMMANDS = [
    "acp",
    "app",
    "hub",
    "channels",
    "channel",
    "daemon",
    "chats",
    "chat",
    "clean",
    "cron",
    "env",
    "init",
    "models",
    "skills",
    "tui",
    "uninstall",
    "desktop",
    "update",
    "shutdown",
    "auth",
    "agents",
    "agent",
    "plugin",
    "task",
    "doctor",
    "auto",
]


def _run_cli(*args, timeout=60, env=None):
    return subprocess.run(
        [sys.executable, "-m", "qwenpaw", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


@pytest.fixture
def llm_blackhole_proxy():
    """Yield a local proxy URL that never answers any request.

    The listening socket completes TCP handshakes into its backlog but
    never accepts or replies, so clients routed through it run into their
    own timeout. Everything stays on loopback: the outcome is independent
    of the runner's route to external endpoints.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(16)
        yield f"http://127.0.0.1:{srv.getsockname()[1]}"


def _offline_env(proxy_url: str, tmp_path) -> dict:
    """Build a subprocess environment with no route to external services.

    External HTTP(S) is routed to the blackhole proxy; loopback stays
    direct so API checks still reach the test server. QwenPaw directories
    point to a fresh tmp location so the CLI reads empty defaults instead
    of any developer configuration.
    """
    env = os.environ.copy()
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env[key] = proxy_url
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"
    for name in (
        "QWENPAW_WORKING_DIR",
        "QWENPAW_SECRET_DIR",
        "QWENPAW_BACKUP_DIR",
    ):
        subdir = tmp_path / name.lower()
        subdir.mkdir(parents=True, exist_ok=True)
        env[name] = str(subdir)
    return env


def _active_llm_verdict(stdout: str) -> str:
    """Return the first non-empty stdout line after the Active LLM header.

    doctor prints 'OK — ...' or 'SKIP — ...' there when the check passes
    or is skipped; on failure the verdict goes to stderr and the next
    stdout line belongs to a later section.
    """
    section = stdout.split("=== Active LLM ===", 1)[1]
    lines = [line for line in section.splitlines() if line.strip()]
    return lines[0] if lines else ""


@pytest.mark.integration
@pytest.mark.p1
def test_cli_root_help() -> None:
    """qwenpaw --help lists the command group."""
    proc = _run_cli("--help")
    assert proc.returncode == 0, proc.stderr
    assert "Usage" in proc.stdout


@pytest.mark.integration
@pytest.mark.p1
def test_cli_version() -> None:
    """qwenpaw --version prints the version string."""
    proc = _run_cli("--version")
    assert proc.returncode == 0, proc.stderr
    assert "QwenPaw" in proc.stdout


@pytest.mark.parametrize("sub", _SUBCOMMANDS)
@pytest.mark.integration
@pytest.mark.p1
def test_cli_subcommand_help(sub) -> None:
    """qwenpaw <sub> --help loads the lazy command and shows usage."""
    proc = _run_cli(sub, "--help")
    assert proc.returncode == 0, proc.stderr
    assert "Usage" in proc.stdout


# ------------------------------------------------------------------ #
# read-only subcommands against the live test server
# ------------------------------------------------------------------ #


@pytest.mark.integration
@pytest.mark.p1
def test_cli_agents_list(app_server) -> None:
    """qwenpaw agents list reads the agent list over HTTP."""
    proc = _run_cli(
        "agents",
        "list",
        "--base-url",
        app_server.base_url,
    )
    assert proc.returncode == 0, proc.stderr
    assert "default" in proc.stdout


@pytest.mark.integration
@pytest.mark.p1
def test_cli_cron_list(app_server) -> None:
    """qwenpaw cron list reads cron jobs over HTTP."""
    proc = _run_cli("cron", "list", "--base-url", app_server.base_url)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.integration
@pytest.mark.p1
def test_cli_channels_list() -> None:
    """qwenpaw channels list reads channel config locally."""
    proc = _run_cli("channels", "list")
    assert proc.returncode == 0, proc.stderr


@pytest.mark.integration
@pytest.mark.p1
def test_cli_skills_list() -> None:
    """qwenpaw skills list reads the local skill pool."""
    proc = _run_cli("skills", "list")
    assert proc.returncode == 0, proc.stderr


@pytest.mark.integration
@pytest.mark.p1
def test_cli_models_list() -> None:
    """qwenpaw models list reads provider config locally."""
    proc = _run_cli("models", "list")
    assert proc.returncode == 0, proc.stderr


@pytest.mark.integration
@pytest.mark.p1
def test_cli_chats_list(app_server) -> None:
    """qwenpaw chats list reads sessions over HTTP."""
    proc = _run_cli("chats", "list", "--base-url", app_server.base_url)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.integration
@pytest.mark.p1
def test_cli_env_list() -> None:
    """qwenpaw env list prints environment variables (no server)."""
    proc = _run_cli("env", "list")
    assert proc.returncode == 0, proc.stderr


@pytest.mark.integration
@pytest.mark.p1
def test_cli_doctor_runs(app_server, llm_blackhole_proxy, tmp_path) -> None:
    """qwenpaw doctor performs read-only diagnostics.

    The LLM ping is routed to a local blackhole proxy with a short
    --llm-timeout, and API checks target the test server, so the run
    completes deterministically without touching external services.
    """
    target = urlparse(app_server.base_url)
    proc = _run_cli(
        "--host",
        target.hostname,
        "--port",
        str(target.port),
        "doctor",
        "--timeout",
        "2",
        "--llm-timeout",
        "1",
        timeout=120,
        env=_offline_env(llm_blackhole_proxy, tmp_path),
    )
    # doctor may report warnings but must not crash
    assert proc.returncode in (0, 1), proc.stderr


@pytest.mark.integration
@pytest.mark.p1
def test_cli_doctor_llm_failure_still_reported(
    app_server,
    llm_blackhole_proxy,
    tmp_path,
) -> None:
    """An LLM ping exceeding the short --llm-timeout is still reported.

    Detection-power companion to test_cli_doctor_runs: shortening the LLM
    timeout must not turn the Active LLM check into a silent OK or SKIP
    while the endpoint is unreachable.
    """
    target = urlparse(app_server.base_url)
    proc = _run_cli(
        "--host",
        target.hostname,
        "--port",
        str(target.port),
        "doctor",
        "--timeout",
        "2",
        "--llm-timeout",
        "1",
        timeout=120,
        env=_offline_env(llm_blackhole_proxy, tmp_path),
    )
    assert proc.returncode == 1, proc.stderr
    assert "=== Active LLM ===" in proc.stdout
    verdict = _active_llm_verdict(proc.stdout)
    assert not verdict.startswith(("OK", "SKIP")), proc.stdout
    assert "unreachable" in proc.stderr, proc.stderr
