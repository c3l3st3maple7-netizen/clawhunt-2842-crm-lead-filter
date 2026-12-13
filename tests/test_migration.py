"""The Alembic history must build, drift-check and reverse a from-scratch database."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]


def sa_url() -> str:
    return os.environ["DATABASE_URL"]


def libpq_url(url: str) -> str:
    return url.replace("postgresql+psycopg", "postgresql")


def run_alembic(target_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": target_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_migration_upgrade_check_downgrade_upgrade() -> None:
    name = f"qa_2842_mig_{uuid.uuid4().hex[:8]}"
    admin = libpq_url(sa_url())
    try:
        with psycopg.connect(admin, autocommit=True) as connection:
            connection.execute(f'CREATE DATABASE "{name}"')
    except psycopg.Error as exc:  # pragma: no cover - depends on the role's privileges
        pytest.skip(f"cannot create a scratch database: {exc}")

    target = f"{sa_url().rsplit('/', 1)[0]}/{name}"
    libpq_target = libpq_url(target)
    try:
        for args in (("upgrade", "head"), ("check",)):
            result = run_alembic(target, *args)
            assert result.returncode == 0, result.stderr
        with psycopg.connect(libpq_target) as connection:
            row = connection.execute("select to_regclass('public.crm_lead')").fetchone()
            assert row is not None and row[0] is not None
            assert connection.execute("select 1 from pg_extension where extname = 'pg_trgm'").fetchone()

        result = run_alembic(target, "downgrade", "base")
        assert result.returncode == 0, result.stderr
        with psycopg.connect(libpq_target) as connection:
            row = connection.execute("select to_regclass('public.crm_lead')").fetchone()
            assert row is not None and row[0] is None

        result = run_alembic(target, "upgrade", "head")
        assert result.returncode == 0, result.stderr
        with psycopg.connect(libpq_target) as connection:
            row = connection.execute("select to_regclass('public.crm_lead')").fetchone()
            assert row is not None and row[0] is not None
    finally:
        with psycopg.connect(admin, autocommit=True) as connection:
            connection.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_the_schema_the_models_expect_is_the_schema_the_migration_creates() -> None:
    """``alembic check`` is the drift gate; this asserts the gate itself is wired up."""
    result = run_alembic(sa_url(), "check")
    assert result.returncode == 0, result.stderr
    assert "No new upgrade operations detected." in result.stdout
