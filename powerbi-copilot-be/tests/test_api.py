import pytest
from fastapi.testclient import TestClient

from app import copilot
from app.config import get_settings
from app.copilot import LLMUnavailableError
from app.datasources import DataSource
from app.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def connect_payload(**overrides) -> dict:
    payload = {
        "kind": "postgresql",
        "host": "127.0.0.1",
        "port": 1,
        "database": "analytics",
        "username": "reader",
        "password": "secret",
        "use_ssl": False,
    }
    payload.update(overrides)
    return payload


def test_health(client: TestClient):
    assert client.get("/health").json() == {"status": "ok"}


def test_meta_reports_heuristic_mode_without_key(client: TestClient):
    body = client.get("/api/meta").json()
    assert body["copilot_mode"] == "heuristic"


def test_meta_reports_openai_mode_with_key(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    get_settings.cache_clear()
    assert client.get("/api/meta").json()["copilot_mode"] == "openai"


def test_connect_validates_input(client: TestClient):
    response = client.post("/api/datasources/connect", json=connect_payload(port=70000))
    assert response.status_code == 422


def test_connect_failure_is_reported_without_password(client: TestClient):
    response = client.post("/api/datasources/connect", json=connect_payload())
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail.startswith("Could not connect to data source")
    assert "secret" not in detail


def test_connect_respects_host_allow_list(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ALLOWED_DB_HOSTS", "db.internal, warehouse.example.com")
    get_settings.cache_clear()
    response = client.post("/api/datasources/connect", json=connect_payload(host="10.0.0.5"))
    assert response.status_code == 403


def test_connection_list_is_not_exposed(client: TestClient, sqlite_source: DataSource):
    assert client.get("/api/datasources").status_code in (404, 405)


def test_datasource_summary_and_delete(client: TestClient, sqlite_source: DataSource):
    summary = client.get(f"/api/datasources/{sqlite_source.id}")
    assert summary.status_code == 200
    assert summary.json()["table_count"] == 2

    assert client.delete(f"/api/datasources/{sqlite_source.id}").status_code == 204
    assert client.get(f"/api/datasources/{sqlite_source.id}").status_code == 404
    assert client.delete(f"/api/datasources/{sqlite_source.id}").status_code == 404


def test_dashboard_unknown_connection_is_404(client: TestClient):
    response = client.post("/api/dashboard/generate", json={"connection_id": "nope"})
    assert response.status_code == 404
    assert "connect again" in response.json()["detail"]


def test_dashboard_generate_heuristic(client: TestClient, sqlite_source: DataSource):
    response = client.post("/api/dashboard/generate", json={"connection_id": sqlite_source.id})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "heuristic"
    assert body["schema"]["database"] == "sales"
    assert len(body["widgets"]) == 6
    assert body["warnings"] == []


def test_copilot_query_without_key(client: TestClient, sqlite_source: DataSource):
    response = client.post(
        "/api/copilot/query", json={"connection_id": sqlite_source.id, "prompt": "Doanh thu theo tháng"}
    )
    assert response.status_code == 200
    assert "OPENAI_API_KEY" in response.json()["message"]


def test_copilot_query_rejects_short_prompt(client: TestClient, sqlite_source: DataSource):
    response = client.post("/api/copilot/query", json={"connection_id": sqlite_source.id, "prompt": "  a "})
    assert response.status_code == 422


def test_llm_outage_is_502(client: TestClient, sqlite_source: DataSource, monkeypatch: pytest.MonkeyPatch):
    def boom(source, prompt):
        raise LLMUnavailableError("The language model request failed: APIConnectionError")

    monkeypatch.setattr("app.main.answer_question", boom)
    response = client.post("/api/copilot/query", json={"connection_id": sqlite_source.id, "prompt": "revenue?"})
    assert response.status_code == 502


def test_unexpected_errors_do_not_leak_details(
    client: TestClient, sqlite_source: DataSource, monkeypatch: pytest.MonkeyPatch
):
    def boom(source, objective):
        raise RuntimeError("internal path /srv/secret.txt")

    monkeypatch.setattr("app.main.build_dashboard", boom)
    response = client.post("/api/dashboard/generate", json={"connection_id": sqlite_source.id})
    assert response.status_code == 500
    assert "/srv/secret.txt" not in response.json()["detail"]


def test_cors_allows_configured_frontend(client: TestClient):
    response = client.options(
        "/api/meta",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_copilot_module_is_importable_without_network():
    assert copilot.DEFAULT_OBJECTIVE


def test_api_key_is_required_when_configured(
    client: TestClient, sqlite_source: DataSource, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("APP_API_KEY", "s3cret-key")
    get_settings.cache_clear()
    assert client.get("/api/meta").json()["auth_required"] is True
    assert client.get("/health").status_code == 200

    url = f"/api/datasources/{sqlite_source.id}"
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get(url, headers={"X-API-Key": "s3cret-key"}).status_code == 200
    response = client.post("/api/dashboard/generate", json={"connection_id": sqlite_source.id})
    assert response.status_code == 401


def test_no_api_key_needed_by_default(client: TestClient, sqlite_source: DataSource):
    assert client.get("/api/meta").json()["auth_required"] is False
    assert client.get(f"/api/datasources/{sqlite_source.id}").status_code == 200


def test_busy_copilot_is_429(client: TestClient, sqlite_source: DataSource, monkeypatch: pytest.MonkeyPatch):
    from app.copilot import LLMBusyError

    def busy(source, prompt):
        raise LLMBusyError("busy")

    monkeypatch.setattr("app.main.answer_question", busy)
    response = client.post("/api/copilot/query", json={"connection_id": sqlite_source.id, "prompt": "revenue?"})
    assert response.status_code == 429
    assert response.headers["retry-after"] == "5"


def test_connect_rejects_link_local_host(client: TestClient):
    response = client.post("/api/datasources/connect", json=connect_payload(host="169.254.169.254"))
    assert response.status_code == 403


def test_connect_rejects_mysql_schema_mismatch(client: TestClient):
    payload = connect_payload(kind="mysql", port=3306, schema_name="other_db")
    assert client.post("/api/datasources/connect", json=payload).status_code == 422
