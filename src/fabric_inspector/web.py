"""Local read-only HTTP dashboard."""

import hmac
import secrets
from pathlib import Path
from typing import Any, Literal, cast
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from fabric_inspector.composition import ApplicationServices, build_services
from fabric_inspector.errors import (
    CapabilityUnavailableError,
    LimitExceededError,
    PathSecurityError,
    ResourceNotFoundError,
    SqlExecutionError,
    SqlValidationError,
    UnsupportedFileError,
)
from fabric_inspector.logging import configure_logging, get_logger
from fabric_inspector.models import (
    DashboardData,
    ErrorPayload,
    GraphExportInput,
    GraphQueryInput,
    GraphScanInput,
    GraphSearchInput,
    OneLakeListInput,
    OneLakePathInput,
    ProcessDefinition,
    ProcessRunsData,
    ProcessRunsInput,
    SqlCatalogInput,
    SqlConnectionInput,
    SqlObjectInput,
    SqlProfileInput,
    SqlQueryInput,
    SqlSampleInput,
    SqlTableAuditInput,
    ToolResponse,
    WebOneLakeFileInfoData,
    WebOneLakeListData,
    WebSessionData,
)
from fabric_inspector.responses import failure, success
from fabric_inspector.settings import Settings

ASSET_DIRECTORY = Path(__file__).with_name("web_assets")
SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
        "script-src 'self'; style-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
PROTECTED_POST_PATHS = {
    "/api/sql/health",
    "/api/sql/catalog",
    "/api/sql/describe",
    "/api/sql/sample",
    "/api/sql/profile",
    "/api/sql/audit-table",
    "/api/sql/validate",
    "/api/sql/query",
    "/api/process/runs",
    "/api/onelake/inspect-parquet",
    "/api/onelake/inspect-delta",
    "/api/fabric/scan",
    "/api/graph/search",
    "/api/graph/neighborhood",
    "/api/graph/export",
}


def _json_response(
    response: ToolResponse[Any],
    *,
    status_code: int,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=response.model_dump(mode="json"),
    )


def _error_status(error: Exception) -> int:
    if isinstance(error, ResourceNotFoundError):
        return 404
    if isinstance(error, CapabilityUnavailableError):
        return 503
    if isinstance(error, SqlExecutionError):
        return 502
    if isinstance(
        error,
        (
            LimitExceededError,
            PathSecurityError,
            SqlValidationError,
            UnsupportedFileError,
        ),
    ):
        return 400
    return 500


def _error_response(error: Exception) -> JSONResponse:
    return _json_response(
        failure(error, event="dashboard_request_error"),
        status_code=_error_status(error),
    )


def _request_error(code: str, message: str, status_code: int) -> JSONResponse:
    response = ToolResponse[Any](
        status="error",
        error=ErrorPayload(
            code=code,
            message=message,
            correlation_id=str(uuid4()),
        ),
    )
    return _json_response(response, status_code=status_code)


