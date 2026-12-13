#!/bin/sh
# Start a private PostgreSQL 16 cluster on TCP 127.0.0.1 with SCRAM password auth.
# The cluster lives outside the repository (`PG_BASE`, default `.pgdata-2842`) and never
# touches a system database or another ticket's cluster. Running it twice is safe: the
# bootstrap phase always switches pg_hba to trust, sets the role password / creates the
# database, and only then turns SCRAM back on.
set -eu
cd "$(dirname "$0")/.."

BASE=${PG_BASE:-.pgdata-2842}
PORT=${PG_PORT:-55809}
DB=${PG_DB:-qa_2842}
DB_USER=${PG_USER:-postgres}
PASS=${PG_PASSWORD:-poc_local_pw}
PG_TEMPLATE=${PG_TEMPLATE:-}

if [ -z "${PG_BIN:-}" ]; then
  if command -v pg_config >/dev/null 2>&1; then
    PG_BIN=$(pg_config --bindir)
    PG_LIB=$(pg_config --libdir)
  else
    echo "pg_config is not on PATH: set PG_BIN to a PostgreSQL 16 bin directory" >&2
    exit 1
  fi
fi
PG_LIB=${PG_LIB:-}
if [ -n "$PG_LIB" ]; then
  export LD_LIBRARY_PATH="$PG_LIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi

if "$PG_BIN/pg_ctl" -D "$BASE/data" status >/dev/null 2>&1; then
  echo "postgres: already running on port $PORT"
else
  mkdir -p "$BASE/sock"
  if [ ! -s "$BASE/data/PG_VERSION" ]; then
    rm -rf "$BASE/data"
    mkdir -p "$BASE/data"
    if [ -n "$PG_TEMPLATE" ] && [ -d "$PG_TEMPLATE" ]; then
      cp -a "$PG_TEMPLATE/." "$BASE/data/"
    else
      "$PG_BIN/initdb" -D "$BASE/data" -U "$DB_USER" -A trust --encoding=UTF8 >/dev/null
    fi
    chmod 700 "$BASE/data"
  fi
  rm -f "$BASE/data/postmaster.pid"
  cat > "$BASE/data/pg_hba.conf" <<'HBA'
local   all             all                                     trust
host    all             all             127.0.0.1/32            trust
host    all             all             ::1/128                 trust
HBA
  "$PG_BIN/pg_ctl" -D "$BASE/data" -o "-p $PORT -k $BASE/sock -c listen_addresses=127.0.0.1 \
    -c fsync=off -c max_connections=100 -c password_encryption=scram-sha-256" \
    -l "$BASE/server.log" -w -t 60 start >/dev/null
fi

# Bootstrap phase: trust locally, set the password, create the database if it is missing.
cat > "$BASE/data/pg_hba.conf" <<'HBA'
local   all             all                                     trust
host    all             all             127.0.0.1/32            trust
host    all             all             ::1/128                 trust
HBA
python3 - "$PORT" "$DB_USER" <<'PY'
import sys

import psycopg

port, user = sys.argv[1:3]
with psycopg.connect(host="127.0.0.1", port=port, user=user, password=None,
                     dbname="postgres", autocommit=True) as conn:
    conn.execute("SELECT pg_reload_conf()")
PY

python3 - "$PORT" "$DB_USER" "$PASS" "$DB" <<'PY'
import sys

import psycopg
from psycopg import sql

port, user, password, db = sys.argv[1:5]
with psycopg.connect(host="127.0.0.1", port=port, user=user, password=None,
                     dbname="postgres", autocommit=True) as conn:
    conn.execute(
        sql.SQL("ALTER ROLE {} WITH PASSWORD {}").format(sql.Identifier(user), sql.Literal(password))
    )
    if not conn.execute("select 1 from pg_database where datname = %s", (db,)).fetchone():
        # A UTF-8 LC_CTYPE is what lets pg_trgm tokenise Chinese: under LC_CTYPE=C every
        # non-ASCII character counts as a word separator, show_trgm() returns no trigrams and
        # the fuzzy similarity branch would silently do nothing.
        try:
            conn.execute(
                sql.SQL(
                    "CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8' "
                    "LC_COLLATE 'C.UTF-8' LC_CTYPE 'C.UTF-8'"
                ).format(sql.Identifier(db))
            )
        except psycopg.Error:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db)))
PY

# Back to SCRAM for every client, then prove the password actually works.
cat > "$BASE/data/pg_hba.conf" <<'HBA'
local   all             all                                     trust
host    all             all             127.0.0.1/32            scram-sha-256
host    all             all             ::1/128                 scram-sha-256
HBA
python3 - "$PORT" "$DB_USER" <<'PY'
import sys

import psycopg

port, user = sys.argv[1:3]
with psycopg.connect(host="127.0.0.1", port=port, user=user, dbname="postgres",
                     autocommit=True) as conn:
    conn.execute("SELECT pg_reload_conf()")
PY

python3 - "$PORT" "$DB_USER" "$PASS" "$DB" <<'PY'
import sys

import psycopg

port, user, password, db = sys.argv[1:5]
with psycopg.connect(host="127.0.0.1", port=port, user=user, password=password, dbname=db) as conn:
    version = conn.execute("select version()").fetchone()[0]
    encoding = conn.execute(
        "select datcollate || ' / ' || datctype from pg_database where datname = current_database()"
    ).fetchone()[0]
    print("postgres:", version)
    print("locale:", encoding)
PY
