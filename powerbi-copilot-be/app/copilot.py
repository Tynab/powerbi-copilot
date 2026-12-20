"""Dashboard planning: OpenAI (LangGraph DAG / structured plans) or a heuristic fallback.

* No OPENAI_API_KEY -> heuristic mode: an overview dashboard built from schema
  introspection alone. Every query still goes through the SQL guard.
* With a key, ``build_dashboard`` asks the model for a multi-widget plan and
  ``answer_question`` runs the LangGraph DAG (relevance -> SQL -> run ->
  repair -> answer) for a single focused result.
"""

import json
import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlglot import exp
from typing_extensions import TypedDict

from .config import get_settings
from .datasources import DataSource, execute_read_query, schema_to_prompt
from .schemas import ColumnInfo, DashboardPlan, DashboardResponse, Insight, TableInfo, WidgetPlan, WidgetResult
from .sql_guard import UnsafeQueryError, validate_and_limit_sql
from .visuals import materialize_widget

logger = logging.getLogger(__name__)

DEFAULT_OBJECTIVE = "Create an executive overview dashboard for this database."
MAX_SQL_REPAIR_ATTEMPTS = 2


class CopilotError(RuntimeError):
    """A failure the user can act on (bad question, no usable data, ...)."""


class LLMUnavailableError(CopilotError):
    """The language model could not be reached or returned an unusable answer."""


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def build_dashboard(source: DataSource, objective: str | None = None) -> DashboardResponse:
    """Overview dashboard (several widgets) for a connected source."""
    if not get_settings().openai_api_key:
        return heuristic_dashboard(source)

    prompt = (objective or "").strip() or DEFAULT_OBJECTIVE
    plan = _call_llm(lambda: _openai_plan(source, prompt))
    widgets, warnings = run_plan(source, plan)
    if not widgets:
        raise CopilotError("None of the generated queries could run. " + " ".join(warnings[:3]))
    try:
        message = _openai_insight(prompt, plan, widgets)
    except Exception:  # the insight is a nice-to-have; keep the dashboard
        logger.exception("Insight generation failed")
        message = plan.message
    return DashboardResponse(
        title=plan.title,
        message=message,
        mode="openai",
        widgets=widgets,
        warnings=warnings,
        schema=source.schema,
    )


def answer_question(source: DataSource, prompt: str) -> DashboardResponse:
    """Answer one natural-language question with a focused result."""
    if not get_settings().openai_api_key:
        response = heuristic_dashboard(source)
        response.message = (
            "Free-form questions need OPENAI_API_KEY. Showing the heuristic overview dashboard instead."
        )
        return response
    return _call_llm(lambda: _run_question_graph(source, prompt))


def heuristic_dashboard(source: DataSource) -> DashboardResponse:
    plan = heuristic_plan(source)
    widgets, warnings = run_plan(source, plan)
    if not widgets:
        raise CopilotError("Could not build an overview from this database. " + " ".join(warnings[:3]))
    return DashboardResponse(
        title=plan.title,
        message=plan.message,
        mode="heuristic",
        widgets=widgets,
        warnings=warnings,
        schema=source.schema,
    )


def run_plan(source: DataSource, plan: DashboardPlan) -> tuple[list[WidgetResult], list[str]]:
    """Validate and run every widget query; failed widgets become warnings."""
    widgets: list[WidgetResult] = []
    warnings: list[str] = []
    for widget_plan in plan.widgets:
        try:
            safe_sql = validate_and_limit_sql(widget_plan.sql, source.schema, source.kind)
            rows = execute_read_query(source, safe_sql)
        except UnsafeQueryError as exc:
            warnings.append(f"{widget_plan.title}: {exc}")
            continue
        except SQLAlchemyError as exc:
            warnings.append(f"{widget_plan.title}: {_short_db_error(exc)}")
            continue
        widgets.append(materialize_widget(widget_plan, rows, safe_sql, len(widgets)))
    return widgets, warnings


# ---------------------------------------------------------------------------
# LangGraph question workflow
# ---------------------------------------------------------------------------


