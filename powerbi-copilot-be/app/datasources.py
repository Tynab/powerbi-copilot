import base64
import ipaddress
import socket
import ssl
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import URL, create_engine, event, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.engine.reflection import ObjectKind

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
    active: int = 0
    retired: bool = False


@dataclass
class QueryResult:
    rows: list[dict]
    truncated: bool = False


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
        check_host_allowed(request.host)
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
                connection.exec_driver_sql("SELECT 1")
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
            to_dispose = self._retire_locked(evicted)
        _dispose_all(to_dispose)

    def get(self, connection_id: str) -> DataSource:
        with self._lock:
            to_dispose = self._retire_locked(self._expire_locked())
            source = self._items.get(connection_id)
            if source is not None:
                source.last_used = time.monotonic()
        _dispose_all(to_dispose)
        if source is None:
            raise DataSourceNotFoundError("Unknown or expired data source connection. Please connect again.")
        return source

    @contextmanager
    def lease(self, connection_id: str) -> Iterator[DataSource]:
        """Use a source for one request.

        A source evicted or removed while a request is still running is only
        disposed once that request ends, so its engine cannot be revived and
        leaked by the running query.
        """
        source = self.get(connection_id)
        with self._lock:
            source.active += 1
        try:
            yield source
        finally:
            with self._lock:
                source.active -= 1
                dispose_now = source.retired and source.active == 0
            if dispose_now:
                source.engine.dispose()

    def remove(self, connection_id: str) -> bool:
        with self._lock:
            source = self._items.pop(connection_id, None)
            to_dispose = self._retire_locked([source] if source else [])
        _dispose_all(to_dispose)
        return source is not None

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
            to_dispose = self._retire_locked(items)
        _dispose_all(to_dispose)

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def _expire_locked(self) -> list[DataSource]:
        ttl_seconds = get_settings().connection_ttl_minutes * 60
        if ttl_seconds <= 0:
            return []
        now = time.monotonic()
        expired = [
            key for key, item in self._items.items() if item.active == 0 and now - item.last_used > ttl_seconds
        ]
        return [self._items.pop(key) for key in expired]

    @staticmethod
    def _retire_locked(sources: list[DataSource]) -> list[DataSource]:
        """Mark sources as retired; return the ones no request is using."""
        idle: list[DataSource] = []
        for source in sources:
            source.retired = True
            if source.active == 0:
                idle.append(source)
        return idle


def _dispose_all(sources: list[DataSource]) -> None:
    for source in sources:
        source.engine.dispose()


registry = DataSourceRegistry()


def check_host_allowed(host: str) -> None:
    """Refuse hosts outside ALLOWED_DB_HOSTS and dangerous address ranges.

    Link-local addresses (cloud metadata services live at 169.254.169.254) are
    always refused; private and loopback ranges are refused when
    BLOCK_PRIVATE_DB_HOSTS is on. The name is resolved so a DNS name pointing
    at such an address is caught too.
    """
    settings = get_settings()
    name = host.strip().lower()
    allowed = [item.lower() for item in settings.allowed_db_hosts]
    if allowed and name not in allowed:
        raise DataSourceNotAllowedError(f"Host {host!r} is not in ALLOWED_DB_HOSTS")

    for address in _resolve(name):
        if address.is_link_local or address.is_multicast or address.is_unspecified:
            raise DataSourceNotAllowedError(f"Host {host!r} resolves to a blocked address")
        if settings.block_private_db_hosts and (
            address.is_private or address.is_loopback or address.is_reserved
        ):
            raise DataSourceNotAllowedError(
                f"Host {host!r} is on a private network and BLOCK_PRIVATE_DB_HOSTS is on"
            )


def _resolve(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return []  # unknown name: the driver will report it
    addresses = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]))
        except ValueError:
            continue
    return addresses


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
        args: dict[str, Any] = {
            "connect_timeout": timeout,
            "application_name": "powerbi-copilot",
            "sslmode": request.ssl_mode,
        }
        if request.ssl_mode == "verify-full":
            args["sslrootcert"] = "system"  # libpq 16+: use the system CA store
        return args

    args = {
        "connect_timeout": timeout,
        "read_timeout": timeout + 5,
        "write_timeout": timeout + 5,
        "charset": "utf8mb4",
    }
    if request.ssl_mode == "require":
        # A non-empty dict makes PyMySQL *require* TLS. An empty dict only
        # "prefers" it and silently falls back to plaintext.
        args["ssl"] = {"check_hostname": False}
    elif request.ssl_mode == "verify-full":
        args["ssl"] = {**_system_ca_paths(), "check_hostname": True, "verify_mode": True}
    return args


