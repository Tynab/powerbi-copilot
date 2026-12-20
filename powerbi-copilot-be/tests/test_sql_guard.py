import pytest

from app.config import get_settings
from app.schemas import ColumnInfo, SchemaInfo, TableInfo
from app.sql_guard import UnsafeQueryError, validate_and_limit_sql

TABLES = [
    TableInfo(
        name="orders",
        columns=[
            ColumnInfo(name="id", type="INTEGER"),
            ColumnInfo(name="amount", type="NUMERIC"),
            ColumnInfo(name="status", type="VARCHAR"),
            ColumnInfo(name="updated_at", type="TIMESTAMP"),
        ],
    ),
    TableInfo(name="customers", columns=[ColumnInfo(name="id", type="INTEGER")]),
]
PG = SchemaInfo(dialect="postgresql", database="demo", tables=TABLES)
PG_SALES = SchemaInfo(dialect="postgresql", database="demo", schema_name="sales", tables=TABLES)
MYSQL = SchemaInfo(dialect="mysql", database="shop", tables=TABLES)


def pg(sql: str, schema: SchemaInfo = PG) -> str:
    return validate_and_limit_sql(sql, schema, "postgresql")


def my(sql: str) -> str:
    return validate_and_limit_sql(sql, MYSQL, "mysql")


# --- allowed ---------------------------------------------------------------


def test_allows_select_and_adds_limit():
    sql = pg("SELECT id, amount FROM orders")
    assert "FROM orders" in sql
    assert sql.endswith("LIMIT 500")


def test_keeps_smaller_limit():
    assert pg("SELECT id FROM orders LIMIT 10").endswith("LIMIT 10")


def test_trailing_semicolon_is_fine():
    assert "LIMIT" in pg("SELECT id FROM orders;")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT status FROM orders WHERE status = 'deleted'",
        "SELECT REPLACE(status, 'a', 'b') AS s FROM orders",
        "SELECT updated_at FROM orders WHERE status <> 'drop; table'",
        "SELECT status, COUNT(*) AS total FROM orders GROUP BY status ORDER BY total DESC",
        "WITH recent AS (SELECT * FROM orders) SELECT COUNT(*) AS value FROM recent",
        "SELECT o.id FROM orders o JOIN customers c ON c.id = o.id",
        "SELECT id FROM orders UNION SELECT id FROM customers",
        "SELECT id FROM public.orders",
    ],
)
def test_allows_ordinary_read_queries(sql: str):
    assert pg(sql)


def test_schema_qualified_table_in_connected_schema():
    assert pg("SELECT id FROM sales.orders", PG_SALES)


def test_mysql_database_qualifier_and_backticks():
    assert "`orders`" in my("SELECT `id` FROM shop.`orders`")


# --- row limit cannot be bypassed -----------------------------------------


def test_clamps_large_literal_limit():
    sql = pg("SELECT id FROM orders LIMIT 100000")
    assert sql.endswith("LIMIT 500")
    assert "100000" in sql  # inner query kept, outer limit wins


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM orders LIMIT ALL",
        "SELECT id FROM orders LIMIT 10 * 1000",
        "SELECT id FROM orders FETCH FIRST 9999 ROWS ONLY",
    ],
)
def test_non_literal_limits_are_wrapped(sql: str):
    result = pg(sql)
    assert result.startswith("SELECT * FROM (")
    assert result.endswith("LIMIT 500")


def test_union_gets_a_limit():
    assert pg("SELECT id FROM orders UNION ALL SELECT id FROM customers").endswith("LIMIT 500")


def test_limit_follows_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MAX_QUERY_ROWS", "25")
    get_settings.cache_clear()
    assert pg("SELECT id FROM orders").endswith("LIMIT 25")


# --- blocked ---------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "UPDATE orders SET amount = 0",
        "INSERT INTO orders (id) VALUES (1)",
        "DROP TABLE orders",
        "TRUNCATE orders",
        "ALTER TABLE orders ADD COLUMN x INT",
        "CREATE TABLE x AS SELECT * FROM orders",
        "GRANT ALL ON orders TO public",
        "SET statement_timeout = 0",
        "SHOW search_path",
        "COPY orders TO '/tmp/x'",
    ],
)
def test_blocks_non_select_statements(sql: str):
    with pytest.raises(UnsafeQueryError):
        pg(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM orders; DELETE FROM orders",
        "SELECT 1 FROM orders; SELECT 2 FROM orders",
    ],
)
def test_blocks_multiple_statements(sql: str):
    with pytest.raises(UnsafeQueryError, match="one SQL statement"):
        pg(sql)


def test_blocks_data_modifying_cte():
    with pytest.raises(UnsafeQueryError):
        pg("WITH gone AS (DELETE FROM orders RETURNING id) SELECT * FROM gone")


def test_blocks_select_into():
    with pytest.raises(UnsafeQueryError):
        pg("SELECT * INTO backup_orders FROM orders")


