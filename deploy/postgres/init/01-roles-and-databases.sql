-- Local development setup. Docker runs this once, when the database volume is created.
--
-- Two roles:
--   postgres     owns the tables and runs migrations.
--   wastore_app  is what the API server and worker connect as. It is not a superuser,
--                does not own the tables and cannot bypass row-level security, so the
--                RLS policies always apply to it.
--
-- The passwords here are for local development only. On a server, create the same
-- roles with strong passwords and run the same GRANT and DEFAULT PRIVILEGES statements.

CREATE ROLE wastore_app LOGIN PASSWORD 'wastore_app'
    NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;

-- Separate database for the automated tests.
CREATE DATABASE wastore_test;

\connect wastore
GRANT CONNECT ON DATABASE wastore TO wastore_app;
GRANT USAGE ON SCHEMA public TO wastore_app;
-- Every table the migrations create is readable and writable by the app role.
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO wastore_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO wastore_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT EXECUTE ON FUNCTIONS TO wastore_app;

\connect wastore_test
GRANT CONNECT ON DATABASE wastore_test TO wastore_app;
GRANT USAGE ON SCHEMA public TO wastore_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO wastore_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO wastore_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT EXECUTE ON FUNCTIONS TO wastore_app;
