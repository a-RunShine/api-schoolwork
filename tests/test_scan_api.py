"""Behavior tests for the DepPulse scan, compare, repo, and export API endpoints."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote

import httpx
from fastapi.testclient import TestClient

from deppulse.app import create_app
from deppulse.models import PackageMapping, RepoSnapshot
from deppulse.storage import DepPulseStore

NOW = datetime(2026, 11, 25, 12, 0, 0, tzinfo=UTC)
TOKEN = "ghp_api_secret_value"

PACKAGE_JSON = json.dumps({"dependencies": {"request": "^2.88.2"}})


def _json_response(payload: object, status: int = 200, headers: dict | None = None):
    return httpx.Response(status, json=payload, headers=headers or {})


def _deps_payload(slug: str | None, *, deprecated: bool = False) -> dict:
    payload: dict = {"relatedProjects": []}
    if slug is not None:
        payload["relatedProjects"] = [
            {
                "projectKey": {"id": "github.com/" + slug},
                "relationType": "SOURCE_REPO",
                "relationProvenance": "UNVERIFIED_METADATA",
            }
        ]
    if deprecated:
        payload["isDeprecated"] = True
        payload["deprecatedReason"] = "no longer maintained"
    return payload


def _graphql_repo(
    database_id: int,
    full_name: str,
    *,
    archived: bool = False,
    open_issues: int = 5,
    closed_issues: int = 20,
    commits_4w: int = 12,
    has_issues: bool = True,
) -> dict:
    return {
        "id": "R_" + str(database_id),
        "databaseId": database_id,
        "nameWithOwner": full_name,
        "description": "a repo",
        "primaryLanguage": {"name": "Python"},
        "isArchived": archived,
        "pushedAt": "2026-11-20T00:00:00Z",
        "stargazerCount": 100,
        "forkCount": 10,
        "hasIssuesEnabled": has_issues,
        "openIssues": {"totalCount": open_issues},
        "closedIssues": {"totalCount": closed_issues},
        "commits4w": {"defaultBranchRef": {"target": {"history": {"totalCount": commits_4w}}}},
        "recentHistory": {
            "defaultBranchRef": {
                "target": {
                    "history": {
                        "totalCount": 1,
                        "nodes": [
                            {
                                "committedDate": "2026-11-10T00:00:00Z",
                                "author": {
                                    "name": "Alice",
                                    "email": "alice@example.com",
                                    "user": {"login": "alice"},
                                },
                            }
                        ],
                    }
                }
            }
        },
    }


class Upstream:
    """MockTransport handler covering deps.dev and GitHub GraphQL/REST."""

    def __init__(
        self,
        *,
        deps: dict[str, str | None] | None = None,
        repos: dict[str, dict] | None = None,
        graphql_status: int = 200,
        rest_payloads: dict[int, dict] | None = None,
        include_rate_limit: bool = False,
    ) -> None:
        self.deps = {key.lower(): value for key, value in (deps or {}).items()}
        self.repos = {key.lower(): value for key, value in (repos or {}).items()}
        self.graphql_status = graphql_status
        self.rest_payloads = rest_payloads or {}
        self.include_rate_limit = include_rate_limit
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(str(request.url))
        if str(request.url).startswith("https://api.deps.dev/"):
            return self._deps(request)
        if str(request.url).startswith("https://registry.npmjs.org/"):
            return _json_response({}, status=404)
        if request.url.path.endswith("/graphql"):
            return self._graphql(request)
        if request.url.path.startswith("/repositories/"):
            database_id = int(request.url.path.rsplit("/", 1)[-1])
            payload = self.rest_payloads.get(database_id)
            if payload is None:
                return _json_response({}, status=404)
            return _json_response(payload)
        return _json_response({}, status=404)

    def _deps(self, request: httpx.Request) -> httpx.Response:
        raw = request.url.raw_path.decode()
        name = unquote(raw.split("/packages/", 1)[1].split("/versions/", 1)[0])
        if "/versions/" in raw:
            if name.lower() not in self.deps:
                return _json_response({}, status=404)
            return _json_response(_deps_payload(self.deps[name.lower()]))
        return _json_response(
            {"versions": [{"versionKey": {"version": "1.0.0"}, "isDefault": True}]}
        )

    def _graphql(self, request: httpx.Request) -> httpx.Response:
        import re

        body = json.loads(request.content)
        if self.graphql_status != 200:
            return _json_response(
                {"message": "API rate limit exceeded"},
                status=self.graphql_status,
                headers={"x-ratelimit-reset": "1794000000", "x-ratelimit-remaining": "0"},
            )
        alias_re = re.compile(r'(\w+): repository\(owner: "([^"]+)", name: "([^"]+)"\)')
        data: dict = {}
        errors: list = []
        for alias, owner, name in alias_re.findall(body.get("query", "")):
            node = self.repos.get((owner + "/" + name).lower())
            if node is None:
                data[alias] = None
                errors.append({"type": "NOT_FOUND", "path": [alias]})
            else:
                data[alias] = node
        data["rateLimit"] = {
            "limit": 5000,
            "cost": 1,
            "remaining": 4321,
            "resetAt": "2026-11-25T13:00:00Z",
        }
        payload: dict = {"data": data}
        if errors:
            payload["errors"] = errors
        return _json_response(
            payload,
            headers={
                "x-ratelimit-limit": "5000",
                "x-ratelimit-remaining": "4321",
                "x-ratelimit-reset": "1794000000",
            },
        )


def _client(
    tmp_path,
    handler: Upstream | None,
    *,
    token: str | None = TOKEN,
    now: datetime = NOW,
    monkeypatch=None,
) -> TestClient:
    if monkeypatch is not None:
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    transport = httpx.MockTransport(handler) if handler is not None else None
    http_client = httpx.AsyncClient(transport=transport) if transport is not None else None
    return TestClient(
        create_app(
            db_path=tmp_path / "cache.db",
            token=token,
            http_client=http_client,
            now_fn=lambda: now,
        )
    )


# ---------------------------------------------------------------------------
# POST /api/analyze/manifest
# ---------------------------------------------------------------------------


def test_analyze_json_body_returns_full_scan(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    with _client(tmp_path, handler) as client:
        response = client.post(
            "/api/analyze/manifest",
            json={"content": PACKAGE_JSON, "filename": "package.json"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["manifest_type"] == "package.json"
    assert payload["ecosystem"] == "npm"
    assert payload["total_packages"] == 1
    assert payload["assessed_count"] == 1
    item = payload["items"][0]
    assert item["package"]["name"] == "request"
    assert item["outcome"]["status"] == "assessed"
    assert item["outcome"]["verdict"]["score"] is not None
    assert "risk_flags" not in item["outcome"]["verdict"]
    assert "error" not in item
    assert "status" not in item
    assert "verdict" not in item
    assert [alt["name"] for alt in item["alternatives"]] == ["undici", "got"]
    assert payload["quota"]["token_configured"] is True


def test_analyze_multipart_upload_works(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    with _client(tmp_path, handler) as client:
        response = client.post(
            "/api/analyze/manifest",
            files={"file": ("package.json", PACKAGE_JSON, "application/json")},
        )

    assert response.status_code == 200
    assert response.json()["items"][0]["package"]["name"] == "request"


def test_analyze_rejects_invalid_manifest_with_structured_422(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        response = client.post(
            "/api/analyze/manifest", json={"content": "{ not json", "manifest_type": "package.json"}
        )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["reason"] == "invalid_manifest"
    assert detail["message"]


def test_analyze_rejects_empty_content(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        response = client.post("/api/analyze/manifest", json={"content": "   "})

    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "invalid_manifest"


def test_analyze_unmapped_package_reports_unmapped_status(tmp_path) -> None:
    handler = Upstream(deps={"golang.org/x/net": None})
    go_mod = "module example.com/demo\n\nrequire golang.org/x/net v0.30.0\n"
    with _client(tmp_path, handler) as client:
        response = client.post(
            "/api/analyze/manifest",
            json={"content": go_mod, "manifest_type": "go.mod"},
        )

    assert response.status_code == 200
    payload = response.json()
    item = payload["items"][0]
    assert item["outcome"]["status"] == "unmapped"
    assert item["outcome"]["verdict"] is None
    assert item["outcome"]["message"]
    assert "error" not in item
    assert payload["unmapped_count"] == 1


def test_analyze_without_token_degrades_items(tmp_path) -> None:
    handler = Upstream(deps={"request": "request/request"})
    with _client(tmp_path, handler, token=None) as client:
        response = client.post("/api/analyze/manifest", json={"content": PACKAGE_JSON})

    assert response.status_code == 200
    payload = response.json()
    assert payload["degraded"] is True
    item = payload["items"][0]
    assert item["outcome"]["status"] == "degraded"
    assert item["outcome"]["degradation"]["code"] == "upstream_unavailable"
    assert item["outcome"]["degradation"]["message"]
    assert "error" not in item
    assert payload["quota"]["mode"] == "unauthenticated"
    assert payload["quota"]["degraded"] is False
    assert payload["quota"]["degraded_reason"] is None


# ---------------------------------------------------------------------------
# Scan listing, detail, and export
# ---------------------------------------------------------------------------


def test_scan_is_listed_and_retrievable_after_analysis(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    with _client(tmp_path, handler) as client:
        created = client.post("/api/analyze/manifest", json={"content": PACKAGE_JSON}).json()
        scan_id = created["scan_id"]

        listing = client.get("/api/scans")
        detailed = client.get("/api/scans/" + scan_id)

    assert listing.status_code == 200
    summaries = listing.json()
    assert [summary["scan_id"] for summary in summaries] == [scan_id]
    assert summaries[0]["total_packages"] == 1
    assert "items" not in summaries[0]

    assert detailed.status_code == 200
    assert detailed.json()["scan_id"] == scan_id
    assert detailed.json()["items"][0]["package"]["name"] == "request"


def test_missing_scan_returns_structured_404(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        detail = client.get("/api/scans/deadbeef")
        export = client.get("/api/scans/deadbeef/export")

    assert detail.status_code == 404
    assert detail.json()["detail"]["reason"] == "scan_not_found"
    assert export.status_code == 404
    assert export.json()["detail"]["reason"] == "scan_not_found"


def test_scan_listing_skips_legacy_payload(tmp_path) -> None:
    db_path = tmp_path / "cache.db"
    DepPulseStore(db_path)
    legacy = {
        "scan_id": "legacy",
        "manifest_type": "package.json",
        "filename": "package.json",
        "ecosystem": "npm",
        "total_packages": 1,
        "assessed_count": 1,
        "not_assessable_count": 0,
        "unmapped_count": 0,
        "flagged_count": 0,
        "unique_repos_count": 1,
        "degraded": False,
        "created_at": NOW.isoformat(),
        "assessed_at": NOW.isoformat(),
        "items": [
            {
                "package": {"ecosystem": "npm", "name": "request", "version": "2.88.2"},
                "status": "assessed",
                "verdict": {"assessable": True, "score": 82},
            }
        ],
        "quota": None,
    }
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO manifest_scans (
                scan_id, manifest_type, filename, ecosystem, total_packages,
                assessed_count, not_assessable_count, unmapped_count, flagged_count,
                unique_repos_count, degraded, created_at, result_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy",
                "package.json",
                "package.json",
                "npm",
                1,
                1,
                0,
                0,
                0,
                1,
                0,
                NOW.isoformat(),
                json.dumps(legacy),
            ),
        )

    with _client(tmp_path, Upstream()) as client:
        response = client.get("/api/scans")

    assert response.status_code == 200
    assert response.json() == []


def test_export_json_is_attachment_with_full_result(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    with _client(tmp_path, handler) as client:
        scan_id = client.post(
            "/api/analyze/manifest", json={"content": PACKAGE_JSON}
        ).json()["scan_id"]
        response = client.get("/api/scans/" + scan_id + "/export")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "attachment" in response.headers["content-disposition"]
    assert scan_id in response.headers["content-disposition"]
    body = response.json()
    assert body["scan_id"] == scan_id
    assert body["items"][0]["outcome"]["status"] == "assessed"


def test_export_markdown_is_attachment_report(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    with _client(tmp_path, handler) as client:
        scan_id = client.post(
            "/api/analyze/manifest", json={"content": PACKAGE_JSON}
        ).json()["scan_id"]
        response = client.get("/api/scans/" + scan_id + "/export", params={"format": "markdown"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["content-disposition"].endswith('.md"')
    text = response.text
    assert text.startswith("# DepPulse 依赖清单审计报告")
    assert "## 逐包评估" in text
    assert "10101" in text
    assert "undici" in text
    assert TOKEN not in text


def test_export_rejects_unknown_format(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        response = client.get("/api/scans/any/export", params={"format": "pdf"})

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# GET /api/packages/compare
# ---------------------------------------------------------------------------


def test_compare_accepts_comma_separated_packages(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request", "undici": "nodejs/undici", "got": "sindresorhus/got"},
        repos={
            "request/request": _graphql_repo(10101, "request/request"),
            "nodejs/undici": _graphql_repo(20202, "nodejs/undici"),
            "sindresorhus/got": _graphql_repo(30303, "sindresorhus/got"),
        },
    )
    with _client(tmp_path, handler) as client:
        response = client.get(
            "/api/packages/compare",
            params={"ecosystem": "npm", "packages": "request,undici,got"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ecosystem"] == "npm"
    assert [item["package"]["name"] for item in payload["items"]] == [
        "request",
        "undici",
        "got",
    ]
    assert all(item["outcome"]["status"] == "assessed" for item in payload["items"])


def test_compare_accepts_repeated_query_params(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request", "undici": "nodejs/undici"},
        repos={
            "request/request": _graphql_repo(10101, "request/request"),
            "nodejs/undici": _graphql_repo(20202, "nodejs/undici"),
        },
    )
    with _client(tmp_path, handler) as client:
        response = client.get(
            "/api/packages/compare",
            params=[("ecosystem", "npm"), ("packages", "request"), ("packages", "undici")],
        )

    assert response.status_code == 200
    assert len(response.json()["items"]) == 2


def test_compare_use_cache_param_controls_cache_bypass(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request", "undici": "nodejs/undici"},
        repos={
            "request/request": _graphql_repo(10101, "request/request"),
            "nodejs/undici": _graphql_repo(20202, "nodejs/undici"),
        },
    )
    store = DepPulseStore(tmp_path / "cache.db")
    for name, slug, database_id in (
        ("request", "request/request", 10101),
        ("undici", "nodejs/undici", 20202),
    ):
        store.upsert_mapping(
            PackageMapping(
                ecosystem="npm",
                name=name,
                repo_host="github.com",
                repo_full_name=slug,
                database_id=database_id,
                fetched_at=NOW,
            )
        )
        store.upsert_repository(
            RepoSnapshot(
                database_id=database_id,
                full_name=slug,
                pushed_at=NOW - timedelta(days=3),
                stars=10,
                forks=1,
                has_issues_enabled=True,
                open_issues=1,
                closed_issues=1,
                commits_4w=1,
                recent_human_commits=1,
                top_author_share=0.5,
                unique_human_authors=2,
                fetched_at=NOW,
            )
        )

    with _client(tmp_path, handler) as client:
        cached = client.get(
            "/api/packages/compare",
            params={"ecosystem": "npm", "packages": "request,undici"},
        )
        assert cached.status_code == 200
        assert handler.requests == []

        refreshed = client.get(
            "/api/packages/compare",
            params={
                "ecosystem": "npm",
                "packages": "request,undici",
                "use_cache": "false",
            },
        )

    assert refreshed.status_code == 200
    assert all(
        item["outcome"]["status"] == "assessed" for item in refreshed.json()["items"]
    )
    assert any("api.deps.dev" in url for url in handler.requests)
    assert any(url.endswith("/graphql") for url in handler.requests)


def test_compare_rejects_too_few_names(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        response = client.get(
            "/api/packages/compare", params={"ecosystem": "npm", "packages": "request"}
        )

    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "invalid_packages"


def test_compare_rejects_too_many_names(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        response = client.get(
            "/api/packages/compare",
            params={"ecosystem": "npm", "packages": "a,b,c,d,e"},
        )

    assert response.status_code == 422
    assert response.json()["detail"]["reason"] == "invalid_packages"


def test_compare_rejects_unknown_ecosystem(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        response = client.get(
            "/api/packages/compare", params={"ecosystem": "maven", "packages": "a,b"}
        )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Quota telemetry and lifespan ownership
# ---------------------------------------------------------------------------


def test_last_quota_updates_after_analyze_request(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    with _client(tmp_path, handler) as client:
        before = client.get("/api/quota").json()
        client.post("/api/analyze/manifest", json={"content": PACKAGE_JSON})
        after = client.get("/api/quota").json()

    assert before["remaining"] is None
    assert after["remaining"] == 4321
    assert after["mode"] == "authenticated"


def test_app_owns_http_client_when_none_injected(tmp_path) -> None:
    app = create_app(db_path=tmp_path / "cache.db", token=None)
    assert app.state.http_client is None

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        owned = app.state.owned_client
        assert owned is not None
        assert owned.is_closed is False

    assert owned.is_closed is True
    assert app.state.owned_client is None


def test_app_does_not_close_injected_http_client(tmp_path) -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(Upstream()))
    app = create_app(db_path=tmp_path / "cache.db", token=None, http_client=client)

    assert app.state.owned_client is None
    with TestClient(app) as test_client:
        assert test_client.get("/api/health").status_code == 200
    assert client.is_closed is False

    import asyncio

    asyncio.run(client.aclose())


def test_repo_endpoint_refresh_fetches_when_token_present(tmp_path) -> None:
    handler = Upstream(
        repos={"request/request": _graphql_repo(10101, "request/request", commits_4w=42)},
        rest_payloads={
            10101: {
                "id": 10101,
                "full_name": "request/request",
                "pushed_at": "2026-11-24T00:00:00Z",
                "archived": False,
                "has_issues": True,
            }
        },
    )
    with _client(tmp_path, handler) as client:
        store = DepPulseStore(tmp_path / "cache.db")
        from deppulse.models import RepoSnapshot

        store.upsert_repository(
            RepoSnapshot(
                database_id=10101,
                full_name="request/request",
                pushed_at=NOW - timedelta(days=3),
                stars=10,
                forks=1,
                has_issues_enabled=True,
                open_issues=1,
                closed_issues=1,
                commits_4w=1,
                recent_human_commits=1,
                top_author_share=1.0,
                unique_human_authors=1,
                fetched_at=NOW - timedelta(days=30),
            )
        )
        refreshed = client.get("/api/repos/10101", params={"refresh": "true"})

    assert refreshed.status_code == 200
    payload = refreshed.json()
    assert payload["repository"]["commits_4w"] == 42
    assert payload["cache_stale"] is False
    assert payload["quota"]["token_configured"] is True


def test_quota_response_never_leaks_token(tmp_path) -> None:
    with _client(tmp_path, Upstream()) as client:
        response = client.get("/api/quota")

    assert response.status_code == 200
    assert TOKEN not in response.text
    assert response.json()["token_configured"] is True
