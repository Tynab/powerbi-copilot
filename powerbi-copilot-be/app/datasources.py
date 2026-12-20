import base64
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import URL, create_engine, event, inspect, text
from sqlalchemy.engine import Engine

from .config import get_settings
from .schemas import (
    ColumnInfo,
    DatabaseKind,
    DataSourceConnectRequest,
    DataSourceSummary,
    SchemaInfo,
    TableInfo,
)


class DataSourceNotFoundError(LookupError):
    """Raised when a connection id is unknown or has expired."""


class DataSourceNotAllowedError(ValueError):
    """Raised when a host is not on the ALLOWED_DB_HOSTS list."""


@dataclass
class DataSource:
    id: str
    kind: DatabaseKind
    database: str
    schema_name: str | None
    engine: Engine
    schema: SchemaInfo
    last_used: float = field(default_factory=time.monotonic)


class DataSourceRegistry:
    """In-memory store of live connections.

    Credentials never leave the backend process. Idle connections expire after
    CONNECTION_TTL_MINUTES and the oldest one is dropped when MAX_CONNECTIONS
    is reached, so engines and their pools do not pile up.
    """

    def __init__(self) -> None:
        self._items: dict[str, DataSource] = {}
        self._lock = threading.Lock()

    def add(self, request: DataSourceConnectRequest) -> DataSource:
        _check_host_allowed(request.host)
        engine = create_engine(
            _build_url(request),
            pool_size=2,
            max_overflow=2,
            pool_pre_ping=True,
            pool_recycle=900,
            connect_args=_connect_args(request),
        )
        configure_read_only_session(engine, request.kind, request.schema_name)
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            schema = introspect_schema(
                engine=engine,
                dialect=request.kind,
                database=request.database,
                schema_name=request.schema_name,
            )
        except Exception:
            engine.dispose()
            raise

        source = DataSource(
            id=str(uuid4()),
            kind=request.kind,
            database=request.database,
            schema_name=request.schema_name,
            engine=engine,
            schema=schema,
        )
        self.register(source)
        return source

    def register(self, source: DataSource) -> None:
        settings = get_settings()
        evicted: list[DataSource] = []
        with self._lock:
            evicted.extend(self._expire_locked())
            while len(self._items) >= max(settings.max_connections, 1):
                oldest_id = min(self._items, key=lambda key: self._items[key].last_used)
                evicted.append(self._items.pop(oldest_id))
            self._items[source.id] = source
        for item in evicted:
            item.engine.dispose()

    def get(self, connection_id: str) -> DataSource:
        with self._lock:
            evicted = self._expire_locked()
            source = self._items.get(connection_id)
            if source is not None:
                source.last_used = time.monotonic()
        for item in evicted:
            item.engine.dispose()
        if source is None:
            raise DataSourceNotFoundError("Unknown or expired data source connection. Please connect again.")
        return source

    def remove(self, connection_id: str) -> bool:
        with self._lock:
            source = self._items.pop(connection_id, None)
        if source is None:
            return False
        source.engine.dispose()
        return True

    def summary(self, connection_id: str) -> DataSourceSummary:
        item = self.get(connection_id)
        return DataSourceSummary(
            connection_id=item.id,
            kind=item.kind,
            database=item.database,
            schema_name=item.schema_name,
            table_count=len(item.schema.tables),
        )

    def clear(self) -> None:
        with self._lock:
            items = list(self._items.values())
            self._items.clear()
        for item in items:
            item.engine.dispose()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def _expire_locked(self) -> list[DataSource]:
        ttl_seconds = get_settings().connection_ttl_minutes * 60
        if ttl_seconds <= 0:
            return []
        now = time.monotonic()
        expired = [key for key, item in self._items.items() if now - item.last_used > ttl_seconds]
        return [self._items.pop(key) for key in expired]


registry = DataSourceRegistry()


def _check_host_allowed(host: str) -> None:
    allowed = [item.lower() for item in get_settings().allowed_db_hosts]
    if allowed and host.strip().lower() not in allowed:
        raise DataSourceNotAllowedError(f"Host {host!r} is not in ALLOWED_DB_HOSTS")


def _build_url(request: DataSourceConnectRequest) -> URL:
    driver = "postgresql+psycopg" if request.kind == "postgresql" else "mysql+pymysql"
    return URL.create(
        drivername=driver,
        username=request.username,
        password=request.password.get_secret_value(),
        host=request.host.strip(),
        port=request.port,
        database=request.database,
    )


def _connect_args(request: DataSourceConnectRequest) -> dict:
    timeout = get_settings().query_timeout_seconds
    if request.kind == "postgresql":
        args: dict[str, Any] = {"connect_timeout": timeout, "application_name": "powerbi-copilot"}
        if request.use_ssl:
            args["sslmode"] = "require"
        return args
    args = {
        "connect_timeout": timeout,
        "read_timeout": timeout + 5,
        "write_timeout": timeout + 5,
        "charset": "utf8mb4",
    }
    if request.use_ssl:
        # A non-empty dict makes PyMySQL *require* TLS. An empty dict only
        # "prefers" it and silently falls back to plaintext.
        args["ssl"] = {"check_hostname": False}
    return args