def test_blocks_row_locks():
    with pytest.raises(UnsafeQueryError):
        pg("SELECT id FROM orders FOR UPDATE")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_sleep(10) FROM orders",
        "SELECT pg_read_file('/etc/passwd') FROM orders",
        "SELECT set_config('statement_timeout', '0', false) FROM orders",
        "SELECT nextval('orders_id_seq') FROM orders",
        "SELECT lo_import('/etc/passwd') FROM orders",
        "SELECT id FROM orders WHERE pg_terminate_backend(1)",
    ],
)
def test_blocks_dangerous_postgres_functions(sql: str):
    with pytest.raises(UnsafeQueryError, match="not allowed"):
        pg(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SLEEP(5) FROM orders",
        "SELECT BENCHMARK(1000000, MD5('x')) FROM orders",
        "SELECT LOAD_FILE('/etc/passwd') FROM orders",
        "SELECT GET_LOCK('x', 10) FROM orders",
    ],
)
def test_blocks_dangerous_mysql_functions(sql: str):
    with pytest.raises(UnsafeQueryError):
        my(sql)


def test_blocks_mysql_into_outfile():
    with pytest.raises(UnsafeQueryError):
        my("SELECT * FROM orders INTO OUTFILE '/tmp/orders.csv'")


def test_blocks_unknown_table():
    with pytest.raises(UnsafeQueryError, match="Unknown table"):
        pg("SELECT * FROM users")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM pg_catalog.pg_authid",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM other_schema.orders",
    ],
)
def test_blocks_tables_outside_connected_schema(sql: str):
    with pytest.raises(UnsafeQueryError):
        pg(sql)


def test_blocks_other_schema_when_schema_is_set():
    with pytest.raises(UnsafeQueryError, match="outside the connected schema"):
        pg("SELECT id FROM public.orders", PG_SALES)


def test_blocks_other_mysql_database():
    with pytest.raises(UnsafeQueryError):
        my("SELECT * FROM mysql.user")


def test_cte_cannot_hide_unknown_table():
    with pytest.raises(UnsafeQueryError, match="Unknown table"):
        pg("WITH x AS (SELECT * FROM secrets) SELECT * FROM x")


def test_query_must_read_a_table():
    with pytest.raises(UnsafeQueryError):
        pg("SELECT 1")


@pytest.mark.parametrize("sql", ["", "   ", ";"])
def test_blocks_empty_sql(sql: str):
    with pytest.raises(UnsafeQueryError):
        pg(sql)


def test_reports_invalid_sql():
    with pytest.raises(UnsafeQueryError):
        pg("SELEC id FRM orders")


# --- CTE scope and system catalogs ---------------------------------------------


def test_cte_name_does_not_hide_a_real_table_outside_its_scope():
    sql = "SELECT * FROM (WITH pg_user AS (SELECT id FROM orders) SELECT id FROM pg_user) a CROSS JOIN pg_user"
    with pytest.raises(UnsafeQueryError):
        pg(sql)


def test_cte_name_shadowing_unknown_table_outside_scope():
    sql = "SELECT * FROM (WITH secrets AS (SELECT id FROM orders) SELECT id FROM secrets) a JOIN secrets s ON 1 = 1"
    with pytest.raises(UnsafeQueryError, match="Unknown table"):
        pg(sql)


def test_nested_cte_reference_in_its_own_scope_is_fine():
    assert pg("SELECT * FROM (WITH recent AS (SELECT id FROM orders) SELECT id FROM recent) AS r")


def test_cte_visible_in_subquery_of_the_same_with():
    assert pg("WITH recent AS (SELECT id FROM orders) SELECT * FROM orders WHERE id IN (SELECT id FROM recent)")


@pytest.mark.parametrize("sql", ["SELECT * FROM pg_user", "SELECT * FROM pg_settings", "SELECT * FROM pg_stat_activity"])
def test_unqualified_postgres_catalogs_are_blocked(sql: str):
    with pytest.raises(UnsafeQueryError, match="System catalogs"):
        pg(sql)


def test_user_table_named_like_a_catalog_is_still_blocked():
    schema = SchemaInfo(dialect="postgresql", database="demo", tables=[TableInfo(name="pg_user", columns=[])])
    with pytest.raises(UnsafeQueryError, match="System catalogs"):
        validate_and_limit_sql("SELECT * FROM pg_user", schema, "postgresql")


def test_mysql_system_databases_are_blocked():
    with pytest.raises(UnsafeQueryError, match="System catalogs"):
        my("SELECT * FROM performance_schema.threads")


def test_schema_qualifier_is_case_insensitive():
    assert pg('SELECT id FROM "Public".orders')


def test_colon_and_percent_inside_literals_survive():
    sql = pg("SELECT id FROM orders WHERE status LIKE '%:x%'")
    assert "'%:x%'" in sql
