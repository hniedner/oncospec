-- The reader role's own settings, set once on the server by a superuser after the role is made (docs/DECISIONS.md,
-- D16). psql variable: :"reader". The compose init script runs it; the tests' fixture runs the same text for each
-- test role; run it too for a role made before these lines.
--
-- Only temp_file_limit (a superuser's setting) and the connection limit (a role attribute) bind a holder of the
-- reader's credentials: at worst 16 connections of 256 MB of temporary files each. The read-only default guards the
-- service's own sessions and slips, and the service asks for read-only sessions itself (oncospec.service.reads).
alter role :"reader" set default_transaction_read_only = on;
alter role :"reader" set temp_file_limit = '256MB';
alter role :"reader" connection limit 16;
