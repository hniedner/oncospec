#!/usr/bin/env bash
# Drop the databases the tests made and a killed run left behind (`oncospec_test_*`, tests/conftest.py).
# Run it only while no test or mutmut run is in progress: a database in use at that moment is refused (and the script
# fails), but a running test's database between two connections is not in use and would be dropped.
# Usage: CONTAINER_CONNECTION=oncospec-vm scripts/drop_test_databases.sh   (with the server from compose.yaml up)
set -euo pipefail
compose=(podman compose)
command -v podman > /dev/null || compose=(docker compose)
"${compose[@]}" exec -T postgres bash -o errexit -o pipefail -c '
  psql --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --no-align --tuples-only --command="
    select format(\$\$drop database %I;\$\$, datname) from pg_database where datname like \$\$oncospec\_test\_%\$\$
  " | psql --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --variable=ON_ERROR_STOP=1 --echo-all
'
