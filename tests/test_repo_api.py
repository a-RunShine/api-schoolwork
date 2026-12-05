"""Behavior tests for the DepPulse FastAPI HTTP seam."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from deppulse.app import create_app
from deppulse.models import RepoSnapshot
from deppulse.storage import DepPulseStore

NOW = datetime(2026, 11, 25, 12, 0, 0, tzinfo=UTC)


def _snapshot(**overrides: object) -> RepoSnapshot:
    defaults: dict[str, object] = {
        "database_id": 301,
        "node_id": "R_kgDOExample",
        "full_name": "old-owner/old-name",
        "previous_names": [],
        "description": "example",
        "language": "Python",
        "is_archived": False,
        "pushed_at": NOW - timedelta(days=3),
        "stars": 1200,
        "forks": 130,
        "has_issues_enabled": True,
        "open_issues": 10,
        "closed_issues": 90,
        "commits_4w": 42,
        "recent_human_commits": 20,
        "top_author_share": 0.4,
        "unique_human_authors": 5,
        "commit_window_days": 28.0,
        "fetched_at": NOW,
    }
    defaults.update(overrides)
    return RepoSnapshot(**defaults)


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "cache.db"


@pytest.fixture
def client(db_path, monkeypatch) -> TestClient:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return TestClient(create_app(db_path=db_path, token=None))


def test_health_endpoint_reports_database_and_token_flag(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": "0.1.0",
        "database": "ok",
        "token_configured": False,
    }


def test_token_falls_back_to_github_token_environment(db_path, monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_from_env")
    client = TestClient(create_app(db_path=db_path))

    payload = client.get("/api/health").json()

    assert payload["token_configured"] is True
    assert client.get("/api/quota").json()["mode"] == "authenticated"


def test_health_reports_token_configured_without_exposing_value(db_path) -> None:
    client = TestClient(create_app(db_path=db_path, token="ghp_supersecret"))

    response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["token_configured"] is True
    assert "ghp_supersecret" not in response.text
    assert "supersecret" not in response.text


def test_repo_detail_returns_snapshot_outcome_and_quota(db_path) -> None:
    client = TestClient(create_app(db_path=db_path, now_fn=lambda: NOW))
    DepPulseStore(db_path).upsert_repository(_snapshot())

    response = client.get("/api/repos/301")

    assert response.status_code == 200
    payload = response.json()
    assert payload["repository"]["database_id"] == 301
    assert payload["repository"]["full_name"] == "old-owner/old-name"
    outcome = payload["outcome"]
    assert outcome["status"] == "assessed"
    assert isinstance(outcome["verdict"]["score"], int)
    assert outcome["verdict"]["profile"]["activity"] is not None
    assert "risk_flags" not in outcome["verdict"]
    assert "verdict" not in payload
    assert payload["cache_stale"] is False
    assert payload["quota"]["token_configured"] is False
    assert payload["quota"]["mode"] == "unauthenticated"


def test_repo_detail_marks_archived_repo_not_assessable(db_path) -> None:
    client = TestClient(create_app(db_path=db_path))
    DepPulseStore(db_path).upsert_repository(_snapshot(is_archived=True))

    response = client.get("/api/repos/301")

    assert response.status_code == 200
    outcome = response.json()["outcome"]
    assert outcome["status"] == "not_assessable"
    assert outcome["reason"] == "archived"
    assert outcome["verdict"] is None
    assert outcome["message"]
    assert [flag["code"] for flag in outcome["risk_flags"]] == ["archived"]


def test_repo_detail_reports_stale_cache_from_old_snapshot(db_path) -> None:
    client = TestClient(create_app(db_path=db_path, now_fn=lambda: NOW))
    DepPulseStore(db_path).upsert_repository(
        _snapshot(fetched_at=NOW - timedelta(days=30))
    )

    response = client.get("/api/repos/301")

    assert response.status_code == 200
    assert response.json()["cache_stale"] is True


def test_repo_detail_refresh_keeps_rejected_credential_state(db_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        db_path=db_path,
        token="ghp_rejected",
        http_client=http_client,
        now_fn=lambda: NOW,
    )
    DepPulseStore(db_path).upsert_repository(_snapshot())

    with TestClient(app) as client:
        response = client.get("/api/repos/301", params={"refresh": "true"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["repository"]["database_id"] == 301
    assert payload["quota"]["mode"] == "degraded"
    assert payload["quota"]["degraded"] is True
    assert payload["quota"]["rate_limited"] is False
    assert payload["quota"]["degraded_reason"]


def test_repo_detail_missing_returns_structured_404(client: TestClient) -> None:
    response = client.get("/api/repos/999")

    assert response.status_code == 404
    assert response.json() == {
        "detail": {
            "reason": "repo_not_found",
            "message": "Repository 999 is not cached.",
        }
    }


def test_module_level_app_is_importable_for_uvicorn(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DEPPULSE_DB_PATH", str(tmp_path / "uvicorn.db"))
    import importlib

    import deppulse.app as app_module

    reloaded = importlib.reload(app_module)
    assert reloaded.app.title == "DepPulse"
    assert TestClient(reloaded.app).get("/api/health").status_code == 200


def test_quota_endpoint_never_exposes_secret(db_path) -> None:
    client = TestClient(create_app(db_path=db_path, token="ghp_topsecret"))

    response = client.get("/api/quota")

    assert response.status_code == 200
    payload = response.json()
    assert payload["token_configured"] is True
    assert payload["mode"] == "authenticated"
    assert "ghp_topsecret" not in response.text
    assert "topsecret" not in response.text
