"""Shared settings and connection helpers for every BrewPulse Python service."""

import logging
import os
import time

BUSINESS_TZ = "Asia/Phnom_Penh"


def env(name, default=None, required=False):
    value = os.getenv(name, default)
    if required and (value is None or value == ""):
        raise RuntimeError(f"Environment variable {name} is required")
    return value


def setup_logging(service):
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format=f"%(asctime)s %(levelname)s [{service}] %(message)s",
        force=True,  # imported modules set their own name first; the program that runs has the last word
    )
    return logging.getLogger(service)


def pg_dsn(user_var="POSTGRES_USER", password_var="POSTGRES_PASSWORD"):
    return (
        f"host={env('POSTGRES_HOST', 'postgres')} port={env('POSTGRES_PORT', '5432')} "
        f"dbname={env('POSTGRES_DB', 'brewpulse_oltp')} "
        f"user={env(user_var, required=True)} password={env(password_var, required=True)}"
    )


def clickhouse_client(retries=30, delay=2.0, username=None, password=None):
    """Connect to ClickHouse, waiting for it to come up. Defaults to the pipeline's own user."""
    import clickhouse_connect

    last = None
    for _ in range(retries):
        try:
            client = clickhouse_connect.get_client(
                host=env("CLICKHOUSE_HOST", "clickhouse"),
                port=int(env("CLICKHOUSE_PORT", "8123")),
                username=username or env("CLICKHOUSE_USER", "brewpulse"),
                password=password or env("CLICKHOUSE_PASSWORD", required=True),
                database=env("CLICKHOUSE_DATABASE", "brewpulse_dw"),
                connect_timeout=10,
                send_receive_timeout=120,
                # One client is shared by a web worker's requests; per-session locks would serialise them.
                autogenerate_session_id=False,
            )
            client.command("SELECT 1")
            return client
        except Exception as exc:  # noqa: BLE001 - retry anything while starting up
            last = exc
            time.sleep(delay)
    raise RuntimeError(f"ClickHouse not reachable: {last}")


def pg_connect(dsn, retries=30, delay=2.0, autocommit=False):
    import psycopg

    last = None
    for _ in range(retries):
        try:
            return psycopg.connect(dsn, autocommit=autocommit)
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(delay)
    raise RuntimeError(f"PostgreSQL not reachable: {last}")
