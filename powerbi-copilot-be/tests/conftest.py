import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text

from app.config import get_settings
from app.datasources import DataSource, introspect_schema, registry


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test without a real OpenAI key and with default limits."""
    for name in (
        "OPENAI_API_KEY",
        "APP_API_KEY",
        "ALLOWED_DB_HOSTS",
        "BLOCK_PRIVATE_DB_HOSTS",
        "MAX_QUERY_ROWS",
        "MAX_CELL_CHARS",
        "MAX_RESULT_BYTES",
        "QUERY_TIMEOUT_SECONDS",
        "LLM_SEND_ROWS",
        "MAX_CONCURRENT_LLM_REQUESTS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    registry.clear()


def _date_trunc(unit: str, value: str | None) -> str | None:
    if value is None:
        return None
    text_value = str(value)
    if unit.lower() == "month":
        return text_value[:7] + "-01"
    if unit.lower() == "year":
        return text_value[:4] + "-01-01"
    return text_value[:10]


@pytest.fixture
def sqlite_source(tmp_path: Path) -> Iterator[DataSource]:
    """A small sales database in SQLite that behaves like a PostgreSQL source.

    The heuristic and model-generated SQL is rendered in the PostgreSQL dialect;
    SQLite understands the subset used here once DATE_TRUNC is registered.
    """
    engine = create_engine(f"sqlite:///{tmp_path / 'sales.db'}")

    @event.listens_for(engine, "connect")
    def _register_functions(dbapi_connection: sqlite3.Connection, _record) -> None:
        dbapi_connection.create_function("DATE_TRUNC", 2, _date_trunc)

    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE customers (id INTEGER PRIMARY KEY, name VARCHAR(80) NOT NULL)"))
        connection.execute(
            text(
                "CREATE TABLE orders ("
                " id INTEGER PRIMARY KEY,"
                " customer_id INTEGER REFERENCES customers(id),"
                " region VARCHAR(40),"
                " amount NUMERIC(12, 2),"
                " created_at DATE)"
            )
        )
        connection.execute(
            text("INSERT INTO customers (id, name) VALUES (1, 'An'), (2, 'Binh'), (3, 'Chi')")
        )
        rows = [
            (1, 1, "North", 120.5, "2026-01-05"),
            (2, 2, "South", 80, "2026-01-20"),
            (3, 3, "North", 200, "2026-02-11"),
            (4, 1, "Central", 50.25, "2026-03-02"),
            (5, 2, "South", 75, "2026-03-28"),
        ]
        for row in rows:
            connection.execute(
                text(
                    "INSERT INTO orders (id, customer_id, region, amount, created_at)"
                    " VALUES (:id, :customer_id, :region, :amount, :created_at)"
                ),
                dict(zip(("id", "customer_id", "region", "amount", "created_at"), row, strict=True)),
            )

    schema = introspect_schema(engine=engine, dialect="postgresql", database="sales", schema_name=None)
    source = DataSource(
        id="sqlite-test-source",
        kind="postgresql",
        database="sales",
        schema_name=None,
        engine=engine,
        schema=schema,
    )
    registry.register(source)
    yield source
    registry.remove(source.id)
    engine.dispose()
