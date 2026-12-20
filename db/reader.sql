-- The reader's privileges in one database, set once per database by its owner (the loader): the reader may use every
-- schema and read every table the loader creates there from now on, and nothing else (docs/DECISIONS.md, D16).
-- psql variables: :"loader" and :"reader". The compose init script runs it for the main database; the tests' fixture
-- runs the same text for each test database.
alter default privileges for role :"loader" grant usage on schemas to :"reader";
alter default privileges for role :"loader" grant select on tables to :"reader";
