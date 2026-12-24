"""Small adapter for the parameterized SQL shared with SQLite."""

import logging
import os
import time
from contextlib import contextmanager
from threading import Lock

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_lock = Lock()
_pool = None
log = logging.getLogger(__name__)


def pool(url):
    global _pool
    with _lock:
        if _pool is None:
            _pool = ConnectionPool(
                url,
                min_size=0,
                max_size=4,
                max_idle=60,
                timeout=10,
                open=True,
                check=ConnectionPool.check_connection,
                kwargs=dict(
                    row_factory=dict_row, prepare_threshold=None, connect_timeout=6
                ),
            )
        return _pool


def shutdown():
    global _pool
    with _lock:
        if _pool is not None:
            _pool.close()
            _pool = None


@contextmanager
def transaction(url, write):
    start = time.monotonic()
    # Never retry a transaction whose commit outcome is uncertain.
    source = (
        pool(url).connection()
        if os.getenv("TWIGGY_POOL") == "1"
        else psycopg.connect(
            url, row_factory=dict_row, prepare_threshold=None, connect_timeout=10
        )
    )
    with source as conn:
        acquired = time.monotonic()
        db = Database(conn, write)
        yield db
    end = time.monotonic()
    if end - start > 0.5:
        log.warning(
            "Slow database transaction acquire_ms=%.0f sql_ms=%.0f total_ms=%.0f queries=%d",
            (acquired - start) * 1000,
            db.sql_time * 1000,
            (end - start) * 1000,
            db.count,
        )


class Database:
    def __init__(self, conn, write):
        self.conn = conn
        self.write = write
        self.sql_time = 0
        self.count = 0

    def execute(self, sql, params=()):
        if self.write and sql.startswith("SELECT * FROM users WHERE id="):
            sql += " FOR UPDATE"
        if self.write and sql.startswith("SELECT * FROM orders WHERE owner="):
            sql += " FOR UPDATE"
        start = time.monotonic()
        self.count += 1
        try:
            return self.conn.execute(sql.replace("?", "%s"), params)
        finally:
            self.sql_time += time.monotonic() - start

    def executescript(self, script):
        self.conn.execute("SELECT pg_advisory_xact_lock(45731009)")
        for statement in script.split(";"):
            if statement.strip() and not statement.strip().startswith("PRAGMA"):
                self.conn.execute(statement.replace(" REAL", " DOUBLE PRECISION"))
