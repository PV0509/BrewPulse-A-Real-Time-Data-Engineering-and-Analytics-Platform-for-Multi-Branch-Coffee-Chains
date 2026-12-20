#!/bin/sh
# Least-privilege roles and logical replication for Debezium.
# Runs once, when the PostgreSQL data volume is first created.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
-- Debezium: may replicate and read, nothing else.
CREATE ROLE debezium WITH LOGIN REPLICATION PASSWORD '${DEBEZIUM_PASSWORD}';
GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO debezium;
GRANT USAGE ON SCHEMA public TO debezium;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO debezium;

-- Batch ETL: read-only.
CREATE ROLE etl_reader WITH LOGIN PASSWORD '${ETL_READER_PASSWORD}';
GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO etl_reader;
GRANT USAGE ON SCHEMA public TO etl_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO etl_reader;

-- Only these tables are streamed. Reference tables that change rarely
-- (employees, customers, recipes) are moved by the batch pipeline instead.
CREATE PUBLICATION brewpulse_pub FOR TABLE
    branches, products, ingredients, orders, order_items, inventory_levels, inventory_movements;

-- Full before-images for orders, so a status change carries the old status.
ALTER TABLE orders REPLICA IDENTITY FULL;
ALTER TABLE inventory_levels REPLICA IDENTITY FULL;
EOSQL

echo "BrewPulse roles and publication ready"
