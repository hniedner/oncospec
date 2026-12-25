#!/usr/bin/env bash
# Run once by the postgres image on a fresh volume (/docker-entrypoint-initdb.d): the service's login role, read-only
# by default and by privilege (docs/DECISIONS.md, D16). Its name and password come from .env through compose.yaml.
set -euo pipefail
psql --variable=ON_ERROR_STOP=1 --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" \
  --set=loader="$POSTGRES_USER" --set=reader="$ONCOSPEC_READER_USER" --set=password="$ONCOSPEC_READER_PASSWORD" \
  --set=database="$POSTGRES_DB" <<'SQL'
create role :"reader" login password :'password';
\i /oncospec/reader-role.sql
\i /oncospec/reader.sql
-- This server is OncoSpec's own (compose.yaml): connecting to its other databases is withdrawn from every role (the
-- loader is a superuser); every database OncoSpec loads into grants the reader by db/reader.sql.
revoke connect, temporary on database postgres from public;
revoke connect, temporary on database template1 from public;
SQL
