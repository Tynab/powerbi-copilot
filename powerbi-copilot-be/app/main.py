import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import SQLAlchemyError

from .config import get_settings
from .copilot import CopilotError, LLMUnavailableError, answer_question, build_dashboard
from .datasources import (
    DataSourceNotAllowedError,
    DataSourceNotFoundError,
    registry,
    suggested_questions,
)
from .schemas import (
    CopilotQueryRequest,
    DashboardRequest,
    DashboardResponse,
    DataSourceConnectRequest,
    DataSourceConnectResponse,
    DataSourceSummary,
    MetaResponse,
)
from .sql_guard import UnsafeQueryError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("powerbi_copilot")
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    registry.clear()


app = FastAPI(title=settings.app_name, version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)


def _first_line(exc: BaseException) -> str:
    original = getattr(exc, "orig", None) or exc
    text = str(original).strip()
    return (text.splitlines()[0] if text else type(exc).__name__)[:300]


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/meta", response_model=MetaResponse)
def meta() -> MetaResponse:
    current = get_settings()
    return MetaResponse(app_name=current.app_name, model=current.openai_model, copilot_mode=current.copilot_mode)


@app.post("/api/datasources/connect", response_model=DataSourceConnectResponse)
def connect_datasource(request: DataSourceConnectRequest) -> DataSourceConnectResponse:
    try:
        source = registry.add(request)
    except DataSourceNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        logger.warning("Data source connection failed: %s", _first_line(exc))
        raise HTTPException(status_code=422, detail=f"Could not connect to data source: {_first_line(exc)}") from exc
    except Exception as exc:
        logger.exception("Data source connection failed")
        raise HTTPException(status_code=422, detail=f"Could not connect to data source: {_first_line(exc)}") from exc
    return DataSourceConnectResponse(
        connection_id=source.id,
        status="connected",
        schema=source.schema,
        suggested_questions=suggested_questions(source.schema),
    )


@app.get("/api/datasources/{connection_id}", response_model=DataSourceSummary)
def get_datasource(connection_id: str) -> DataSourceSummary:
    try:
        return registry.summary(connection_id)
    except DataSourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/datasources/{connection_id}", status_code=204)
def delete_datasource(connection_id: str) -> Response:
    if not registry.remove(connection_id):
        raise HTTPException(status_code=404, detail="Unknown or expired data source connection.")
    return Response(status_code=204)


def _run(action, connection_id: str, label: str) -> DashboardResponse:
    try:
        source = registry.get(connection_id)
        return action(source)
    except DataSourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LLMUnavailableError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (CopilotError, UnsafeQueryError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        logger.warning("%s failed: %s", label, _first_line(exc))
        raise HTTPException(status_code=422, detail=f"Database error: {_first_line(exc)}") from exc
    except Exception as exc:
        logger.exception("%s failed", label)
        raise HTTPException(status_code=500, detail=f"{label} failed unexpectedly. Check the backend logs.") from exc


@app.post("/api/dashboard/generate", response_model=DashboardResponse)
def generate_dashboard(request: DashboardRequest) -> DashboardResponse:
    return _run(lambda source: build_dashboard(source, request.objective), request.connection_id, "Dashboard generation")


@app.post("/api/copilot/query", response_model=DashboardResponse)
def copilot_query(request: CopilotQueryRequest) -> DashboardResponse:
    return _run(lambda source: answer_question(source, request.prompt), request.connection_id, "Copilot query")
