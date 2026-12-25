-- The reader role's own settings, set once on the server by a superuser after the role is made (docs/DECISIONS.md,
-- D16). psql variable: :"reader". The compose init script runs it; the tests' fixture runs the same text for each
-- test role.
alter role :"reader" set default_transaction_read_only = on;
