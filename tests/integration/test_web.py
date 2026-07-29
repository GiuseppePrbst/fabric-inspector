"""Local dashboard HTTP tests with synthetic OneLake data."""

from pathlib import Path

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
from fastapi.testclient import TestClient

from fabric_inspector.settings import Settings
from fabric_inspector.web import create_app


def make_client(root: Path) -> TestClient:
    settings = Settings(
        environment="test",
        onelake_local_path_windows=root,
        tenant_id="private-tenant",
        client_id="private-client",
        workspace_name_allowlist="Synthetic Workspace",
        sql_server="private-server",
        sql_database="private-database",
        db_path=root / "cache.duckdb",
        sql_audit_path=root / "audit.jsonl",
    )
    return TestClient(create_app(settings))


def make_synthetic_delta(root: Path) -> None:
    log = root / "_delta_log"
    log.mkdir(parents=True)
    log.joinpath("00000000000000000000.json").write_text(
        "\n".join(
            (
                '{"protocol":{"minReaderVersion":1,"minWriterVersion":2}}',
                '{"metaData":{"id":"00000000-0000-0000-0000-000000000001",'
                '"format":{"provider":"parquet","options":{}},'
                '"schemaString":"{\\"type\\":\\"struct\\",\\"fields\\":[{\\"name\\":\\"id\\",'
                '\\"type\\":\\"long\\",\\"nullable\\":true,\\"metadata\\":{}}]}",'
                '"partitionColumns":[],"configuration":{},"createdTime":0}}',
                '{"add":{"path":"part-00000.parquet","partitionValues":{},"size":1,'
                '"modificationTime":0,"dataChange":true}}',
            )
        ),
        encoding="utf-8",
    )


