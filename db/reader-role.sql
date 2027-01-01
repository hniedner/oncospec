-- The reader role's own settings, set once on the server by a superuser after the role is made (docs/DECISIONS.md,
-- D16). psql variable: :"reader". The compose init script runs it; the tests' fixture runs the same text for each
-- test role; run it too for a role made before these lines.
--
-- Only temp_file_limit (a superuser's setting) and the connection limit (a role attribute) bind a holder of the
-- reader's credentials. temp_file_limit counts per process, and a session may start parallel workers, which the
-- connection limit does not count; the role may raise its own share of them, but not past the server's
-- max_worker_processes (8 by default, shared with the server's other background workers; set only at start): at
-- worst (16 + 8) x 256 MB = 6 GB of temporary files, and 9 GB with the 20 of compose.meaning.yaml. Temporary tables are not counted at all; the
-- reader may make none where db/reader.sql ran. The read-only default guards the service's own sessions and slips,
-- and the service asks for read-only sessions itself (oncospec.service.reads).
alter role :"reader" set default_transaction_read_only = on;
alter role :"reader" set temp_file_limit = '256MB';
alter role :"reader" connection limit 16;