class DAGState(TypedDict, total=False):
    question: str
    relevance: str
    sql_query: str
    query_rows: list[dict]
    sql_error: str
    attempts: int
    answer: "Answer"


class Relevance(BaseModel):
    relevance: Literal["relevant", "not_relevant"]


class SQLDraft(BaseModel):
    sql_query: str = Field(min_length=8, max_length=8_000)


class Answer(BaseModel):
    title: str = Field(min_length=2, max_length=90)
    message: str = Field(min_length=2, max_length=900)


def _chat_model():
    from langchain_openai import ChatOpenAI

    settings = get_settings()
    return ChatOpenAI(model=settings.openai_model, api_key=settings.openai_api_key, temperature=0)


def _run_question_graph(source: DataSource, question: str) -> DashboardResponse:
    from langgraph.graph import END, StateGraph

    schema_context = schema_to_prompt(source.schema)

    def structured(model: type[BaseModel], prompt: str):
        return _chat_model().with_structured_output(model).invoke(prompt)

    def check_relevance(state: DAGState) -> DAGState:
        result = structured(
            Relevance,
            "Decide whether this question can be answered from the database schema below.\n"
            f"Schema:\n{schema_context}\nQuestion: {state['question']}",
        )
        return {"relevance": result.relevance}

    def generate_sql(state: DAGState) -> DAGState:
        result = structured(
            SQLDraft,
            f"Write one read-only {source.kind} SELECT (or WITH ... SELECT) statement that answers the question. "
            "Use only tables and columns from the schema. Aggregate where it helps, alias every computed column, "
            "and never write data, DDL, multiple statements or explanations.\n"
            f"Schema:\n{schema_context}\nQuestion: {state['question']}",
        )
        return {"sql_query": result.sql_query}

    def execute_sql(state: DAGState) -> DAGState:
        try:
            safe_sql = validate_and_limit_sql(state["sql_query"], source.schema, source.kind)
            rows = execute_read_query(source, safe_sql)
        except UnsafeQueryError as exc:
            return {"sql_error": str(exc)}
        except SQLAlchemyError as exc:
            return {"sql_error": _short_db_error(exc)}
        return {"sql_query": safe_sql, "query_rows": rows, "sql_error": ""}

    def repair_sql(state: DAGState) -> DAGState:
        result = structured(
            SQLDraft,
            "This read-only SQL failed. Return one corrected SELECT statement that uses only the schema.\n"
            f"Error: {state['sql_error']}\nSchema:\n{schema_context}\n"
            f"Question: {state['question']}\nSQL: {state['sql_query']}",
        )
        return {"sql_query": result.sql_query, "attempts": state.get("attempts", 0) + 1}

    def generate_answer(state: DAGState) -> DAGState:
        rows_json = json.dumps(state.get("query_rows", [])[:100], ensure_ascii=False, default=str)[:12_000]
        result = structured(
            Answer,
            "Write a short title and a concise answer in the user's language, using only these query rows. "
            "Do not invent facts; say so if the rows are empty.\n"
            f"Question: {state['question']}\nRows: {rows_json}",
        )
        return {"answer": result}

    def unrelated(_: DAGState) -> DAGState:
        return {
            "answer": Answer(
                title="Câu hỏi ngoài phạm vi dữ liệu",
                message="Câu hỏi này không trả lời được từ các bảng trong database đã kết nối.",
            )
        }

    def failed(state: DAGState) -> DAGState:
        return {
            "answer": Answer(
                title="Không tạo được truy vấn hợp lệ",
                message=f"Copilot đã thử {state.get('attempts', 0) + 1} lần nhưng truy vấn vẫn lỗi: "
                f"{state.get('sql_error', '')}"[:900],
            )
        }

    def after_execute(state: DAGState) -> str:
        if not state.get("sql_error"):
            return "generate_answer"
        return "repair_sql" if state.get("attempts", 0) < MAX_SQL_REPAIR_ATTEMPTS else "failed"

    graph = StateGraph(DAGState)
    for name, node in (
        ("check_relevance", check_relevance),
        ("generate_sql", generate_sql),
        ("execute_sql", execute_sql),
        ("repair_sql", repair_sql),
        ("generate_answer", generate_answer),
        ("unrelated", unrelated),
        ("failed", failed),
    ):
        graph.add_node(name, node)
    graph.set_entry_point("check_relevance")
    graph.add_conditional_edges(
        "check_relevance",
        lambda state: "generate_sql" if state.get("relevance") == "relevant" else "unrelated",
    )
    graph.add_edge("generate_sql", "execute_sql")
    graph.add_conditional_edges("execute_sql", after_execute)
    graph.add_edge("repair_sql", "execute_sql")
    for terminal in ("generate_answer", "unrelated", "failed"):
        graph.add_edge(terminal, END)

    outcome = graph.compile().invoke({"question": question, "attempts": 0})
    answer: Answer = outcome["answer"]
    rows = outcome.get("query_rows") or []
    widgets: list[WidgetResult] = []
    if rows and not outcome.get("sql_error"):
        plan = choose_visual(rows, outcome["sql_query"], title=answer.title)
        widgets.append(materialize_widget(plan, rows, outcome["sql_query"], 0))
    return DashboardResponse(
        title=answer.title,
        message=answer.message,
        mode="openai",
        widgets=widgets,
        schema=source.schema,
    )


