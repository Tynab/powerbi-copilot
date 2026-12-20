import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import create_engine

from app.config import get_settings
from app.datasources import (
    DataSource,
    DataSourceNotFoundError,
    DataSourceRegistry,
    _connect_args,
    execute_read_query,
    json_safe,
    schema_to_prompt,
    suggested_questions,
)
from app.schemas import DataSourceConnectRequest, SchemaInfo


def request(**overrides) -> DataSourceConnectRequest:
    values = {
        "kind": "mysql",
        "host": " db.example.com ",
        "port": 3306,
        "database": "shop",
        "username": "reader",
        "password": "pw",
        "schema_name": "  ",
        "use_ssl": True,
    }
    values.update(overrides)
    return DataSourceConnectRequest(**values)


def fake_source(source_id: str) -> DataSource:
    return DataSource(
        id=source_id,
        kind="postgresql",
        database="x",
        schema_name=None,
        engine=create_engine("sqlite://"),
        schema=SchemaInfo(dialect="postgresql", database="x", tables=[]),
    )


def test_request_normalises_host_and_blank_schema():
    parsed = request()
    assert parsed.host == "db.example.com"
    assert parsed.schema_name is None


def test_mysql_ssl_is_required_not_just_preferred():
    assert _connect_args(request(use_ssl=True))["ssl"] == {"check_hostname": False}
    assert "ssl" not in _connect_args(request(use_ssl=False))


def test_postgres_ssl_mode():
    assert _connect_args(request(kind="postgresql", use_ssl=True))["sslmode"] == "require"
    assert "sslmode" not in _connect_args(request(kind="postgresql", use_ssl=False))


def test_json_safe_handles_database_types():
    value = json_safe(
        {
            "d": Decimal("1.50"),
            "nan": Decimal("NaN"),
            "f": float("inf"),
            "day": date(2026, 1, 2),
            "ts": datetime(2026, 1, 2, 3, 4, 5),
            "span": timedelta(minutes=2),
            "id": UUID("12345678-1234-5678-1234-567812345678"),
            "raw": b"\x00\x01",
            "items": (1, 2),
        }
    )
    assert value == {
        "d": 1.5,
        "nan": None,
        "f": None,
        "day": "2026-01-02",
        "ts": "2026-01-02T03:04:05",
        "span": 120.0,
        "id": "12345678-1234-5678-1234-567812345678",
        "raw": "AAE=",
        "items": [1, 2],
    }


def test_execute_read_query_caps_rows(sqlite_source: DataSource, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAX_QUERY_ROWS", "2")
    get_settings.cache_clear()
    assert len(execute_read_query(sqlite_source, "SELECT * FROM orders")) == 2


def test_registry_evicts_oldest_when_full(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAX_CONNECTIONS", "2")
    get_settings.cache_clear()
    registry = DataSourceRegistry()
    for source_id in ("a", "b", "c"):
        registry.register(fake_source(source_id))
        time.sleep(0.01)
    assert len(registry) == 2
    with pytest.raises(DataSourceNotFoundError):
        registry.get("a")
    assert registry.get("c").id == "c"


def test_registry_expires_idle_connections(monkeypatch: pytest.MonkeyPatch):
    registry = DataSourceRegistry()
    source = fake_source("old")
    registry.register(source)
    source.last_used -= 3 * 60 * 60  # idle for three hours, TTL is two
    with pytest.raises(DataSourceNotFoundError):
        registry.get("old")
    assert len(registry) == 0


def test_schema_prompt_and_suggestions(sqlite_source: DataSource):
    prompt = schema_to_prompt(sqlite_source.schema)
    assert "Table: orders" in prompt
    assert "customer_id: INTEGER (foreign key to customers.id)" in prompt
    questions = suggested_questions(sqlite_source.schema)
    assert len(questions) == 4 and "customers" in questions[0]
    empty = SchemaInfo(dialect="mysql", database="x", tables=[])
    assert len(suggested_questions(empty)) == 2
