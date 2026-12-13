#!/bin/sh
# Stop the QA cluster and confirm no postmaster survives.
set -eu
cd "$(dirname "$0")/.."
BASE=${PG_BASE:-.pgdata-2842}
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
"$PG_BIN/pg_ctl" -D "$BASE/data" -m fast stop >/dev/null 2>&1 || true
if [ -f "$BASE/data/postmaster.pid" ]; then
  echo "postgres: postmaster.pid still present" >&2
  exit 1
fi
echo "postgres: stopped"
