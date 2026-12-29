-- The server's own settings, for a server of OncoSpec's own (compose.yaml), run once by a superuser in template1
-- (docs/DECISIONS.md, D16). The compose init script runs it on a fresh volume; a server made before it runs it as the
-- README says. No psql variables.
-- Connecting to its other databases is withdrawn from every role (the
-- loader is a superuser); every database OncoSpec loads into grants the reader by db/reader.sql.
revoke connect, temporary on database postgres from public;
revoke connect, temporary on database template1 from public;
-- A database made later copies template1's function privileges, not its own: withdraw these there too, so that even a
-- database made by hand gives no role large objects or advisory locks (it still lets every role connect until
-- db/reader.sql runs in it, and the service refuses to serve it until then).
revoke execute on function lo_create(oid), lo_creat(integer), lo_from_bytea(oid, bytea), lo_put(oid, bigint, bytea),
  lowrite(integer, bytea), lo_import(text), lo_import(text, oid) from public;
revoke execute on function pg_advisory_lock(bigint), pg_advisory_lock(integer, integer),
  pg_advisory_lock_shared(bigint), pg_advisory_lock_shared(integer, integer), pg_advisory_xact_lock(bigint),
  pg_advisory_xact_lock(integer, integer), pg_advisory_xact_lock_shared(bigint),
  pg_advisory_xact_lock_shared(integer, integer), pg_try_advisory_lock(bigint), pg_try_advisory_lock(integer, integer),
  pg_try_advisory_lock_shared(bigint), pg_try_advisory_lock_shared(integer, integer),
  pg_try_advisory_xact_lock(bigint), pg_try_advisory_xact_lock(integer, integer),
  pg_try_advisory_xact_lock_shared(bigint), pg_try_advisory_xact_lock_shared(integer, integer) from public;
