#!/bin/bash
# Runs once, when the data volume is empty. One Postgres instance, three databases (plan.md §2),
# each owned by its own role so a bug in one service cannot touch another's tables.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
CREATE ROLE airflow LOGIN PASSWORD '${AIRFLOW_DB_PASSWORD}';
CREATE ROLE mlflow  LOGIN PASSWORD '${MLFLOW_DB_PASSWORD}';
CREATE ROLE serving LOGIN PASSWORD '${SERVING_DB_PASSWORD}';
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE mlflow  OWNER mlflow;
CREATE DATABASE serving OWNER serving;
SQL

# PostGIS is only needed by the serving database (geo queries). Needs the superuser.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname serving \
  -c "CREATE EXTENSION IF NOT EXISTS postgis;"
