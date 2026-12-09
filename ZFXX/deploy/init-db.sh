#!/bin/sh
(
set -eu
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" --set=app_password="$ZFXX_APP_PASSWORD" <<'SQL'
CREATE ROLE zfxx_app LOGIN PASSWORD :'app_password';
GRANT CONNECT ON DATABASE zfxx TO zfxx_app;
GRANT USAGE, CREATE ON SCHEMA public TO zfxx_app;
SQL
)