# ---------------------------------------------------------------------------
# Choosing a chart for an arbitrary result set
# ---------------------------------------------------------------------------

_TEMPORAL_VALUE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([T ]\d{2}:\d{2}.*)?$")
_TEMPORAL_NAME = re.compile(r"(date|time|day|week|month|quarter|year|period|_at$)", re.IGNORECASE)


def _is_numeric(rows: list[dict], field: str) -> bool:
    values = [row.get(field) for row in rows[:50] if row.get(field) is not None]
    return bool(values) and all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in values)


def _is_temporal(rows: list[dict], field: str) -> bool:
    if _TEMPORAL_NAME.search(field):
        return True
    values = [row.get(field) for row in rows[:20] if row.get(field) is not None]
    return bool(values) and all(isinstance(value, str) and _TEMPORAL_VALUE.match(value) for value in values)


def choose_visual(rows: list[dict], sql: str, title: str = "Query result") -> WidgetPlan:
    fields = list(rows[0]) if rows else []
    numeric = [field for field in fields if _is_numeric(rows, field)]
    dimensions = [field for field in fields if field not in numeric]
    safe_title = (title or "Query result")[:90] if len(title or "") >= 2 else "Query result"

    if len(rows) == 1 and len(fields) == 1 and numeric:
        return WidgetPlan(
            title=safe_title, chart_type="kpi", sql=sql, value_field=fields[0], number_format="compact"
        )
    if len(rows) > 1 and dimensions and numeric:
        x_field = dimensions[0]
        chart_type = "line" if _is_temporal(rows, x_field) else "bar"
        return WidgetPlan(
            title=safe_title,
            chart_type=chart_type,
            sql=sql,
            x_field=x_field,
            y_fields=numeric[:4],
            number_format="compact",
        )
    return WidgetPlan(title=safe_title, chart_type="table", sql=sql)


# ---------------------------------------------------------------------------
# OpenAI structured planning
# ---------------------------------------------------------------------------


def _openai_client():
    from openai import OpenAI

    settings = get_settings()
    return OpenAI(api_key=settings.openai_api_key, timeout=60)


