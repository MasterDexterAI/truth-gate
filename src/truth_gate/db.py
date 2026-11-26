"""Postgres connection pool with pgvector registered on every connection."""

from psycopg import Connection
from psycopg_pool import ConnectionPool
from pgvector.psycopg import register_vector


def _configure(conn: Connection) -> None:
    # Without this, passing a list as a vector fails with "can't adapt type 'list'".
    register_vector(conn)


def make_pool(database_url: str, min_size: int = 1, max_size: int = 10) -> ConnectionPool:
    return ConnectionPool(
        database_url,
        min_size=min_size,
        max_size=max_size,
        configure=_configure,
        open=True,
    )


def connect(database_url: str) -> Connection:
    """Single connection for scripts."""
    conn = Connection.connect(database_url)
    register_vector(conn)
    return conn
