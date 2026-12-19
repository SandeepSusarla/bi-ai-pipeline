"""Settings shared by the ingestion scripts, read from environment variables / .env."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
# dlt reads its settings from environment variables. This one stops its anonymous usage reports.
os.environ.setdefault("RUNTIME__DLTHUB_TELEMETRY", "false")

OLIST_DIR = Path(os.getenv("OLIST_DIR", ROOT / "data" / "olist"))
LANDING_DIR = Path(os.getenv("LANDING_DIR", ROOT / "landing"))
SHOP_SCHEMA = os.getenv("SHOP_SCHEMA", "shop")
AWS_REGION = os.getenv("AWS_REGION", "us-east-2")


def require_env(name: str) -> str:
    """Return a setting that has no sensible default, or stop with a clear message."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"{name} is not set. Add it to .env (see .env.example).")
    return value


def snowflake_params() -> dict[str, str | bool]:
    """Keyword arguments for snowflake.connector.connect(): key-pair sign-in, no password."""
    params = {
        "account": require_env("SNOWFLAKE_ACCOUNT"),
        "user": require_env("SNOWFLAKE_USER"),
        "role": require_env("SNOWFLAKE_ROLE"),
        "warehouse": require_env("SNOWFLAKE_WAREHOUSE"),
        "authenticator": "SNOWFLAKE_JWT",
        "private_key_file": require_env("SNOWFLAKE_PRIVATE_KEY_PATH"),
        # Always log out when the connection closes. We run no async queries to keep alive.
        "enable_server_session_keep_alive_auto_detection": False,
    }
    passphrase = os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE")
    if passphrase:
        params["private_key_file_pwd"] = passphrase
    return params


def dlt_snowflake():
    """The dlt destination for database RAW, built from the same settings as snowflake_params().

    The credentials stay in memory, so there is no .dlt/secrets.toml to protect.
    """
    import dlt  # imported here because it is slow, and most scripts don't need it

    params = snowflake_params()
    return dlt.destinations.snowflake(
        credentials={
            "database": "RAW",
            "host": params["account"],  # dlt calls the account identifier "host"
            "username": params["user"],
            "role": params["role"],
            "warehouse": params["warehouse"],
            "authenticator": params["authenticator"],
            "private_key_path": params["private_key_file"],
            "private_key_passphrase": params.get("private_key_file_pwd"),
        },
        # Where merge batches wait. Without a %s, every pipeline shares this one schema.
        staging_dataset_name_layout="shop_staging",
    )


def postgres_conninfo() -> str:
    """Build a libpq connection string from POSTGRES_* variables (same ones docker-compose uses)."""
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError(
            "POSTGRES_PASSWORD is not set. Copy .env.example to .env and fill it in."
        )
    return make_conninfo(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.getenv("POSTGRES_DB", "olist"),
        user=os.getenv("POSTGRES_USER", "olist"),
        password=password,
    )


def connect(schema: str = SHOP_SCHEMA) -> psycopg.Connection:
    """Open a connection whose search_path points at `schema`, creating the schema if needed."""
    conn = psycopg.connect(postgres_conninfo())
    with conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
    conn.commit()
    return conn
