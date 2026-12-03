-- Least-privilege grants for the application role (no DDL, no superuser).
GRANT USAGE ON SCHEMA public TO beartrap_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO beartrap_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO beartrap_app;

-- Tables/sequences added later by the admin role get the same grants automatically.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO beartrap_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO beartrap_app;