def _openai_plan(source: DataSource, prompt: str) -> DashboardPlan:
    schema_context = schema_to_prompt(source.schema)
    system = f"""
You are a senior BI Copilot for user-connected {source.kind} databases.
Turn the user's request into a complete dashboard plan using Data Augmented
Generation: reason from the live database schema, generate read-only SQL, then
choose useful visualizations.

Rules:
- Respond in the same language as the user.
- Use only tables and columns from the schema below.
- Every SQL query must be a single read-only SELECT or WITH ... SELECT statement.
- Never generate INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, COPY, SET or stored procedure calls.
- Aggregate before visualizing; limit detail tables to concise rows.
- Prefer KPI for one scalar, line/area for time, bar for category comparison,
  pie only for <= 7 parts, scatter for numeric relationships, table for details.
- For KPI queries, select exactly one scalar aliased as value and set value_field to value.
- x_field, y_fields, series_field, and value_field must exactly match SQL aliases.
- Build 3-6 widgets for a dashboard request, or 1-3 focused widgets for a narrow question.
- If schema meaning is ambiguous, choose conservative overview metrics and say so in message.

Schema:
{schema_context}
"""
    response = _openai_client().responses.parse(
        model=get_settings().openai_model,
        input=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        text_format=DashboardPlan,
    )
    parsed = getattr(response, "output_parsed", None)
    if isinstance(parsed, DashboardPlan):
        return parsed
    for output in getattr(response, "output", []) or []:
        for item in getattr(output, "content", []) or []:
            value = getattr(item, "parsed", None)
            if isinstance(value, DashboardPlan):
                return value
    raise LLMUnavailableError("The model did not return a dashboard plan")


def _openai_insight(prompt: str, plan: DashboardPlan, widgets: list[WidgetResult]) -> str:
    evidence = [
        {"title": widget.title, "chart_type": widget.chart_type, "data": widget.data[:20]}
        for widget in widgets
    ]
    response = _openai_client().responses.parse(
        model=get_settings().openai_model,
        input=[
            {
                "role": "system",
                "content": (
                    "Write a concise BI insight in the same language as the user. "
                    "Ground every claim in the supplied query results. Use 2-4 sentences."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {"question": prompt, "dashboard": plan.title, "widgets": evidence},
                    ensure_ascii=False,
                    default=str,
                ),
            },
        ],
        text_format=Insight,
    )
    parsed = getattr(response, "output_parsed", None)
    if isinstance(parsed, Insight):
        return parsed.message
    return plan.message


def _call_llm(func):
    """Run an LLM-backed step and turn provider failures into LLMUnavailableError."""
    from openai import OpenAIError

    try:
        return func()
    except CopilotError:
        raise
    except OpenAIError as exc:
        logger.exception("OpenAI request failed")
        raise LLMUnavailableError(f"The language model request failed: {type(exc).__name__}") from exc
    except ValidationError as exc:
        logger.exception("Model returned an invalid structure")
        raise LLMUnavailableError("The language model returned an answer in an unexpected format") from exc


# ---------------------------------------------------------------------------
# Heuristic planning (no API key)
# ---------------------------------------------------------------------------

_NUMERIC_TYPE = re.compile(r"^(TINY|SMALL|MEDIUM|BIG)?INT|INTEGER|NUMERIC|DECIMAL|FLOAT|DOUBLE|REAL|MONEY", re.IGNORECASE)
_DATE_TYPE = re.compile(r"DATE|TIMESTAMP", re.IGNORECASE)
_TEXT_TYPE = re.compile(r"CHAR|TEXT|ENUM|STRING", re.IGNORECASE)


def _is_key_column(column: ColumnInfo) -> bool:
    name = column.name.lower()
    return column.primary_key or bool(column.foreign_key) or name == "id" or name.endswith("_id")


_PREFERRED_MEASURE = re.compile(r"revenue|sales|amount|total|price|cost|profit|value", re.IGNORECASE)


def _measure_columns(table: TableInfo) -> list[str]:
    measures = [
        column.name
        for column in table.columns
        if _NUMERIC_TYPE.search(column.type)
        and not _is_key_column(column)
        and not column.type.upper().startswith("TINYINT(1)")
    ]
    # Money-like columns make better headline metrics than counts or quantities.
    return sorted(measures, key=lambda name: 0 if _PREFERRED_MEASURE.search(name) else 1)


def _date_columns(table: TableInfo) -> list[str]:
    return [column.name for column in table.columns if _DATE_TYPE.search(column.type)]


def _text_columns(table: TableInfo) -> list[str]:
    return [column.name for column in table.columns if _TEXT_TYPE.search(column.type) and not _is_key_column(column)]


def _quote(name: str, kind: str) -> str:
    return exp.to_identifier(name, quoted=True).sql(dialect="postgres" if kind == "postgresql" else "mysql")


