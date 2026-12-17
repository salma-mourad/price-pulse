"""Connexion à la base de données.

PostgreSQL est la base du projet. SQLite (fichier ou mémoire) sert uniquement aux
tests automatiques, pour pouvoir tester le chargement sans serveur. Les noms de
tables sont écrits « schema.table » ; avec SQLite ils deviennent « schema_table ».
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable, Iterator, Optional, Sequence

from pricepulse import config

SCHEMAS = ("raw", "core", "analytics", "etl")
_TABLE = re.compile(r"\b(raw|core|analytics|etl)\.([a-z_]+)\b")


class Database:
    def __init__(self, url: str = config.DB_URL):
        self.url = url
        self.dialect = "sqlite" if url.startswith("sqlite") else "postgres"
        self._conn = None

    # ------------------------------------------------------------------ connexion
    def connect(self) -> "Database":
        if self.dialect == "sqlite":
            path = self.url.split("sqlite:///", 1)[-1] if "sqlite:///" in self.url else ":memory:"
            self._conn = sqlite3.connect(path or ":memory:")
            self._conn.execute("PRAGMA foreign_keys = ON")
        else:
            import psycopg

            ensure_postgres_database(self.url)
            self._conn = psycopg.connect(self.url)
        return self

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "Database":
        return self.connect() if self._conn is None else self

    def __exit__(self, *exc) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator["Database"]:
        try:
            yield self
        except Exception:
            self._conn.rollback()
            raise
        else:
            self._conn.commit()

    # ------------------------------------------------------------------ requêtes
    def sql(self, statement: str) -> str:
        """Adapte une requête écrite pour PostgreSQL au dialecte courant."""
        if self.dialect == "postgres":
            return statement
        statement = _TABLE.sub(lambda m: f"{m.group(1)}_{m.group(2)}", statement)
        return statement.replace("%s", "?")

    def execute(self, statement: str, params: Sequence[Any] = ()) -> None:
        cursor = self._conn.cursor()
        cursor.execute(self.sql(statement), self._adapt(params))
        cursor.close()

    def executemany(self, statement: str, rows: Iterable[Sequence[Any]]) -> None:
        rows = [self._adapt(r) for r in rows]
        if not rows:
            return
        cursor = self._conn.cursor()
        cursor.executemany(self.sql(statement), rows)
        cursor.close()

    def query(self, statement: str, params: Sequence[Any] = ()) -> list[tuple]:
        cursor = self._conn.cursor()
        cursor.execute(self.sql(statement), self._adapt(params))
        rows = cursor.fetchall()
        cursor.close()
        return rows

    def query_df(self, statement: str):
        import pandas as pd

        cursor = self._conn.cursor()
        cursor.execute(self.sql(statement))
        columns = [d[0] for d in cursor.description]
        rows = cursor.fetchall()
        cursor.close()
        return pd.DataFrame(rows, columns=columns)

    def run_script(self, script: str) -> None:
        if self.dialect == "sqlite":
            self._conn.executescript(script)
        else:
            cursor = self._conn.cursor()
            cursor.execute(script)
            cursor.close()

    def json_param(self, value: Any) -> Any:
        if self.dialect == "postgres":
            from psycopg.types.json import Jsonb

            return Jsonb(value)
        return json.dumps(value, ensure_ascii=False, default=str)

    def _adapt(self, params: Sequence[Any]):
        if self.dialect == "postgres":
            # sans paramètre, psycopg ne doit pas interpréter les « % » du texte SQL (ex. « 50 % » en commentaire)
            return tuple(params) if params else None
        adapted = []
        for value in params:
            if isinstance(value, datetime):
                value = value.isoformat()
            elif hasattr(value, "item") and not isinstance(value, (str, bytes)):  # types numpy
                value = value.item()
            adapted.append(value)
        return tuple(adapted)


def ensure_postgres_database(url: str) -> bool:
    """Crée la base PricePulse si elle n'existe pas. Ne modifie aucune autre base."""
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    params = conninfo_to_dict(url)
    dbname: Optional[str] = params.get("dbname")
    if not dbname:
        return False
    admin = make_conninfo(url, dbname="postgres")
    with psycopg.connect(admin, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
            return True
    return False