def test_dashboard_is_local_safe_snapshot(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/api/dashboard")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["data"]["health"]["status"] == "healthy"
    assert payload["data"]["onelake"]["status"] == "available"
    serialized = response.text
    assert "private-tenant" not in serialized
    assert "private-client" not in serialized
    assert "private-server" not in serialized
    assert "private-database" not in serialized
    assert str(tmp_path) not in serialized
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_dashboard_and_assets_are_served_without_external_dependencies(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        page = client.get("/")
        script = client.get("/assets/app.js")
        stylesheet = client.get("/assets/styles.css")

    assert page.status_code == 200
    assert "Fabric Inspector" in page.text
    assert 'id="sort-direction"' in page.text
    assert "Ascendente" in page.text
    assert "Descendente" in page.text
    assert 'id="availability-filter"' in page.text
    assert ">Capacidades<" not in page.text
    assert "https://" not in page.text
    assert script.status_code == 200
    assert "renderCapabilities" not in script.text
    assert "innerHTML" not in script.text
    assert "localStorage" not in script.text
    assert stylesheet.status_code == 200


def test_columnar_inspection_is_csrf_protected_and_never_returns_rows(
    tmp_path: Path,
) -> None:
    pq.write_table(
        pa.table({"id": [1], "private_value": ["raw-secret-value"]}),
        tmp_path / "synthetic.parquet",
    )
    make_synthetic_delta(tmp_path / "synthetic_delta")

    with make_client(tmp_path) as client:
        missing_token = client.post(
            "/api/onelake/inspect-parquet",
            json={"path": "synthetic.parquet"},
        )
        token = client.get("/api/session").json()["data"]["csrf_token"]
        headers = {"X-Fabric-Inspector-CSRF": token}
        parquet = client.post(
            "/api/onelake/inspect-parquet",
            json={"path": "synthetic.parquet"},
            headers=headers,
        )
        delta = client.post(
            "/api/onelake/inspect-delta",
            json={"path": "synthetic_delta"},
            headers=headers,
        )

    assert missing_token.status_code == 403
    assert parquet.status_code == 200
    assert parquet.json()["data"]["row_count"] == 1
    assert delta.status_code == 200
    assert delta.json()["data"]["active_file_count"] == 1
    serialized = parquet.text + delta.text
    assert "raw-secret-value" not in serialized
    assert str(tmp_path) not in serialized


def test_onelake_list_is_bounded_filtered_and_hides_root(tmp_path: Path) -> None:
    (tmp_path / "folder").mkdir()
    (tmp_path / "data.csv").write_text("id\n1\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("notes", encoding="utf-8")

    with make_client(tmp_path) as client:
        response = client.get(
            "/api/onelake/list",
            params={"path": "", "limit": 50, "extensions": ".csv"},
        )

    assert response.status_code == 200
    data = response.json()["data"]
    assert "root" not in data
    assert {entry["path"] for entry in data["entries"]} == {"folder", "data.csv"}
    assert str(tmp_path) not in response.text


def test_onelake_list_filters_local_availability(tmp_path: Path) -> None:
    (tmp_path / "folder").mkdir()
    (tmp_path / "data.csv").write_text("id\n1\n", encoding="utf-8")

    with make_client(tmp_path) as client:
        response = client.get(
            "/api/onelake/list",
            params={"availability": "local"},
        )
        invalid = client.get(
            "/api/onelake/list",
            params={"availability": "remote"},
        )

    assert response.status_code == 200
    assert {entry["availability"] for entry in response.json()["data"]["entries"]} == {"local"}
    assert invalid.status_code == 422


def test_onelake_info_returns_metadata_without_root(tmp_path: Path) -> None:
    (tmp_path / "data.csv").write_text("id\n1\n", encoding="utf-8")

    with make_client(tmp_path) as client:
        response = client.get("/api/onelake/info", params={"path": "data.csv"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert "root" not in data
    assert data["entry"]["path"] == "data.csv"
    assert data["entry"]["kind"] == "file"


def test_onelake_traversal_returns_safe_error(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/api/onelake/info", params={"path": "../secret.txt"})

    assert response.status_code == 400
    payload = response.json()
    assert payload["status"] == "error"
    assert payload["error"]["code"] == "path_security_error"
    assert "traceback" not in response.text.casefold()


def test_invalid_limit_is_structured_and_write_methods_are_blocked(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        invalid = client.get("/api/onelake/list", params={"limit": 201})
        write = client.post("/api/dashboard")

    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"
    assert write.status_code == 405
    assert write.json()["error"]["code"] == "method_not_allowed"


def test_sql_validation_requires_ephemeral_csrf_and_never_connects(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        session = client.get("/api/session").json()["data"]
        missing_token = client.post(
            "/api/sql/validate",
            json={"query": "SELECT 1 AS id"},
        )
        allowed = client.post(
            "/api/sql/validate",
            json={"query": "SELECT 1 AS id"},
            headers={"X-Fabric-Inspector-CSRF": session["csrf_token"]},
        )

    assert missing_token.status_code == 403
    assert missing_token.json()["error"]["code"] == "csrf_failed"
    assert missing_token.headers["cache-control"] == "no-store"
    assert allowed.status_code == 200
    assert allowed.json()["data"]["allowed"] is True
    assert "TOP 1000" in allowed.json()["data"]["normalized_query"]


def test_sql_destructive_statement_is_rejected_before_driver(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        token = client.get("/api/session").json()["data"]["csrf_token"]
        response = client.post(
            "/api/sql/query",
            json={"query": "DROP TABLE dbo.synthetic_table"},
            headers={"X-Fabric-Inspector-CSRF": token},
        )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "sql_validation_error"
    assert "traceback" not in response.text.casefold()


def test_sql_get_and_cross_origin_requests_are_blocked(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        token = client.get("/api/session").json()["data"]["csrf_token"]
        get_request = client.get("/api/sql/query")
        cross_origin = client.post(
            "/api/sql/validate",
            json={"query": "SELECT 1"},
            headers={
                "X-Fabric-Inspector-CSRF": token,
                "Origin": "https://example.invalid",
            },
        )

    assert get_request.status_code == 405
    assert cross_origin.status_code == 403
    assert cross_origin.json()["error"]["code"] == "invalid_origin"


def test_graph_posts_use_same_csrf_boundary(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        token = client.get("/api/session").json()["data"]["csrf_token"]
        missing_token = client.post(
            "/api/graph/search",
            json={"search": "synthetic"},
        )
        allowed = client.post(
            "/api/graph/search",
            json={"search": "synthetic"},
            headers={"X-Fabric-Inspector-CSRF": token},
        )

    assert missing_token.status_code == 403
    assert missing_token.json()["error"]["code"] == "csrf_failed"
    assert allowed.status_code == 200
    assert allowed.json()["data"] == []


def test_process_definition_loads_without_sql_and_runs_require_csrf(tmp_path: Path) -> None:
    manifest = tmp_path / "process.json"
    manifest.write_text(
        '{"version":1,"process_id":"synthetic","name":"Synthetic","entrypoint":"00",'
        '"stages":[{"id":"one","label":"One","notebook":"01","kind":"automatic",'
        '"inputs":[],"outputs":[],"warnings":[]}],"dependencies":[]}',
        encoding="utf-8",
    )
    settings = Settings(
        environment="test",
        process_manifest_path=manifest,
        process_log_table="dbo.process_log",
        onelake_local_path_windows=tmp_path,
        db_path=tmp_path / "cache.duckdb",
        sql_audit_path=tmp_path / "audit.jsonl",
    )
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        definition = client.get("/api/process/definition")
        missing_csrf = client.post("/api/process/runs", json={"limit": 25})
        token = client.get("/api/session").json()["data"]["csrf_token"]
        invalid_limit = client.post(
            "/api/process/runs",
            json={"limit": 101},
            headers={"X-Fabric-Inspector-CSRF": token},
        )
        disconnected = client.post(
            "/api/process/runs",
            json={"limit": 25},
            headers={"X-Fabric-Inspector-CSRF": token},
        )
    assert 'id="process-view"' in page.text
    assert definition.status_code == 200
    assert definition.json()["data"]["stages"][0]["id"] == "one"
    assert missing_csrf.status_code == 403
    assert invalid_limit.status_code == 422
    assert disconnected.status_code == 503
    assert "traceback" not in disconnected.text.casefold()


def test_process_api_rejects_untrusted_host(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get(
            "/api/process/definition",
            headers={"Host": "example.invalid"},
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_host"