def heuristic_plan(source: DataSource) -> DashboardPlan:
    tables = source.schema.tables
    if not tables:
        raise CopilotError("No tables or views were found in the connected schema")

    fact = max(
        tables,
        key=lambda table: (bool(_measure_columns(table)), bool(_date_columns(table)), len(table.columns)),
    )
    kind = source.kind
    table_sql = _quote(fact.name, kind)
    measures = _measure_columns(fact)
    dates = _date_columns(fact)
    texts = _text_columns(fact)

    widgets: list[WidgetPlan] = [
        WidgetPlan(
            title=f"Rows in {fact.name}"[:90],
            description="Total records in the main table",
            chart_type="kpi",
            sql=f"SELECT COUNT(*) AS value FROM {table_sql}",
            value_field="value",
            number_format="compact",
        )
    ]

    if measures:
        metric = measures[0]
        widgets.append(
            WidgetPlan(
                title=f"Total {metric}"[:90],
                description=f"Sum of {metric} in {fact.name}"[:240],
                chart_type="kpi",
                sql=f"SELECT SUM({_quote(metric, kind)}) AS value FROM {table_sql}",
                value_field="value",
                number_format="compact",
            )
        )
        widgets.append(
            WidgetPlan(
                title=f"Average {metric}"[:90],
                description=f"Mean {metric} in {fact.name}"[:240],
                chart_type="kpi",
                sql=f"SELECT AVG({_quote(metric, kind)}) AS value FROM {table_sql}",
                value_field="value",
                number_format="decimal",
            )
        )

    if dates and measures:
        date_col = _quote(dates[0], kind)
        metric = _quote(measures[0], kind)
        bucket = _date_bucket(kind, date_col)
        widgets.append(
            WidgetPlan(
                title=f"{measures[0]} by month"[:90],
                description=f"Monthly total based on {dates[0]}"[:240],
                chart_type="line",
                sql=(
                    f"SELECT {bucket} AS period, SUM({metric}) AS total "
                    f"FROM {table_sql} WHERE {date_col} IS NOT NULL "
                    f"GROUP BY {bucket} ORDER BY period"
                ),
                x_field="period",
                y_fields=["total"],
                number_format="compact",
            )
        )

    if texts and measures:
        dimension = _quote(texts[0], kind)
        metric = _quote(measures[0], kind)
        widgets.append(
            WidgetPlan(
                title=f"Top {texts[0]}"[:90],
                description=f"Highest {measures[0]} by {texts[0]}"[:240],
                chart_type="bar",
                sql=(
                    f"SELECT {dimension} AS category, SUM({metric}) AS total "
                    f"FROM {table_sql} WHERE {dimension} IS NOT NULL "
                    f"GROUP BY {dimension} ORDER BY total DESC LIMIT 10"
                ),
                x_field="category",
                y_fields=["total"],
                number_format="compact",
            )
        )

    order_by = f" ORDER BY {_quote(dates[0], kind)} DESC" if dates else ""
    widgets.append(
        WidgetPlan(
            title=f"Sample from {fact.name}"[:90],
            description="Latest records for a quick look" if dates else "A few records for a quick look",
            chart_type="table",
            sql=f"SELECT * FROM {table_sql}{order_by} LIMIT 20",
        )
    )

    return DashboardPlan(
        title="Data Augmented Dashboard",
        message=(
            "Heuristic overview built from the schema because OPENAI_API_KEY is not configured. "
            "Every query passed the read-only SQL guard and shows live data."
        ),
        widgets=widgets[:8],
    )


def _date_bucket(kind: str, quoted_column: str) -> str:
    if kind == "postgresql":
        return f"DATE_TRUNC('month', {quoted_column})"
    return f"DATE_FORMAT({quoted_column}, '%Y-%m-01')"


def _short_db_error(exc: SQLAlchemyError) -> str:
    original: Any = getattr(exc, "orig", None) or exc
    first_line = str(original).strip().splitlines()[0] if str(original).strip() else type(exc).__name__
    return first_line[:300]
