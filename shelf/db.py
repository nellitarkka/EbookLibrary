"""Connection handling and a tiny, ordered SQL-file migration runner."""
from __future__ import annotations

from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from . import config


def connect(url: str | None = None, **kw) -> psycopg.Connection:
    return psycopg.connect(url or config.DATABASE_URL, row_factory=dict_row, **kw)


def migrate(conn: psycopg.Connection, migrations_dir: Path = config.MIGRATIONS_DIR) -> list[str]:
    """Apply db/migrations/NNN_*.sql files that have not been applied yet."""
    conn.execute("""CREATE TABLE IF NOT EXISTS public.schema_migration (
                        name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
    applied = {r["name"] for r in conn.execute("SELECT name FROM public.schema_migration")}
    done = []
    for path in sorted(migrations_dir.glob("*.sql")):
        if path.name in applied:
            continue
        with conn.transaction():
            conn.execute(path.read_text())
            conn.execute("INSERT INTO public.schema_migration (name) VALUES (%s)", (path.name,))
        done.append(path.name)
    conn.commit()
    return done
