"""Checks against real PostgreSQL / MySQL servers.

Skipped unless POSTGRES_TEST_URL and/or MYSQL_TEST_URL point to an admin
account on a throwaway server (CI starts both as service containers), e.g.
postgresql://postgres:postgres@localhost:5432/postgres
mysql://root:root@localhost:3306/copilot_test
"""

import os
import uuid
from urllib.parse import urlparse

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.copilot import heuristic_dashboard
from app.datasources import DataSource, execute_read_query, registry
from app.schemas import DataSourceConnectRequest
from app.sql_guard import validate_and_limit_sql

pytestmark = pytest.mark.integration

POSTGRES_URL = os.getenv("POSTGRES_TEST_URL")
MYSQL_URL = os.getenv("MYSQL_TEST_URL")


def _connect(kind: str, url: str, schema_name: str | None = None) -> DataSource:
    parts = urlparse(url)
    return registry.add(
        DataSourceConnectRequest(
            kind=kind,
            host=parts.hostname or "localhost",
            port=parts.port or (5432 if kind == "postgresql" else 3306),
            database=parts.path.lstrip("/"),
            username=parts.username or "",
            password=parts.password or "",
            schema_name=schema_name,
            use_ssl=False,
        )
    )


SEED_ROWS = [
    ("North", 120.5, "2026-01-05"),
    ("South", 80, "2026-01-20"),
    ("North", 200, "2026-02-11"),
    ("Central", 50.25, "2026-03-02"),
]


@pytest.fixture
def short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUERY_TIMEOUT_SECONDS", "1")
    get_settings.cache_clear()


# --- PostgreSQL ---------------------------------------------------------------


@pytest.fixture
def postgres_schema():
    if not POSTGRES_URL:
        pytest.skip("POSTGRES_TEST_URL not set")
    schema = f"it_{uuid.uuid4().hex[:8]}"
    admin = create_engine(POSTGRES_URL.replace("postgresql://", "postgresql+psycopg://", 1))
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(
            text(
                f'CREATE TABLE "{schema}"."Orders" (id SERIAL PRIMARY KEY, region VARCHAR(40),'
                " amount NUMERIC(12, 2), created_at DATE)"
            )
        )
        for region, amount, created in SEED_ROWS:
            connection.execute(
                text(f'INSERT INTO "{schema}"."Orders" (region, amount, created_at) VALUES (:r, :a, :c)'),
                {"r": region, "a": amount, "c": created},
            )
    yield schema
    with admin.begin() as connection:
        connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    admin.dispose()


def test_postgres_heuristic_dashboard_in_named_schema(postgres_schema: str):
    source = _connect("postgresql", POSTGRES_URL, schema_name=postgres_schema)
    assert [table.name for table in source.schema.tables] == ["Orders"]
    response = heuristic_dashboard(source)
    assert response.warnings == []
    by_title = {widget.title: widget for widget in response.widgets}
    assert by_title["Rows in Orders"].data == [{"value": 4}]
    assert len(by_title["amount by month"].data) == 3


def test_postgres_session_is_read_only(postgres_schema: str):
    source = _connect("postgresql", POSTGRES_URL, schema_name=postgres_schema)
    insert = 'INSERT INTO "Orders" (region, amount) VALUES (\'x\', 1)'
    # The query path streams through a server-side cursor, which cannot hold an INSERT at all.
    with pytest.raises(SQLAlchemyError):
        execute_read_query(source, insert)
    # And a plain statement on the same pooled session is refused as read-only.
    with source.engine.connect() as connection, pytest.raises(SQLAlchemyError, match="read-only"):
        connection.exec_driver_sql(insert)
    rows = execute_read_query(source, 'SELECT COUNT(*) AS n FROM "Orders"')
    assert rows == [{"n": 4}]


def test_postgres_statement_timeout(postgres_schema: str, short_timeout: None):
    source = _connect("postgresql", POSTGRES_URL, schema_name=postgres_schema)
    with pytest.raises(SQLAlchemyError, match="statement timeout"):
        execute_read_query(source, "SELECT pg_sleep(3)")