def _with_security_headers(response: Any) -> Any:
    for name, value in SECURITY_HEADERS.items():
        response.headers[name] = value
    return response


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create a localhost-only dashboard application."""
    services = build_services(settings)
    configure_logging(services.settings.log_level)
    app = FastAPI(
        title="fabric-inspector dashboard",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.services = services
    app.state.csrf_token = secrets.token_urlsafe(32)
    app.mount("/assets", StaticFiles(directory=ASSET_DIRECTORY), name="assets")

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: Any) -> Any:
        host = request.headers.get("host", "")
        hostname = host.rsplit(":", maxsplit=1)[0].strip("[]").casefold()
        if hostname not in {"127.0.0.1", "localhost", "::1", "testserver"}:
            return _with_security_headers(
                _request_error("invalid_host", "HTTP host is not allowed", 400)
            )
        if request.method == "POST" and request.url.path in PROTECTED_POST_PATHS:
            content_type = request.headers.get("content-type", "").split(";", maxsplit=1)[0]
            if content_type.casefold() != "application/json":
                return _with_security_headers(
                    _request_error(
                        "invalid_content_type",
                        "API requests require application/json",
                        415,
                    )
                )
            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    request_size = int(content_length)
                except ValueError:
                    return _with_security_headers(
                        _request_error(
                            "invalid_content_length",
                            "Content-Length is invalid",
                            400,
                        )
                    )
                if request_size > 65_536:
                    return _with_security_headers(
                        _request_error("request_too_large", "Request body is too large", 413)
                    )
            origin = request.headers.get("origin")
            if origin and origin not in {
                f"http://{host}",
                "http://testserver",
            }:
                return _with_security_headers(
                    _request_error("invalid_origin", "HTTP origin is not allowed", 403)
                )
            supplied_token = request.headers.get("x-fabric-inspector-csrf", "")
            if not hmac.compare_digest(supplied_token, request.app.state.csrf_token):
                return _with_security_headers(
                    _request_error("csrf_failed", "Request token is invalid", 403)
                )
        response = await call_next(request)
        return _with_security_headers(response)

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        _request: Request,
        _error: RequestValidationError,
    ) -> JSONResponse:
        response = ToolResponse[Any](
            status="error",
            error=ErrorPayload(
                code="validation_error",
                message="Invalid request parameters",
                correlation_id=str(uuid4()),
            ),
        )
        return _json_response(response, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        if request.url.path.startswith("/api/"):
            response = ToolResponse[Any](
                status="error",
                error=ErrorPayload(
                    code="method_not_allowed" if error.status_code == 405 else "http_error",
                    message=(
                        "HTTP method is not allowed"
                        if error.status_code == 405
                        else "HTTP resource was not found"
                    ),
                    correlation_id=str(uuid4()),
                ),
            )
            return _json_response(response, status_code=error.status_code)
        return JSONResponse(status_code=error.status_code, content={"detail": "Not found"})

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(ASSET_DIRECTORY / "index.html")

    @app.get("/api/session", response_model=ToolResponse[WebSessionData])
    def web_session(request: Request) -> ToolResponse[Any]:
        return success(WebSessionData(csrf_token=request.app.state.csrf_token))

    @app.get("/api/dashboard", response_model=ToolResponse[DashboardData])
    def dashboard_data(request: Request) -> ToolResponse[Any] | JSONResponse:
        runtime = _services(request)
        try:
            return success(
                DashboardData(
                    health=runtime.system.health(),
                    config=runtime.system.safe_config(),
                    connections=runtime.system.connections(),
                    onelake=runtime.onelake.status(),
                )
            )
        except Exception as exc:
            return _error_response(exc)

    @app.get("/api/process/definition", response_model=ToolResponse[ProcessDefinition])
    def process_definition(request: Request) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).process.definition())
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/process/runs", response_model=ToolResponse[ProcessRunsData])
    def process_runs(
        request: Request,
        payload: ProcessRunsInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).process.runs(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.get("/api/onelake/list", response_model=ToolResponse[WebOneLakeListData])
    def onelake_list(
        request: Request,
        path: str = "",
        limit: int = Query(default=50, ge=1, le=200),
        extensions: str | None = None,
        availability: Literal["local", "placeholder", "unknown"] | None = None,
    ) -> ToolResponse[Any] | JSONResponse:
        runtime = _services(request)
        extension_list = (
            [item.strip() for item in extensions.split(",") if item.strip()] if extensions else None
        )
        try:
            result = runtime.onelake.list_entries(
                OneLakeListInput(
                    path=path,
                    recursive=False,
                    max_depth=0,
                    max_results=limit,
                    extensions=extension_list,
                    availability=availability,
                )
            )
            return success(
                WebOneLakeListData(
                    path=result.path,
                    entries=result.entries,
                    truncated=result.truncated,
                )
            )
        except Exception as exc:
            return _error_response(exc)

    @app.get("/api/onelake/info", response_model=ToolResponse[WebOneLakeFileInfoData])
    def onelake_info(request: Request, path: str) -> ToolResponse[Any] | JSONResponse:
        runtime = _services(request)
        try:
            result = runtime.onelake.file_info(path)
            return success(WebOneLakeFileInfoData(entry=result.entry))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/onelake/inspect-parquet", response_model=ToolResponse[Any])
    def onelake_inspect_parquet(
        request: Request,
        payload: OneLakePathInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).onelake.inspect_parquet(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/onelake/inspect-delta", response_model=ToolResponse[Any])
    def onelake_inspect_delta(
        request: Request,
        payload: OneLakePathInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).onelake.inspect_delta(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/health", response_model=ToolResponse[Any])
    def sql_health(
        request: Request,
        payload: SqlConnectionInput,
    ) -> ToolResponse[Any] | JSONResponse:
        del payload
        try:
            return success(_services(request).sql.health())
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/catalog", response_model=ToolResponse[Any])
    def sql_catalog(
        request: Request,
        payload: SqlCatalogInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).sql.catalog(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/describe", response_model=ToolResponse[Any])
    def sql_describe(
        request: Request,
        payload: SqlObjectInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).sql.describe(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/sample", response_model=ToolResponse[Any])
    def sql_sample(
        request: Request,
        payload: SqlSampleInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).sql.sample(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/profile", response_model=ToolResponse[Any])
    def sql_profile(
        request: Request,
        payload: SqlProfileInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).sql.profile(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/audit-table", response_model=ToolResponse[Any])
    def sql_audit_table(
        request: Request,
        payload: SqlTableAuditInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).sql.audit_table(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/validate", response_model=ToolResponse[Any])
    def sql_validate(
        request: Request,
        payload: SqlQueryInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).sql.validate(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/sql/query", response_model=ToolResponse[Any])
    def sql_query(
        request: Request,
        payload: SqlQueryInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).sql.query(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/fabric/scan", response_model=ToolResponse[Any])
    def fabric_scan(
        request: Request,
        payload: GraphScanInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).graph.scan_workspace(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/graph/search", response_model=ToolResponse[Any])
    def graph_search(
        request: Request,
        payload: GraphSearchInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).graph.search(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/graph/neighborhood", response_model=ToolResponse[Any])
    def graph_neighborhood(
        request: Request,
        payload: GraphQueryInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).graph.impact(payload))
        except Exception as exc:
            return _error_response(exc)

    @app.post("/api/graph/export", response_model=ToolResponse[Any])
    def graph_export(
        request: Request,
        payload: GraphExportInput,
    ) -> ToolResponse[Any] | JSONResponse:
        try:
            return success(_services(request).graph.export(payload))
        except Exception as exc:
            return _error_response(exc)

    return app


def _services(request: Request) -> ApplicationServices:
    return cast(ApplicationServices, request.app.state.services)


def run() -> None:
    """Run the local dashboard on loopback only."""
    settings = Settings()
    configure_logging(settings.log_level)
    get_logger().info(
        "dashboard_starting",
        url=f"http://127.0.0.1:{settings.web_port}",
    )
    uvicorn.run(
        create_app(settings),
        host="127.0.0.1",
        port=settings.web_port,
        access_log=False,
        log_config=None,
    )
