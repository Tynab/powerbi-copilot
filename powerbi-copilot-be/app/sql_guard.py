"""Validation for model-generated SQL before it reaches a user database.

The guard works on the parsed syntax tree instead of keyword matching, so a
string literal such as ``'deleted'`` or a column called ``updated_at`` is fine,
while an ``INSERT`` hidden inside a CTE is rejected. It is one of several
layers: the database session is also put in read-only mode with a statement
timeout (see ``datasources.py``), and the recommended setup is a read-only
database account.
"""

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.optimizer.scope import traverse_scope

from .config import get_settings
from .schemas import DatabaseKind, SchemaInfo


class UnsafeQueryError(ValueError):
    pass


# Statement or clause node types that must never appear anywhere in the tree.
_FORBIDDEN_NODE_NAMES = (
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Create",
    "Drop",
    "Alter",
    "AlterTable",
    "TruncateTable",
    "Copy",
    "LoadData",
    "Grant",
    "Revoke",
    "Command",
    "Set",
    "Show",
    "Use",
    "Pragma",
    "Kill",
    "Transaction",
    "Commit",
    "Rollback",
    "Analyze",
    "Describe",
    "Into",
    "Lock",
)
_FORBIDDEN_NODES = tuple(getattr(exp, name) for name in _FORBIDDEN_NODE_NAMES if hasattr(exp, name))

# Functions that read server files, sleep, take locks, change state or reach
# other servers. Names are compared in lower case.
_FORBIDDEN_FUNCTIONS = {
    # PostgreSQL
    "set_config",
    "current_setting",
    "nextval",
    "setval",
    "query_to_xml",
    "query_to_json",
    # MySQL / MariaDB
    "sleep",
    "benchmark",
    "load_file",
    "get_lock",
    "release_lock",
    "release_all_locks",
    "is_free_lock",
    "is_used_lock",
    "master_pos_wait",
    "source_pos_wait",
    "sys_exec",
    "sys_eval",
}
_FORBIDDEN_FUNCTION_PREFIXES = ("pg_", "lo_", "dblink", "txid_")

# System catalogs. PostgreSQL resolves unqualified pg_* names through
# pg_catalog *before* the search_path, so these are refused even when a user
# table happens to share the name.
_SYSTEM_TABLE_PREFIXES = ("pg_",)
_SYSTEM_NAMESPACES = {"pg_catalog", "information_schema", "mysql", "performance_schema", "sys", "pg_toast"}


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name or "").lower()
    try:
        return node.sql_name().lower()
    except (AssertionError, NotImplementedError):
        return type(node).__name__.lower()


def _allowed_namespaces(schema: SchemaInfo) -> set[str]:
    """Qualifiers that may prefix a table name (``schema.table`` or ``db.table``)."""
    if schema.dialect == "postgresql":
        return {(schema.schema_name or "public").lower()}
    return {(schema.schema_name or schema.database).lower(), schema.database.lower()}


def validate_and_limit_sql(sql: str, schema: SchemaInfo, dialect: DatabaseKind) -> str:
    """Return a normalised, row-limited copy of ``sql`` or raise UnsafeQueryError."""
    candidate = (sql or "").strip().rstrip(";").strip()
    if not candidate:
        raise UnsafeQueryError("SQL is empty")

    sqlglot_dialect = "postgres" if dialect == "postgresql" else "mysql"
    try:
        statements = [item for item in sqlglot.parse(candidate, read=sqlglot_dialect) if item is not None]
    except (ParseError, TokenError) as exc:
        raise UnsafeQueryError(f"Invalid SQL: {exc}") from exc

    if len(statements) != 1:
        raise UnsafeQueryError("Only one SQL statement is allowed")
    expression = statements[0]

    if not isinstance(expression, (exp.Select, exp.SetOperation)):
        raise UnsafeQueryError("Only read-only SELECT or WITH ... SELECT queries are allowed")

    for node in expression.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise UnsafeQueryError("Only read-only SELECT queries are allowed")
        if isinstance(node, exp.Select) and (node.args.get("into") or node.args.get("locks")):
            raise UnsafeQueryError("SELECT ... INTO and locking clauses are not allowed")
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name in _FORBIDDEN_FUNCTIONS or name.startswith(_FORBIDDEN_FUNCTION_PREFIXES):
                raise UnsafeQueryError(f"Function {name}() is not allowed")

    cte_references = _cte_references(expression)
    allowed_tables = {table.name.lower() for table in schema.tables}
    allowed_namespaces = _allowed_namespaces(schema)

    referenced_tables: set[str] = set()
    for table in expression.find_all(exp.Table):
        if id(table) in cte_references:
            continue
        name = (table.name or "").lower()
        if not name:
            raise UnsafeQueryError("Table functions are not allowed")
        if table.catalog:
            raise UnsafeQueryError("Cross-database references are not allowed")
        namespace = (table.db or "").lower()
        if namespace in _SYSTEM_NAMESPACES or name.startswith(_SYSTEM_TABLE_PREFIXES):
            raise UnsafeQueryError("System catalogs are not allowed")
        if namespace and namespace not in allowed_namespaces:
            raise UnsafeQueryError(f"Table {namespace}.{name} is outside the connected schema")
        referenced_tables.add(name)

    unknown_tables = referenced_tables - allowed_tables
    if unknown_tables:
        raise UnsafeQueryError(f"Unknown table(s): {', '.join(sorted(unknown_tables))}")
    if not referenced_tables:
        raise UnsafeQueryError("The query must read from at least one known table")

    limited = _apply_row_limit(expression, get_settings().max_query_rows)
    return limited.sql(dialect=sqlglot_dialect)


def _cte_references(expression: exp.Expression) -> set[int]:
    """Ids of Table nodes that point to a CTE visible *in their own scope*.

    Collecting CTE names globally is not enough: a CTE called ``pg_user`` inside
    a subquery must not hide a reference to the real ``pg_user`` outside it.
    """
    try:
        scopes = traverse_scope(expression)
    except Exception as exc:  # sqlglot raises several error types for odd queries
        raise UnsafeQueryError(f"Could not analyse the query: {exc}") from exc

    references: set[int] = set()
    for scope in scopes:
        visible = {name.lower() for name in scope.cte_sources}
        for table in scope.tables:
            if not table.db and not table.catalog and (table.name or "").lower() in visible:
                references.add(id(table))
    return references


def _apply_row_limit(expression: exp.Query, max_rows: int) -> exp.Query:
    limit = expression.args.get("limit")
    if limit is None:
        return expression.limit(max_rows, copy=False)

    value = limit.expression if isinstance(limit, exp.Limit) else None
    if isinstance(value, exp.Literal) and value.is_int and int(value.this) <= max_rows:
        return expression

    # LIMIT above the cap, LIMIT ALL, a computed limit or FETCH FIRST: wrap the
    # query so the outer LIMIT always wins.
    return exp.select("*").from_(expression.subquery("limited_result")).limit(max_rows)
