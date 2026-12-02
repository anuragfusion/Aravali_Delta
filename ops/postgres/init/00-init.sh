#!/bin/bash
# Runs once, as the postgres superuser, on first container start.
# Roles are cluster-level; grants and RLS live in migrations 0011 and 0012.
set -euo pipefail

psql -v ON_ERROR_STOP=1 -U postgres <<SQL
CREATE ROLE aravali_owner   LOGIN PASSWORD '${PG_OWNER_PASSWORD}'   NOSUPERUSER NOBYPASSRLS;
CREATE ROLE aravali_api     LOGIN PASSWORD '${PG_API_PASSWORD}'     NOSUPERUSER NOBYPASSRLS;
CREATE ROLE aravali_tenant  LOGIN PASSWORD '${PG_TENANT_PASSWORD}'  NOSUPERUSER NOBYPASSRLS;
CREATE ROLE aravali_global  LOGIN PASSWORD '${PG_GLOBAL_PASSWORD}'  NOSUPERUSER NOBYPASSRLS;
CREATE ROLE aravali_service LOGIN PASSWORD '${PG_SERVICE_PASSWORD}' NOSUPERUSER NOBYPASSRLS;
CREATE ROLE litellm         LOGIN PASSWORD '${LITELLM_DB_PASSWORD}' NOSUPERUSER NOBYPASSRLS;
CREATE DATABASE aravali OWNER aravali_owner;
CREATE DATABASE litellm OWNER litellm;
SQL

psql -v ON_ERROR_STOP=1 -U postgres -d aravali -c "CREATE EXTENSION IF NOT EXISTS vector;"