def _system_ca_paths() -> dict[str, str]:
    paths = ssl.get_default_verify_paths()
    found = {}
    if paths.cafile:
        found["ca"] = paths.cafile
    if paths.capath:
        found["capath"] = paths.capath
    if not found:
        raise ValueError("verify-full needs system CA certificates, but none were found on the backend")
    return found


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
    table_names = sorted(inspector.get_table_names(schema=schema_name))[:limit]
    try:
        view_names = sorted(inspector.get_view_names(schema=schema_name))[: max(limit - len(table_names), 0)]
    except NotImplementedError:
        view_names = []
    names = [*table_names, *view_names]
    if not names:
        return SchemaInfo(dialect=dialect, database=database, schema_name=schema_name, tables=[])

    # One round trip per kind of metadata instead of three per table.
    columns_by_table = inspector.get_multi_columns(schema=schema_name, filter_names=names, kind=ObjectKind.ANY)
    pks_by_table = inspector.get_multi_pk_constraint(schema=schema_name, filter_names=table_names)
    fks_by_table = inspector.get_multi_foreign_keys(schema=schema_name, filter_names=table_names)

    def lookup(mapping: dict, table_name: str, default):
        for key, value in mapping.items():
            if key[1] == table_name:
                return value
        return default

    tables: list[TableInfo] = []
    for table_name in names:
        pk_columns = set((lookup(pks_by_table, table_name, {}) or {}).get("constrained_columns") or [])
        foreign_keys: dict[str, str] = {}
        for fk in lookup(fks_by_table, table_name, []) or []:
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
            for column in lookup(columns_by_table, table_name, [])
        ]
        tables.append(TableInfo(name=table_name, columns=columns))

    return SchemaInfo(dialect=dialect, database=database, schema_name=schema_name, tables=tables)


def _prompt_safe(name: str) -> str:
    """Identifiers are data: keep them on one line and short."""
    return " ".join(str(name).split())[:128]


def schema_to_prompt(schema: SchemaInfo) -> str:
    lines = [f"{schema.dialect.upper()} database: {_prompt_safe(schema.database)}"]
    if schema.schema_name:
        lines.append(f"Schema namespace: {_prompt_safe(schema.schema_name)}")
    for table in schema.tables:
        lines.append(f"Table: {_prompt_safe(table.name)}")
        for column in table.columns:
            tags = []
            if column.primary_key:
                tags.append("primary key")
            if column.foreign_key:
                tags.append(f"foreign key to {_prompt_safe(column.foreign_key)}")
            suffix = f" ({', '.join(tags)})" if tags else ""
            lines.append(f"- {_prompt_safe(column.name)}: {_prompt_safe(column.type)}{suffix}")
    return "\n".join(lines)


def run_query(source: DataSource, sql: str) -> QueryResult:
    """Run an already validated query.

    Rows are streamed and the result stops at MAX_QUERY_ROWS rows or
    MAX_RESULT_BYTES, whichever comes first; long cells are cut to
    MAX_CELL_CHARS. The SQL is sent as-is (no bind-parameter parsing), so a
    ``:name`` or ``%`` inside a string literal is left alone.
    """
    settings = get_settings()
    rows: list[dict] = []
    size = 0
    truncated = False
    options = {"no_parameters": True, "stream_results": True, "max_row_buffer": 100}
    with source.engine.connect() as connection:
        try:
            result = connection.exec_driver_sql(sql, execution_options=options).mappings()
            for row in result:
                if len(rows) >= settings.max_query_rows:
                    truncated = True
                    break
                item = {str(key): json_safe(value) for key, value in row.items()}
                size += _approx_size(item)
                if rows and size > settings.max_result_bytes:
                    truncated = True
                    break
                rows.append(item)
            result.close()
        finally:
            connection.rollback()
    return QueryResult(rows=rows, truncated=truncated)


def execute_read_query(source: DataSource, sql: str) -> list[dict]:
    return run_query(source, sql).rows


def _approx_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value) + 2
    if isinstance(value, dict):
        return sum(len(key) + 4 + _approx_size(item) for key, item in value.items()) + 2
    if isinstance(value, list):
        return sum(_approx_size(item) + 1 for item in value) + 2
    return 8


def _cut(text_value: str) -> str:
    limit = get_settings().max_cell_chars
    return text_value if len(text_value) <= limit else text_value[:limit] + "…"


def json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, str):
        return _cut(value)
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
        raw = bytes(value)
        limit = get_settings().max_cell_chars
        if len(raw) * 4 // 3 > limit:
            return f"<{len(raw)} bytes>"
        return base64.b64encode(raw).decode("ascii")
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(item) for item in value]
    return _cut(str(value))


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
