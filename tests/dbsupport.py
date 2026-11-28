"""Which database the integration tests use, and the throwaway one they start themselves.

Kept apart from the fixtures so the safety rules are unit-tested without Docker:
- DATABASE_URL is never the test database: it may point at the development database,
  and the integration tests empty every content table and drop the schema.
- A self-started database is cleared before start, and removed again when the start fails or is
  interrupted.
"""

import os
import shutil
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]

# The throwaway database of compose.check.yaml, as its own compose project and port, so a run
# from the IDE never shares a container with scripts/check (atakerarthouse-check, 58432).
IDE_PROJECT = "atakerarthouse-ide"
IDE_PORT = "58433"
IDE_DATABASE_URL = f"postgresql+psycopg://check:check@127.0.0.1:{IDE_PORT}/check"
CHECK_COMPOSE_FILE = ROOT_DIR / "compose.check.yaml"
# The first run also downloads the postgres image; give it time.
COMPOSE_TIMEOUT_SECONDS = 600

ComposeRunner = Callable[..., subprocess.CompletedProcess[str]]


def resolve_test_database(environ: Mapping[str, str]) -> tuple[str, bool]:
    """(url, start_own): TEST_DATABASE_URL when given, else our own throwaway database.

    DATABASE_URL is deliberately not consulted.
    """
    given = environ.get("TEST_DATABASE_URL")
    if given:
        return given, False
    return IDE_DATABASE_URL, True


def run_compose(*args: str) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker")
    if docker is None:
        pytest.fail("integration tests need TEST_DATABASE_URL or Docker on PATH to start one")
    command_line = [docker, "compose", "-p", IDE_PROJECT, "-f", str(CHECK_COMPOSE_FILE), *args]
    return subprocess.run(
        command_line,
        capture_output=True,
        # Compose writes UTF-8; the Windows locale (e.g. cp1254) would choke on some bytes.
        encoding="utf-8",
        errors="replace",
        timeout=COMPOSE_TIMEOUT_SECONDS,
        check=False,
        env={**os.environ, "CHECK_DB_PORT": IDE_PORT},
    )


def _fail(args: str, result: subprocess.CompletedProcess[str]) -> None:
    pytest.fail(
        f"`docker compose {args}` for the throwaway test database failed"
        f" (is Docker running?):\n{result.stderr[-2000:]}"
    )


def start_ide_database(compose: ComposeRunner = run_compose) -> None:
    # A run that was hard-stopped (IDE Stop, killed process) skips teardown; clear its leftover so
    # no old rows leak into this run.
    compose("down", "-v")
    try:
        started = compose("up", "-d", "--wait")
    except BaseException:
        # Ctrl+C or a timeout while starting: the container may already exist.
        compose("down", "-v")
        raise
    if started.returncode != 0:
        compose("down", "-v")  # a half-started container must not stay behind
        _fail("up -d --wait", started)


def stop_ide_database(compose: ComposeRunner = run_compose) -> None:
    removed = compose("down", "-v")
    if removed.returncode != 0:
        _fail("down -v", removed)
