"""Small adapter for the parameterized SQL shared with SQLite."""

import psycopg
from psycopg.rows import dict_row


class Database:
    def __init__(self, url, write):
        self.conn = psycopg.connect(
            url, row_factory=dict_row, prepare_threshold=None, connect_timeout=10
        )
        self.write = write

    def execute(self, sql, params=()):
        if self.write and sql.startswith("SELECT * FROM users WHERE id="):
            sql += " FOR UPDATE"
        if self.write and sql.startswith("SELECT * FROM orders WHERE owner="):
            sql += " FOR UPDATE"
        return self.conn.execute(sql.replace("?", "%s"), params)

    def executescript(self, script):
        self.conn.execute("SELECT pg_advisory_xact_lock(45731009)")
        for statement in script.split(";"):
            if statement.strip() and not statement.strip().startswith("PRAGMA"):
                self.conn.execute(statement.replace(" REAL", " DOUBLE PRECISION"))
