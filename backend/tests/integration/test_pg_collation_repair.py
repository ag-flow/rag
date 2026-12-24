"""scripts/pg-collation-repair.sh : réalignement des règles de tri Postgres.

Le SQL du script tourne sur le vrai Postgres de test ; seul `docker` est doublé,
par un relais qui exécute sur place la commande destinée au conteneur. Une base
périmée se simule en réécrivant sa version de tri dans `pg_database`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
import pytest

pytestmark = pytest.mark.skipif(shutil.which("psql") is None, reason="client psql absent")

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "pg-collation-repair.sh"
STALE_VERSION = "1.0"

# docker compose -f <fichier> exec -T postgres <commande…>
_DOCKER_RELAY = """#!/usr/bin/env bash
[ "$1 $2 $4 $5 $6" = "compose -f exec -T postgres" ] || { echo "inattendu: $*" >&2; exit 64; }
shift 6
exec "$@"
"""


def _run(tmp_path: Path, dsn: str) -> subprocess.CompletedProcess[str]:
    relay = tmp_path / "docker"
    relay.write_text(_DOCKER_RELAY)
    relay.chmod(0o755)
    url = urlsplit(dsn)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "POSTGRES_USER": url.username or "",
        "PGPASSWORD": url.password or "",
        "PGHOST": url.hostname or "",
        "PGPORT": str(url.port),
    }
    return subprocess.run(
        ["bash", str(SCRIPT), "compose.yml"], env=env, capture_output=True, text=True, check=False
    )


async def _make_stale(conn: asyncpg.Connection) -> None:
    if await _version(conn) is None:
        pytest.skip("Postgres de test en locale C : aucune version de tri à périmer")
    await conn.execute(
        "UPDATE pg_database SET datcollversion = $1 WHERE datname = current_database()",
        STALE_VERSION,
    )


async def _version(conn: asyncpg.Connection) -> str | None:
    return await conn.fetchval(
        "SELECT datcollversion FROM pg_database WHERE datname = current_database()"
    )


async def _filenode(conn: asyncpg.Connection, index: str) -> int:
    # REINDEX écrit un nouveau fichier : un filenode changé prouve la reconstruction.
    return await conn.fetchval("SELECT pg_relation_filenode($1::text::regclass)", index)


@pytest.mark.asyncio
async def test_repair_stale_database_rebuilds_only_text_indexes(
    tmp_path: Path, pg_container: str
) -> None:
    conn = await asyncpg.connect(pg_container)
    try:
        actual = await _version(conn)
        await conn.execute(
            'CREATE TABLE "Docs" (id int PRIMARY KEY, path text, code text COLLATE "C");'
            'CREATE UNIQUE INDEX "Path-idx" ON "Docs" (path);'
            'CREATE INDEX code_idx ON "Docs" (code)'
        )
        await _make_stale(conn)
        names = ('"Path-idx"', '"Docs_pkey"', "code_idx")
        before = {name: await _filenode(conn, name) for name in names}

        result = _run(tmp_path, pg_container)

        assert result.returncode == 0, result.stderr
        after = {name: await _filenode(conn, name) for name in names}
        assert after['"Path-idx"'] != before['"Path-idx"']
        assert after['"Docs_pkey"'] == before['"Docs_pkey"']
        assert after["code_idx"] == before["code_idx"]
        assert await _version(conn) == actual
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_repair_up_to_date_database_leaves_indexes_untouched(
    tmp_path: Path, pg_container: str
) -> None:
    conn = await asyncpg.connect(pg_container)
    try:
        await conn.execute("CREATE TABLE docs (path text); CREATE INDEX path_idx ON docs (path)")
        before = await _filenode(conn, "path_idx")

        result = _run(tmp_path, pg_container)

        assert result.returncode == 0, result.stderr
        assert await _filenode(conn, "path_idx") == before
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_repair_failing_reindex_stops_and_keeps_database_stale(
    tmp_path: Path, pg_container: str
) -> None:
    """Une base mal reconstruite ne doit jamais être déclarée saine."""
    conn = await asyncpg.connect(pg_container)
    try:
        await conn.execute(
            "CREATE FUNCTION key(text) RETURNS text IMMUTABLE LANGUAGE plpgsql"
            " AS $$ BEGIN RETURN $1; END $$;"
            "CREATE TABLE docs (path text); INSERT INTO docs VALUES ('a');"
            "CREATE INDEX key_idx ON docs (key(path));"
            "CREATE OR REPLACE FUNCTION key(text) RETURNS text IMMUTABLE LANGUAGE plpgsql"
            " AS $$ BEGIN RAISE EXCEPTION 'cassé'; END $$"
        )
        await _make_stale(conn)

        result = _run(tmp_path, pg_container)

        dbname = urlsplit(pg_container).path.lstrip("/")
        assert result.returncode == 1
        assert f"Base '{dbname}'" in result.stderr
        assert await _version(conn) == STALE_VERSION
    finally:
        await conn.close()