def configure_read_only_session(engine: Engine, kind: DatabaseKind, schema_name: str | None) -> None:
    """Make every pooled connection read-only with a statement timeout.

    This is a second line of defence behind the SQL guard: even if a write
    slipped through validation, the database refuses it.
    """
    timeout_ms = get_settings().query_timeout_seconds * 1000

    @event.listens_for(engine, "connect", insert=True)
    def _on_connect(dbapi_connection, _connection_record) -> None:  # pragma: no cover - needs a live DB
        if kind == "postgresql":
            _setup_postgres(dbapi_connection, timeout_ms, schema_name)
        else:
            _setup_mysql(dbapi_connection, timeout_ms)


def _setup_postgres(dbapi_connection, timeout_ms: int, schema_name: str | None) -> None:
    from psycopg import sql

    previous = dbapi_connection.autocommit
    dbapi_connection.autocommit = True
    try:
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            cursor.execute(sql.SQL("SET statement_timeout = {}").format(sql.Literal(int(timeout_ms))))
            if schema_name:
                cursor.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema_name)))
    finally:
        dbapi_connection.autocommit = previous


def _setup_mysql(dbapi_connection, timeout_ms: int) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SET SESSION TRANSACTION READ ONLY")
        try:
            cursor.execute("SET SESSION max_execution_time = %s", (int(timeout_ms),))
        except Exception:
            # MariaDB uses max_statement_time (in seconds) instead.
            cursor.execute("SET SESSION max_statement_time = %s", (timeout_ms / 1000,))
    finally:
        cursor.close()


def introspect_schema(
    engine: Engine,
    dialect: DatabaseKind,
    database: str,
    schema_name: str | None,
) -> SchemaInfo:
    inspector = inspect(engine)
    limit = get_settings().max_schema_tables
    table_names = list(inspector.get_table_names(schema=schema_name))
    try:
        view_names = list(inspector.get_view_names(schema=schema_name))
    except NotImplementedError:
        view_names = []
    names = sorted(table_names)[:limit]
    remaining = max(limit - len(names), 0)
    views = set(sorted(view_names)[:remaining])
    tables: list[TableInfo] = []

    for table_name in [*names, *sorted(views)]:
        is_view = table_name in views
        pk_columns: set[str] = set()
        foreign_keys: dict[str, str] = {}
        if not is_view:
            pk_columns = set(inspector.get_pk_constraint(table_name, schema=schema_name).get("constrained_columns") or [])
            for fk in inspector.get_foreign_keys(table_name, schema=schema_name):
                referred_table = fk.get("referred_table")
                referred_columns = fk.get("referred_columns") or []
                for column in fk.get("constrained_columns") or []:
                    if referred_table and referred_columns:
                        foreign_keys[column] = f"{referred_table}.{referred_columns[0]}"

        columns = [
            ColumnInfo(
                name=column["name"],
                type=str(column["type"]),
                nullable=bool(column.get("nullable", True)),
                primary_key=column["name"] in pk_columns,
                foreign_key=foreign_keys.get(column["name"]),
            )
            for column in inspector.get_columns(table_name, schema=schema_name)
        ]
        tables.append(TableInfo(name=table_name, columns=columns))

    return SchemaInfo(dialect=dialect, database=database, schema_name=schema_name, tables=tables)


def schema_to_prompt(schema: SchemaInfo) -> str:
    lines = [f"{schema.dialect.upper()} database: {schema.database}"]
    if schema.schema_name:
        lines.append(f"Schema namespace: {schema.schema_name}")
    for table in schema.tables:
        lines.append(f"Table: {table.name}")
        for column in table.columns:
            tags = []
            if column.primary_key:
                tags.append("primary key")
            if column.foreign_key:
                tags.append(f"foreign key to {column.foreign_key}")
            suffix = f" ({', '.join(tags)})" if tags else ""
            lines.append(f"- {column.name}: {column.type}{suffix}")
    return "\n".join(lines)


def execute_read_query(source: DataSource, sql: str) -> list[dict]:
    """Run an already validated query and return at most MAX_QUERY_ROWS rows."""
    max_rows = get_settings().max_query_rows
    with source.engine.connect() as connection:
        try:
            rows = connection.execute(text(sql)).mappings().fetchmany(max_rows)
        finally:
            connection.rollback()
    return [{str(key): json_safe(value) for key, value in row.items()} for row in rows]


def json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None
    if isinstance(value, (datetime, date, dt_time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    return str(value)


def suggested_questions(schema: SchemaInfo) -> list[str]:
    table_names = [table.name for table in schema.tables[:6]]
    if not table_names:
        return ["Có những bảng dữ liệu nào?", "Tạo dashboard tổng quan từ database này"]
    first_table = table_names[0]
    return [
        f"Tạo dashboard tổng quan cho dữ liệu trong {first_table}",
        f"Top 10 bản ghi quan trọng nhất trong {first_table} là gì?",
        "Có xu hướng nào theo thời gian trong dữ liệu này không?",
        f"So sánh các nhóm/chủng loại chính từ các bảng: {', '.join(table_names[:3])}",
    ]
