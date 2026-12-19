#!/usr/bin/env bash
# Drop every database the tests made and a killed run left behind (`oncospec_test_*`, tests/conftest.py).
# Run it only while no test or mutmut run is in progress: it drops every one, a running test's included.
# Usage: CONTAINER_CONNECTION=oncospec-vm scripts/drop_test_databases.sh   (with the server from compose.yaml up)
set -euo pipefail
compose=(podman compose)
command -v podman > /dev/null || compose=(docker compose)
"${compose[@]}" exec -T postgres sh -c '
  psql --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --no-align --tuples-only --command="
    select format(\$\$drop database %I;\$\$, datname) from pg_database where datname like \$\$oncospec\_test\_%\$\$
  " | psql --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --echo-all
'
