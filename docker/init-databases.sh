#!/bin/sh
set -eu
# Airflow metadata lives in its own database, with its own user.
psql -v ON_ERROR_STOP=1 -v password="$AIRFLOW_DB_PASSWORD" --username "$POSTGRES_USER" <<'SQL'
CREATE ROLE airflow LOGIN PASSWORD :'password';
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE fraud_test;
REVOKE CONNECT ON DATABASE warehouse, fraud_test FROM PUBLIC;
SQL
