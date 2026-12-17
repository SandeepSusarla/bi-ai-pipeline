"""Settings shared by the ingestion scripts, read from environment variables / .env."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

OLIST_DIR = Path(os.getenv("OLIST_DIR", ROOT / "data" / "olist"))
LANDING_DIR = Path(os.getenv("LANDING_DIR", ROOT / "landing"))
SHOP_SCHEMA = os.getenv("SHOP_SCHEMA", "shop")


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