def test_postgres_guarded_query_runs(postgres_schema: str):
    source = _connect("postgresql", POSTGRES_URL, schema_name=postgres_schema)
    sql = validate_and_limit_sql(
        f'SELECT region, SUM(amount) AS total FROM "{postgres_schema}"."Orders" GROUP BY region ORDER BY total DESC',
        source.schema,
        "postgresql",
    )
    rows = execute_read_query(source, sql)
    assert rows[0] == {"region": "North", "total": 320.5}


# --- MySQL --------------------------------------------------------------------


@pytest.fixture
def mysql_table():
    if not MYSQL_URL:
        pytest.skip("MYSQL_TEST_URL not set")
    table = f"orders_{uuid.uuid4().hex[:8]}"
    admin = create_engine(MYSQL_URL.replace("mysql://", "mysql+pymysql://", 1))
    with admin.begin() as connection:
        connection.execute(
            text(
                f"CREATE TABLE `{table}` (id INT AUTO_INCREMENT PRIMARY KEY, region VARCHAR(40),"
                " amount DECIMAL(12, 2), created_at DATE)"
            )
        )
        for region, amount, created in SEED_ROWS:
            connection.execute(
                text(f"INSERT INTO `{table}` (region, amount, created_at) VALUES (:r, :a, :c)"),
                {"r": region, "a": amount, "c": created},
            )
    yield table
    with admin.begin() as connection:
        connection.execute(text(f"DROP TABLE `{table}`"))
    admin.dispose()


def test_mysql_heuristic_dashboard(mysql_table: str):
    source = _connect("mysql", MYSQL_URL)
    assert mysql_table in [table.name for table in source.schema.tables]
    response = heuristic_dashboard(source)
    # Other test tables may exist; the dashboard must still run cleanly.
    assert response.warnings == []
    assert response.widgets


def test_mysql_monthly_bucket_round_trips(mysql_table: str):
    source = _connect("mysql", MYSQL_URL)
    sql = validate_and_limit_sql(
        f"SELECT DATE_FORMAT(`created_at`, '%Y-%m-01') AS period, SUM(`amount`) AS total "
        f"FROM `{mysql_table}` GROUP BY DATE_FORMAT(`created_at`, '%Y-%m-01') ORDER BY period",
        source.schema,
        "mysql",
    )
    assert "%Y-%m-01" in sql
    rows = execute_read_query(source, sql)
    assert [row["period"] for row in rows] == ["2026-01-01", "2026-02-01", "2026-03-01"]


def test_mysql_session_is_read_only(mysql_table: str):
    source = _connect("mysql", MYSQL_URL)
    with pytest.raises(SQLAlchemyError, match="(?i)read.only"):
        execute_read_query(source, f"INSERT INTO `{mysql_table}` (region, amount) VALUES ('x', 1)")


def test_mysql_statement_timeout_is_set(mysql_table: str, short_timeout: None):
    source = _connect("mysql", MYSQL_URL)
    with source.engine.connect() as connection:
        value = connection.execute(text("SELECT @@SESSION.max_execution_time")).scalar()
    assert int(value) == 1000


def test_mysql_accepts_schema_equal_to_database(mysql_table: str):
    database = urlparse(MYSQL_URL).path.lstrip("/")
    source = _connect("mysql", MYSQL_URL, schema_name=database)
    assert source.schema_name is None
    assert mysql_table in [table.name for table in source.schema.tables]


def test_postgres_streaming_respects_cell_limit(postgres_schema: str, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAX_CELL_CHARS", "20")
    get_settings.cache_clear()
    source = _connect("postgresql", POSTGRES_URL, schema_name=postgres_schema)
    rows = execute_read_query(source, "SELECT repeat('x', 5000) AS big, ':not_a_param' AS c")
    assert rows == [{"big": "x" * 20 + "…", "c": ":not_a_param"}]
