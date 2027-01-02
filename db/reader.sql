-- The reader's privileges in one database, set once per database by its owner (the loader): the reader may connect,
-- use every schema and read every table the loader creates there from now on, and nothing else (docs/DECISIONS.md,
-- D16). psql variables: :"loader", :"reader" and :"database" (this database). The compose init script runs it for the
-- main database; the tests' fixture runs the same text for each test database; run it in every database OncoSpec
-- loads into, a new one and one made before these lines alike.
--
-- What binds a holder of the reader's credentials is what is revoked here and what only a superuser may change
-- (db/reader-role.sql): a session setting such as default_transaction_read_only is theirs to switch off.
-- Like every PostgreSQL login role, the reader can also always change its own password and its own stored defaults and
-- end its own sessions; no grant withdraws that.
alter default privileges for role :"loader" grant usage on schemas to :"reader";
alter default privileges for role :"loader" grant select on tables to :"reader";
-- Every role (PUBLIC) may by default connect and make temporary tables, which a read-write transaction may fill.
-- Each privilege below is withdrawn from the reader as well, should it have been granted one of its own.
revoke connect, temporary on database :"database" from public;
revoke temporary on database :"database" from :"reader";
grant connect on database :"database" to :"reader";
-- Every role may by default make and write large objects, which take disk without any table privilege.
revoke execute on function lo_create(oid), lo_creat(integer), lo_from_bytea(oid, bytea), lo_put(oid, bigint, bytea),
  lowrite(integer, bytea), lo_import(text), lo_import(text, oid) from public, :"reader";
-- Every role may by default take advisory locks, the load's among them (oncospec.store); the loader keeps its own.
revoke execute on function pg_advisory_lock(bigint), pg_advisory_lock(integer, integer),
  pg_advisory_lock_shared(bigint), pg_advisory_lock_shared(integer, integer), pg_advisory_xact_lock(bigint),
  pg_advisory_xact_lock(integer, integer), pg_advisory_xact_lock_shared(bigint),
  pg_advisory_xact_lock_shared(integer, integer), pg_try_advisory_lock(bigint), pg_try_advisory_lock(integer, integer),
  pg_try_advisory_lock_shared(bigint), pg_try_advisory_lock_shared(integer, integer),
  pg_try_advisory_xact_lock(bigint), pg_try_advisory_xact_lock(integer, integer),
  pg_try_advisory_xact_lock_shared(bigint), pg_try_advisory_xact_lock_shared(integer, integer) from public,
  :"reader";
grant execute on function pg_advisory_xact_lock(bigint) to :"loader";
