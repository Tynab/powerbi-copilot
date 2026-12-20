from types import SimpleNamespace

import pytest
from openai import OpenAIError

from app import copilot
from app.config import get_settings
from app.copilot import (
    Answer,
    CopilotError,
    LLMUnavailableError,
    Relevance,
    SQLDraft,
    answer_question,
    build_dashboard,
    choose_visual,
    heuristic_dashboard,
    heuristic_plan,
    run_plan,
)
from app.datasources import DataSource
from app.schemas import DashboardPlan, WidgetPlan


def use_openai(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    get_settings.cache_clear()


# --- heuristic mode -----------------------------------------------------------


def test_heuristic_plan_picks_fact_table_and_skips_key_columns(sqlite_source: DataSource):
    plan = heuristic_plan(sqlite_source)
    sqls = [widget.sql for widget in plan.widgets]
    assert all('"orders"' in sql for sql in sqls)
    assert any('SUM("amount")' in sql for sql in sqls)
    assert not any('"customer_id")' in sql or 'AVG("id")' in sql for sql in sqls)
    chart_types = [widget.chart_type for widget in plan.widgets]
    assert chart_types.count("kpi") == 3
    assert "line" in chart_types and "bar" in chart_types and "table" in chart_types


def test_heuristic_dashboard_runs_every_widget_on_live_data(sqlite_source: DataSource):
    response = heuristic_dashboard(sqlite_source)
    assert response.mode == "heuristic"
    assert response.warnings == []
    by_title = {widget.title: widget for widget in response.widgets}
    assert by_title["Rows in orders"].data == [{"value": 5}]
    assert by_title["Total amount"].data[0]["value"] == pytest.approx(525.75)
    trend = by_title["amount by month"]
    assert [row["period"] for row in trend.data] == ["2026-01-01", "2026-02-01", "2026-03-01"]
    top = by_title["Top region"]
    assert top.data[0] == {"category": "North", "total": pytest.approx(320.5)}
    sample = by_title["Sample from orders"]
    assert len(sample.data) == 5 and sample.data[0]["created_at"] == "2026-03-28"


def test_heuristic_plan_quotes_identifiers(sqlite_source: DataSource):
    tables = [
        table.model_copy(update={"name": "Order Lines"}) if table.name == "orders" else table
        for table in sqlite_source.schema.tables
    ]
    odd = DataSource(
        id="odd",
        kind="postgresql",
        database="sales",
        schema_name=None,
        engine=sqlite_source.engine,
        schema=sqlite_source.schema.model_copy(update={"tables": tables}),
    )
    assert all('"Order Lines"' in widget.sql for widget in heuristic_plan(odd).widgets)


def test_heuristic_plan_uses_backticks_for_mysql(sqlite_source: DataSource):
    mysql_source = DataSource(
        id="x",
        kind="mysql",
        database="sales",
        schema_name=None,
        engine=sqlite_source.engine,
        schema=sqlite_source.schema.model_copy(update={"dialect": "mysql"}),
    )
    plan = heuristic_plan(mysql_source)
    assert any("DATE_FORMAT(`created_at`, '%Y-%m-01')" in widget.sql for widget in plan.widgets)
    assert all("`orders`" in widget.sql for widget in plan.widgets)


def test_heuristic_plan_needs_tables(sqlite_source: DataSource):
    empty = DataSource(
        id="empty",
        kind="postgresql",
        database="x",
        schema_name=None,
        engine=sqlite_source.engine,
        schema=sqlite_source.schema.model_copy(update={"tables": []}),
    )
    with pytest.raises(CopilotError):
        heuristic_plan(empty)


def test_question_without_key_falls_back_to_heuristic(sqlite_source: DataSource):
    response = answer_question(sqlite_source, "Doanh thu theo vùng?")
    assert response.mode == "heuristic"
    assert "OPENAI_API_KEY" in response.message
    assert response.widgets


def test_dashboard_without_key_is_heuristic(sqlite_source: DataSource):
    assert build_dashboard(sqlite_source).mode == "heuristic"


def test_run_plan_turns_bad_widgets_into_warnings(sqlite_source: DataSource):
    plan = DashboardPlan(
        title="Mixed",
        message="Mixed plan",
        widgets=[
            WidgetPlan(title="Good", chart_type="kpi", sql="SELECT COUNT(*) AS value FROM orders"),
            WidgetPlan(title="Unsafe", chart_type="table", sql="DELETE FROM orders WHERE id > 0"),
            WidgetPlan(title="Broken", chart_type="table", sql="SELECT missing_column FROM orders"),
        ],
    )
    widgets, warnings = run_plan(sqlite_source, plan)
    assert [widget.title for widget in widgets] == ["Good"]
    assert len(warnings) == 2
    assert warnings[0].startswith("Unsafe:")
    assert warnings[1].startswith("Broken:")


# --- choosing visuals ---------------------------------------------------------


def test_choose_visual_kpi():
    plan = choose_visual([{"total": 10}], "SELECT 1")
    assert plan.chart_type == "kpi" and plan.value_field == "total"


def test_choose_visual_bar_uses_text_dimension_even_if_numeric_comes_first():
    rows = [{"total": 10, "region": "North"}, {"total": 5, "region": "South"}]
    plan = choose_visual(rows, "SELECT 1")
    assert plan.chart_type == "bar"
    assert plan.x_field == "region" and plan.y_fields == ["total"]


def test_choose_visual_line_for_dates():
    rows = [{"month": "2026-01-01", "revenue": 1.5}, {"month": "2026-02-01", "revenue": 2.0}]
    assert choose_visual(rows, "SELECT 1").chart_type == "line"


def test_choose_visual_table_for_text_only():
    rows = [{"name": "An", "city": "Hue"}, {"name": "Binh", "city": "Hanoi"}]
    assert choose_visual(rows, "SELECT 1").chart_type == "table"


# --- OpenAI dashboard plan ----------------------------------------------------


def test_openai_dashboard_runs_plan_and_adds_insight(monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource):
    use_openai(monkeypatch)
    plan = DashboardPlan(
        title="Sales",
        message="Plan message",
        widgets=[
            WidgetPlan(title="Orders", chart_type="kpi", sql="SELECT COUNT(*) AS value FROM orders"),
            WidgetPlan(title="Bad", chart_type="table", sql="SELECT * FROM secrets"),
        ],
    )
    monkeypatch.setattr(copilot, "_openai_plan", lambda source, prompt: plan)
    monkeypatch.setattr(copilot, "_openai_insight", lambda prompt, plan, widgets: "5 orders so far.")
    response = build_dashboard(sqlite_source, "overview")
    assert response.mode == "openai"
    assert response.message == "5 orders so far."
    assert [widget.title for widget in response.widgets] == ["Orders"]
    assert response.warnings and "Unknown table" in response.warnings[0]


def test_openai_dashboard_keeps_plan_message_when_insight_fails(
    monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource
):
    use_openai(monkeypatch)
    plan = DashboardPlan(
        title="Sales",
        message="Plan message",
        widgets=[WidgetPlan(title="Orders", chart_type="kpi", sql="SELECT COUNT(*) AS value FROM orders")],
    )
    monkeypatch.setattr(copilot, "_openai_plan", lambda source, prompt: plan)

    def boom(*_args):
        raise OpenAIError("down")

    monkeypatch.setattr(copilot, "_openai_insight", boom)
    assert build_dashboard(sqlite_source).message == "Plan message"


def test_openai_dashboard_fails_when_no_widget_runs(monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource):
    use_openai(monkeypatch)
    plan = DashboardPlan(
        title="Sales",
        message="Plan",
        widgets=[WidgetPlan(title="Bad", chart_type="table", sql="SELECT * FROM secrets")],
    )
    monkeypatch.setattr(copilot, "_openai_plan", lambda source, prompt: plan)
    with pytest.raises(CopilotError, match="None of the generated queries"):
        build_dashboard(sqlite_source)


def test_provider_errors_become_llm_unavailable(monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource):
    use_openai(monkeypatch)

    def boom(*_args):
        raise OpenAIError("connection refused")

    monkeypatch.setattr(copilot, "_openai_plan", boom)
    with pytest.raises(LLMUnavailableError):
        build_dashboard(sqlite_source)


# --- LangGraph question workflow ----------------------------------------------


class FakeChatModel:
    """Stands in for ChatOpenAI: returns scripted answers per output model."""

    def __init__(self, script: dict[type, list]):
        self.script = script
        self.prompts: list[str] = []

    def with_structured_output(self, model: type):
        def invoke(prompt: str):
            self.prompts.append(prompt)
            return self.script[model].pop(0)

        return SimpleNamespace(invoke=invoke)


def install_fake_model(monkeypatch: pytest.MonkeyPatch, script: dict[type, list]) -> FakeChatModel:
    use_openai(monkeypatch)
    fake = FakeChatModel(script)
    monkeypatch.setattr(copilot, "_chat_model", lambda: fake)
    return fake


def test_question_graph_happy_path(monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource):
    install_fake_model(
        monkeypatch,
        {
            Relevance: [Relevance(relevance="relevant")],
            SQLDraft: [
                SQLDraft(sql_query="SELECT region, SUM(amount) AS revenue FROM orders GROUP BY region ORDER BY region")
            ],
            Answer: [Answer(title="Doanh thu theo vùng", message="North dẫn đầu.")],
        },
    )
    response = answer_question(sqlite_source, "Doanh thu theo vùng?")
    assert response.mode == "openai"
    assert response.title == "Doanh thu theo vùng"
    widget = response.widgets[0]
    assert widget.chart_type == "bar"
    assert widget.x_field == "region" and widget.y_fields == ["revenue"]
    assert widget.sql.endswith("LIMIT 500")
    assert [row["region"] for row in widget.data] == ["Central", "North", "South"]


def test_question_graph_repairs_bad_sql(monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource):
    fake = install_fake_model(
        monkeypatch,
        {
            Relevance: [Relevance(relevance="relevant")],
            SQLDraft: [
                SQLDraft(sql_query="SELECT * FROM sales_orders"),
                SQLDraft(sql_query="SELECT COUNT(*) AS total FROM orders"),
            ],
            Answer: [Answer(title="Orders", message="There are 5 orders.")],
        },
    )
    response = answer_question(sqlite_source, "How many orders?")
    assert response.widgets[0].chart_type == "kpi"
    assert response.widgets[0].data == [{"total": 5}]
    assert any("Unknown table" in prompt for prompt in fake.prompts)


def test_question_graph_gives_up_after_repairs(monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource):
    install_fake_model(
        monkeypatch,
        {
            Relevance: [Relevance(relevance="relevant")],
            SQLDraft: [SQLDraft(sql_query="DELETE FROM orders WHERE 1 = 1")] * 3,
            Answer: [],
        },
    )
    response = answer_question(sqlite_source, "Delete everything")
    assert response.widgets == []
    assert "3 lần" in response.message
    assert "không liên quan" not in response.message


def test_question_graph_unrelated_question(monkeypatch: pytest.MonkeyPatch, sqlite_source: DataSource):
    install_fake_model(monkeypatch, {Relevance: [Relevance(relevance="not_relevant")]})
    response = answer_question(sqlite_source, "Thời tiết hôm nay?")
    assert response.widgets == []
    assert "không trả lời được" in response.message
