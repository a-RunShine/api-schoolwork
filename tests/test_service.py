"""Behavior tests for the DepPulseService orchestration seam."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote

import httpx
import pytest

from deppulse.clients.github import GitHubEnrichmentClient
from deppulse.clients.mapping import PackageMapperClient
from deppulse.models import PackageMapping, RepoSnapshot
from deppulse.quota import authenticated as authenticated_quota
from deppulse.service import MISSING_TOKEN_REASON, DepPulseService
from deppulse.storage import DepPulseStore

FIXED_NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
TOKEN = "ghp_service_secret_value"

ALIAS_RE = re.compile(r'(\w+): repository\(owner: "([^"]+)", name: "([^"]+)"\)')

PACKAGE_JSON = json.dumps(
    {
        "dependencies": {
            "@babel/core": "^7.25.2",
            "@babel/parser": "^7.25.2",
        },
        "devDependencies": {"request": "^2.88.2"},
    }
)


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Upstream fixtures
# ---------------------------------------------------------------------------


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


def _commit(login: str, date: str) -> dict:
    return {
        "committedDate": date,
        "author": {
            "name": login.title(),
            "email": login + "@example.com",
            "user": {"login": login},
        },
    }


def _graphql_repo(
    database_id: int,
    full_name: str,
    *,
    archived: bool = False,
    open_issues: int = 5,
    closed_issues: int = 20,
    stars: int = 100,
    forks: int = 10,
    commits_4w: int = 12,
    has_issues: bool = True,
    nodes: list | None = None,
) -> dict:
    commits = (
        nodes
        if nodes is not None
        else [_commit("alice", "2026-11-10T00:00:00Z")]
    )
    return {
        "id": "R_" + str(database_id),
        "databaseId": database_id,
        "nameWithOwner": full_name,
        "description": "a repo",
        "primaryLanguage": {"name": "Python"},
        "isArchived": archived,
        "pushedAt": "2026-11-20T00:00:00Z",
        "stargazerCount": stars,
        "forkCount": forks,
        "hasIssuesEnabled": has_issues,
        "openIssues": {"totalCount": open_issues},
        "closedIssues": {"totalCount": closed_issues},
        "commits4w": {"defaultBranchRef": {"target": {"history": {"totalCount": commits_4w}}}},
        "recentHistory": {
            "defaultBranchRef": {
                "target": {"history": {"totalCount": len(commits), "nodes": commits}}
            }
        },
    }


class Upstream:
    """A single MockTransport handler covering deps.dev, npm, and GitHub."""

    def __init__(
        self,
        *,
        deps: dict[str, str | None] | None = None,
        repos: dict[str, dict] | None = None,
        graphql_status: int = 200,
        graphql_errors: list | None = None,
        redirected_ids: dict[str, int] | None = None,
        rest_payloads: dict[int, dict] | None = None,
    ) -> None:
        self.deps = {key.lower(): value for key, value in (deps or {}).items()}
        self.repos = {key.lower(): value for key, value in (repos or {}).items()}
        self.graphql_status = graphql_status
        self.graphql_errors = graphql_errors or []
        self.redirected_ids = redirected_ids or {}
        self.rest_payloads = rest_payloads or {}
        self.graphql_bodies: list[dict] = []
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if url.startswith("https://api.deps.dev/"):
            return self._deps(request)
        if url.startswith("https://registry.npmjs.org/"):
            return _json_response({}, status=404)
        if request.url.path.endswith("/graphql"):
            return self._graphql(request)
        if request.url.path.startswith("/repos/"):
            slug = request.url.path[len("/repos/") :]
            target = self.redirected_ids.get(slug.lower())
            if target is not None:
                return httpx.Response(
                    301, headers={"Location": "https://api.github.com/repositories/" + str(target)}
                )
            return _json_response({}, status=404)
        if request.url.path.startswith("/repositories/"):
            database_id = int(request.url.path.rsplit("/", 1)[-1])
            payload = self.rest_payloads.get(database_id)
            if payload is None:
                return _json_response({}, status=404)
            return _json_response(payload)
        return _json_response({}, status=404)

    def _deps(self, request: httpx.Request) -> httpx.Response:
        raw = request.url.raw_path.decode()
        # /v3/systems/{SYSTEM}/packages/{url-encoded name}[/versions/{version}]
        if "/packages/" not in raw:
            return _json_response({}, status=404)
        name_encoded = raw.split("/packages/", 1)[1].split("/versions/", 1)[0]
        name = unquote(name_encoded)
        if "/versions/" in raw:
            if name.lower() not in self.deps:
                return _json_response({}, status=404)
            return _json_response(_deps_payload(self.deps[name.lower()]))
        return _json_response(
            {"versions": [{"versionKey": {"version": "1.0.0"}, "isDefault": True}]}
        )

    def _graphql(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.graphql_bodies.append(body)
        if self.graphql_status != 200:
            return _json_response(
                {"message": "API rate limit exceeded"},
                status=self.graphql_status,
                headers={"x-ratelimit-reset": "1794000000", "x-ratelimit-remaining": "0"},
            )
        data: dict = {}
        errors: list = []
        for alias, owner, name in ALIAS_RE.findall(body.get("query", "")):
            node = self.repos.get((owner + "/" + name).lower())
            if node is None:
                data[alias] = None
                errors.append(
                    {
                        "type": "NOT_FOUND",
                        "path": [alias],
                        "message": "Could not resolve to a Repository",
                    }
                )
            else:
                data[alias] = node
        data["rateLimit"] = {
            "limit": 5000,
            "cost": 1,
            "remaining": 4999,
            "resetAt": "2026-11-25T13:00:00Z",
        }
        payload: dict = {"data": data}
        merged = errors + list(self.graphql_errors)
        if merged:
            payload["errors"] = merged
        return _json_response(payload)


def _service(
    handler: Upstream,
    tmp_path,
    *,
    token: str | None = TOKEN,
    now: datetime = FIXED_NOW,
) -> tuple[DepPulseService, DepPulseStore]:
    store = DepPulseStore(tmp_path / "cache.db")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service = DepPulseService(
        store,
        PackageMapperClient(client, now_fn=lambda: now),
        GitHubEnrichmentClient(client, token=token, now_fn=lambda: now),
        now_fn=lambda: now,
    )
    return service, store


def _mapping(
    name: str,
    slug: str | None,
    *,
    database_id: int | None = None,
    ecosystem: str = "npm",
    fetched_at: datetime = FIXED_NOW,
) -> PackageMapping:
    host, _, full_name = ("github.com", "", slug) if slug else (None, "", None)
    return PackageMapping(
        ecosystem=ecosystem,
        name=name,
        repo_host=host,
        repo_full_name=full_name,
        database_id=database_id,
        fetched_at=fetched_at,
    )


def _snapshot(
    database_id: int,
    full_name: str,
    *,
    fetched_at: datetime = FIXED_NOW,
    **overrides: object,
) -> RepoSnapshot:
    defaults: dict[str, object] = {
        "database_id": database_id,
        "node_id": "R_" + str(database_id),
        "full_name": full_name,
        "previous_names": [],
        "description": "cached",
        "language": "Python",
        "is_archived": False,
        "pushed_at": FIXED_NOW - timedelta(days=3),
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
        "fetched_at": fetched_at,
    }
    defaults.update(overrides)
    return RepoSnapshot(**defaults)


# ---------------------------------------------------------------------------
# Monorepo deduplication
# ---------------------------------------------------------------------------


def test_monorepo_packages_hit_github_once_and_share_sibling_names(tmp_path) -> None:
    handler = Upstream(
        deps={
            "@babel/core": "babel/babel",
            "@babel/parser": "babel/babel",
            "request": "request/request",
        },
        repos={
            "babel/babel": _graphql_repo(12345, "babel/babel", commits_4w=30),
            "request/request": _graphql_repo(10101, "request/request"),
        },
    )
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(PACKAGE_JSON, filename="package.json"))

    assert len(handler.graphql_bodies) == 1
    assert scan.unique_repos_count == 2
    by_name = {item.package.name: item for item in scan.items}
    core = by_name["@babel/core"]
    parser = by_name["@babel/parser"]
    assert core.repository is not None and parser.repository is not None
    assert core.repository.database_id == parser.repository.database_id == 12345
    assert core.monorepo_shared_with == ["@babel/parser"]
    assert parser.monorepo_shared_with == ["@babel/core"]
    assert by_name["request"].monorepo_shared_with == []
    assert scan.total_packages == 3
    assert scan.assessed_count == 3


# ---------------------------------------------------------------------------
# Regression fixtures
# ---------------------------------------------------------------------------


def test_public_apis_closure_rate_never_counts_pull_requests(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"public-apis": "^1.0.0"}})
    handler = Upstream(
        deps={"public-apis": "public-apis/public-apis"},
        repos={
            "public-apis/public-apis": _graphql_repo(
                41795826, "public-apis/public-apis", open_issues=100, closed_issues=900
            )
        },
    )
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.repository is not None
    assert item.repository.open_issues == 100
    assert item.repository.closed_issues == 900
    assert item.outcome.status == "assessed"
    assert item.outcome.verdict is not None
    assert item.outcome.verdict.profile is not None
    assert item.outcome.verdict.profile.maintenance == 90


def test_issues_disabled_repo_renormalizes_remaining_dimensions(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"linux": "^6.0.0"}})
    handler = Upstream(
        deps={"linux": "torvalds/linux"},
        repos={
            "torvalds/linux": _graphql_repo(
                2325298, "torvalds/linux", has_issues=False, commits_4w=500
            )
        },
    )
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.repository is not None
    assert item.repository.has_issues_enabled is False
    assert item.repository.open_issues is None
    assert item.outcome.status == "assessed"
    assert item.outcome.verdict is not None
    assert item.outcome.verdict.profile is not None
    assert item.outcome.verdict.profile.maintenance is None
    assert item.outcome.verdict.score is not None


def test_archived_repo_is_not_assessable_rather_than_zero(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"atom": "^1.60.0"}})
    handler = Upstream(
        deps={"atom": "atom/atom"},
        repos={"atom/atom": _graphql_repo(4480491, "atom/atom", archived=True)},
    )
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "not_assessable"
    assert item.outcome.reason == "archived"
    assert item.outcome.verdict is None
    assert [flag.code for flag in item.outcome.risk_flags] == ["archived"]
    assert scan.not_assessable_count == 1
    assert scan.assessed_count == 0
    assert scan.flagged_count == 1


def test_deprecated_package_suggests_curated_alternatives(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert [alt.name for alt in item.alternatives] == ["undici", "got"]
    assert item.alternatives_note is None


def test_package_without_github_repo_is_unmapped_not_failed(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"golang.org/x/net": "v0.30.0"}})
    handler = Upstream(deps={"golang.org/x/net": None})
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "unmapped"
    assert item.outcome.verdict is None
    assert item.repository is None
    assert item.outcome.risk_flags == []
    assert scan.unmapped_count == 1
    assert scan.degraded is False
    assert handler.graphql_bodies == []


def test_301_transfer_preserves_previous_names_and_updates_mapping(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"react": "^18.0.0"}})
    handler = Upstream(
        deps={"react": "facebook/react"},
        repos={"react/react": _graphql_repo(10270250, "react/react", commits_4w=77)},
        redirected_ids={"facebook/react": 10270250},
        rest_payloads={
            10270250: {
                "id": 10270250,
                "node_id": "MDEwOlJlcG9zaXRvcnkxMDI3MDI1MA==",
                "full_name": "react/react",
                "description": "The library for web UIs",
                "language": "JavaScript",
                "archived": False,
                "pushed_at": "2026-11-21T00:00:00Z",
                "stargazers_count": 230000,
                "forks_count": 47000,
                "has_issues": True,
                "open_issues_count": 900,
            }
        },
    )
    service, store = _service(handler, tmp_path)
    store.upsert_repository(
        _snapshot(
            10270250,
            "old/react",
            fetched_at=FIXED_NOW - timedelta(days=30),
            previous_names=["reallyold/react"],
        )
    )

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.repository is not None
    assert item.repository.database_id == 10270250
    assert item.repository.full_name == "react/react"
    assert set(item.repository.previous_names) == {
        "reallyold/react",
        "old/react",
        "facebook/react",
    }
    assert item.mapping is not None and item.mapping.database_id == 10270250
    assert item.repository.open_issues is not None
    assert "ownership_transfer" in {flag.code for flag in item.outcome.risk_flags}
    stored = store.get_mapping("npm", "react", "18.0.0")
    assert stored is not None and stored.database_id == 10270250


# ---------------------------------------------------------------------------
# Degradation
# ---------------------------------------------------------------------------


def test_missing_token_degrades_items_with_explicit_reason(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(deps={"request": "request/request"})
    service, _store = _service(handler, tmp_path, token=None)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "degraded"
    assert item.outcome.verdict is None
    assert item.outcome.degradation is not None
    assert item.outcome.degradation.code == "upstream_unavailable"
    assert item.outcome.degradation.message == MISSING_TOKEN_REASON
    assert scan.degraded is True
    assert scan.quota is not None
    assert scan.quota.token_configured is False
    assert scan.quota.mode == "unauthenticated"
    assert scan.quota.degraded is False
    assert scan.quota.degraded_reason is None
    assert handler.graphql_bodies == []


def test_missing_token_with_fresh_cache_is_not_degraded(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream()
    service, store = _service(handler, tmp_path, token=None)
    store.upsert_mapping(
        _mapping("request", "request/request", database_id=10101).model_copy(
            update={"version": "2.88.2", "version_key": "2.88.2"}
        )
    )
    store.upsert_repository(_snapshot(10101, "request/request"))

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "assessed"
    assert item.outcome.verdict is not None
    assert item.outcome.degradation is None
    assert scan.degraded is False
    assert scan.quota is not None
    assert scan.quota.mode == "unauthenticated"
    assert scan.quota.degraded is False
    assert handler.requests == []


def test_missing_token_with_stale_cache_explains_token_on_item(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream()
    service, store = _service(handler, tmp_path, token=None)
    store.upsert_mapping(
        _mapping("request", "request/request", database_id=10101).model_copy(
            update={"version": "2.88.2", "version_key": "2.88.2"}
        )
    )
    store.upsert_repository(
        _snapshot(10101, "request/request", fetched_at=FIXED_NOW - timedelta(days=30))
    )

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "assessed"
    assert item.outcome.degradation is not None
    assert item.outcome.degradation.code == "stale_cache"
    assert MISSING_TOKEN_REASON in item.outcome.degradation.message
    assert scan.degraded is True
    assert scan.quota is not None
    assert scan.quota.mode == "unauthenticated"
    assert scan.quota.degraded is False


def test_invalid_token_scan_reports_degraded_with_reason(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(deps={"request": "request/request"}, graphql_status=401)
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "degraded"
    assert item.outcome.degradation is not None
    assert item.outcome.degradation.code == "upstream_unavailable"
    assert scan.degraded is True
    assert scan.quota is not None
    assert scan.quota.mode == "degraded"
    assert scan.quota.degraded is True
    assert scan.quota.rate_limited is False
    assert scan.quota.degraded_reason


def test_rate_limited_scan_falls_back_to_stale_cache_and_marks_degraded(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(
        deps={"request": "request/request"},
        graphql_status=403,
    )
    service, store = _service(handler, tmp_path)
    store.upsert_repository(
        _snapshot(10101, "request/request", fetched_at=FIXED_NOW - timedelta(days=30))
    )

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "assessed"
    assert item.repository is not None
    assert item.outcome.verdict is not None and item.outcome.verdict.score is not None
    assert item.outcome.degradation is not None
    assert item.outcome.degradation.code == "stale_cache"
    assert scan.degraded is True
    assert scan.quota is not None
    assert scan.quota.rate_limited is True
    assert scan.quota.mode == "rate_limited"
    markdown = service.render_scan_markdown(scan)
    assert "`rate_limited`" in markdown
    assert scan.quota.degraded_reason in markdown
    assert "0 / -" in markdown


def test_stale_cache_degradation_has_a_reason_even_when_quota_is_healthy(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(deps={"request": "request/request"})
    service, store = _service(handler, tmp_path)
    store.upsert_repository(
        _snapshot(10101, "request/request", fetched_at=FIXED_NOW - timedelta(days=30))
    )

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "assessed"
    assert item.outcome.degradation is not None
    assert item.outcome.degradation.code == "stale_cache"
    assert item.outcome.degradation.message
    assert scan.degraded is True
    assert scan.quota is not None
    assert scan.quota.degraded is False
    assert scan.quota.degraded_reason is None


def test_fresh_cached_mapping_and_repository_avoid_upstream_calls(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream()
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(
        _mapping("request", "request/request", database_id=10101).model_copy(
            update={"version": "2.88.2", "version_key": "2.88.2"}
        )
    )
    store.upsert_repository(_snapshot(10101, "request/request"))

    scan = run(service.analyze_manifest(manifest))

    assert scan.items[0].outcome.status == "assessed"
    assert scan.items[0].outcome.verdict is not None
    assert handler.requests == []


def test_use_cache_false_remaps_even_when_cache_is_fresh(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(_mapping("request", "request/request", database_id=10101))

    scan = run(service.analyze_manifest(manifest, use_cache=False))

    assert scan.items[0].outcome.status == "assessed"
    assert any("api.deps.dev" in url for url in handler.requests)


def test_use_cache_false_refetches_repository_even_when_cache_is_fresh(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request", commits_4w=99)},
    )
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(_mapping("request", "request/request", database_id=10101))
    store.upsert_repository(_snapshot(10101, "request/request", commits_4w=1))

    scan = run(service.analyze_manifest(manifest, use_cache=False))

    item = scan.items[0]
    assert item.outcome.status == "assessed"
    assert item.repository is not None
    assert item.repository.commits_4w == 99
    assert item.outcome.degradation is None
    assert any(url.endswith("/graphql") for url in handler.requests)
    assert store.get_repository(10101).commits_4w == 99


def test_use_cache_false_falls_back_to_cached_snapshot_when_refresh_fails(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(deps={"request": "request/request"}, graphql_status=403)
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(_mapping("request", "request/request", database_id=10101))
    store.upsert_repository(_snapshot(10101, "request/request", commits_4w=7))

    scan = run(service.analyze_manifest(manifest, use_cache=False))

    item = scan.items[0]
    assert item.outcome.status == "assessed"
    assert item.outcome.verdict is not None
    assert item.repository is not None
    assert item.repository.commits_4w == 7
    assert item.outcome.degradation is not None
    assert item.outcome.degradation.code == "stale_cache"
    assert item.outcome.degradation.message
    assert scan.degraded is True
    assert scan.quota is not None
    assert scan.quota.rate_limited is True


def test_use_cache_false_rename_falls_back_to_cached_snapshot_on_failure(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(deps={"request": "newowner/request"}, graphql_status=403)
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(
        _mapping("request", "oldowner/request", database_id=10101).model_copy(
            update={"version": "2.88.2", "version_key": "2.88.2"}
        )
    )
    store.upsert_repository(_snapshot(10101, "oldowner/request", commits_4w=7))

    scan = run(service.analyze_manifest(manifest, use_cache=False))

    item = scan.items[0]
    assert item.outcome.status == "assessed"
    assert item.outcome.verdict is not None
    assert item.repository is not None
    assert item.repository.database_id == 10101
    assert item.outcome.degradation is not None
    assert item.outcome.degradation.code == "stale_cache"


def test_use_cache_false_mapping_failure_stays_unmapped(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream()
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(_mapping("request", "request/request", database_id=10101))
    store.upsert_repository(_snapshot(10101, "request/request"))

    scan = run(service.analyze_manifest(manifest, use_cache=False))

    item = scan.items[0]
    assert item.outcome.status == "unmapped"
    assert item.repository is None
    assert handler.graphql_bodies == []


# ---------------------------------------------------------------------------
# Compare
# ---------------------------------------------------------------------------


def test_compare_returns_aligned_items_for_each_package(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request", "undici": "nodejs/undici", "got": "sindresorhus/got"},
        repos={
            "request/request": _graphql_repo(10101, "request/request"),
            "nodejs/undici": _graphql_repo(20202, "nodejs/undici"),
            "sindresorhus/got": _graphql_repo(30303, "sindresorhus/got"),
        },
    )
    service, _store = _service(handler, tmp_path)

    result = run(service.compare_packages("npm", ["request", "undici", "got"]))

    assert result.ecosystem == "npm"
    assert result.assessed_at == FIXED_NOW
    assert [item.package.name for item in result.items] == ["request", "undici", "got"]
    assert all(item.outcome.status == "assessed" for item in result.items)
    assert result.quota is not None and result.quota.token_configured is True


def test_compare_deduplicates_names_case_insensitively(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request", "undici": "nodejs/undici"},
        repos={
            "request/request": _graphql_repo(10101, "request/request"),
            "nodejs/undici": _graphql_repo(20202, "nodejs/undici"),
        },
    )
    service, _store = _service(handler, tmp_path)

    result = run(service.compare_packages("npm", ["request", "Undici", "REQUEST"]))

    assert [item.package.name for item in result.items] == ["request", "Undici"]


def test_compare_use_cache_false_refetches_even_when_cache_is_fresh(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request", "undici": "nodejs/undici"},
        repos={
            "request/request": _graphql_repo(10101, "request/request", commits_4w=88),
            "nodejs/undici": _graphql_repo(20202, "nodejs/undici"),
        },
    )
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(_mapping("request", "request/request", database_id=10101))
    store.upsert_mapping(_mapping("undici", "nodejs/undici", database_id=20202))
    store.upsert_repository(_snapshot(10101, "request/request", commits_4w=1))
    store.upsert_repository(_snapshot(20202, "nodejs/undici"))

    result = run(service.compare_packages("npm", ["request", "undici"], use_cache=False))

    assert [item.outcome.status for item in result.items] == ["assessed", "assessed"]
    assert [item.repository.commits_4w for item in result.items] == [88, 12]
    assert handler.graphql_bodies


def test_compare_use_cache_default_serves_fresh_cache_without_upstream(tmp_path) -> None:
    handler = Upstream()
    service, store = _service(handler, tmp_path)
    store.upsert_mapping(_mapping("request", "request/request", database_id=10101))
    store.upsert_mapping(_mapping("undici", "nodejs/undici", database_id=20202))
    store.upsert_repository(_snapshot(10101, "request/request"))
    store.upsert_repository(_snapshot(20202, "nodejs/undici"))

    result = run(service.compare_packages("npm", ["request", "undici"]))

    assert [item.outcome.status for item in result.items] == ["assessed", "assessed"]
    assert handler.requests == []


@pytest.mark.parametrize(
    "names",
    [
        ["request"],
        [],
        ["a", "b", "c", "d", "e"],
        ["request", "  "],
        ["request", "undici,got"],
    ],
)
def test_compare_rejects_invalid_name_sets(tmp_path, names: list[str]) -> None:
    handler = Upstream()
    service, _store = _service(handler, tmp_path)

    with pytest.raises(ValueError):
        run(service.compare_packages("npm", names))


# ---------------------------------------------------------------------------
# Repository detail
# ---------------------------------------------------------------------------


def test_inspect_repo_serves_cached_snapshot_without_network(tmp_path) -> None:
    handler = Upstream()
    service, store = _service(handler, tmp_path)
    store.upsert_repository(_snapshot(10101, "request/request"))

    detail = run(service.inspect_repo(10101))

    assert detail is not None
    assert detail.repository.database_id == 10101
    assert detail.cache_stale is False
    assert detail.outcome.status == "assessed"
    assert detail.outcome.verdict is not None
    assert handler.requests == []


def test_inspect_repo_refresh_fetches_and_persists(tmp_path) -> None:
    handler = Upstream(
        repos={"request/request": _graphql_repo(10101, "request/request", commits_4w=99)},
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
    service, store = _service(handler, tmp_path)
    store.upsert_repository(
        _snapshot(10101, "request/request", fetched_at=FIXED_NOW - timedelta(days=30), commits_4w=1)
    )

    detail = run(service.inspect_repo(10101, refresh=True))

    assert detail is not None
    assert detail.repository.commits_4w == 99
    assert store.get_repository(10101).commits_4w == 99
    assert any(path.endswith("/repositories/10101") for path in handler.requests)


def test_inspect_repo_returns_none_when_unknown_and_no_token(tmp_path) -> None:
    handler = Upstream()
    service, _store = _service(handler, tmp_path, token=None)

    assert run(service.inspect_repo(999)) is None


def test_inspect_repo_refresh_without_token_serves_cache(tmp_path) -> None:
    handler = Upstream()
    service, store = _service(handler, tmp_path, token=None)
    store.upsert_repository(
        _snapshot(10101, "request/request", fetched_at=FIXED_NOW - timedelta(days=30))
    )

    detail = run(service.inspect_repo(10101, refresh=True))

    assert detail is not None
    assert detail.repository.database_id == 10101
    assert detail.cache_stale is True
    assert handler.requests == []


# ---------------------------------------------------------------------------
# Markdown export
# ---------------------------------------------------------------------------


def test_render_scan_markdown_includes_summary_table_and_quota(tmp_path) -> None:
    handler = Upstream(
        deps={"request": "request/request", "golang.org/x/net": None},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    service, _store = _service(handler, tmp_path)
    manifest = json.dumps(
        {"dependencies": {"request": "^2.88.2", "golang.org/x/net": "v0.30.0"}}
    )

    scan = run(service.analyze_manifest(manifest, filename="package.json"))
    markdown = service.render_scan_markdown(scan)

    assert markdown.startswith("# DepPulse 依赖清单审计报告")
    assert "## 扫描摘要" in markdown
    assert "## 逐包评估" in markdown
    assert "## 配额与降级" in markdown
    header = "| 包 | 状态 | 健康分 | 等级 | database_id | Bus Factor | 风险标签 | 替代方案 |"
    assert header in markdown
    assert "10101" in markdown
    assert "undici" in markdown
    assert "unmapped" in markdown
    assert "authenticated" in markdown
    assert TOKEN not in markdown
    assert markdown.endswith("\n")


# ---------------------------------------------------------------------------
# Non-GitHub hosts are Not Assessable, not Unmapped
# ---------------------------------------------------------------------------


def test_non_github_host_is_not_assessable_with_unsupported_host_reason(tmp_path) -> None:
    from urllib.parse import unquote

    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requests.append(url)
        if url.startswith("https://api.deps.dev/"):
            name = unquote(url.split("/packages/", 1)[1].split("/versions/", 1)[0])
            if name == "gitlab-lib":
                return _json_response(
                    {
                        "relatedProjects": [
                            {
                                "projectKey": {"id": "gitlab.com/group/project"},
                                "relationType": "SOURCE_REPO",
                            }
                        ]
                    }
                )
            return _json_response({}, status=404)
        return _json_response({}, status=404)

    manifest = json.dumps({"dependencies": {"gitlab-lib": "^1.0.0"}})
    service, _store = _service(handler, tmp_path)  # type: ignore[arg-type]

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "not_assessable"
    assert item.outcome.reason == "unsupported_host"
    assert item.outcome.verdict is None
    assert item.outcome.message == "仓库托管于 gitlab.com，当前仅支持 GitHub 仓库健康度取数"
    assert item.repository is None
    assert scan.unmapped_count == 0
    assert scan.not_assessable_count == 1
    assert not any("/graphql" in url for url in requests)


def test_package_without_repository_remains_unmapped(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"golang.org/x/net": "v0.30.0"}})
    handler = Upstream(deps={"golang.org/x/net": None})
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))

    item = scan.items[0]
    assert item.outcome.status == "unmapped"
    assert item.outcome.verdict is None
    assert item.outcome.message is not None


# ---------------------------------------------------------------------------
# Bus Factor export cell distinguishes unsampled data
# ---------------------------------------------------------------------------


def test_markdown_bus_factor_cell_reports_unsampled_instead_of_zero(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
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
    service, store = _service(handler, tmp_path)
    store.upsert_repository(_snapshot(10101, "request/request", recent_human_commits=None))

    scan = run(service.analyze_manifest(manifest))
    markdown = service.render_scan_markdown(scan)

    assert "未采样" in markdown
    assert "0 位 / -" not in markdown


def test_markdown_uses_quota_exhausted_terminology_not_rate_limit(tmp_path) -> None:
    manifest = json.dumps({"dependencies": {"request": "^2.88.2"}})
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    service, _store = _service(handler, tmp_path)

    scan = run(service.analyze_manifest(manifest))
    markdown = service.render_scan_markdown(scan)

    assert "是否触发配额耗尽" in markdown
    assert "限流" not in markdown



def test_service_reads_public_token_configured_property_not_private_token(
    tmp_path,
) -> None:
    handler = Upstream(
        deps={"request": "request/request"},
        repos={"request/request": _graphql_repo(10101, "request/request")},
    )
    store = DepPulseStore(tmp_path / "cache.db")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    class _TokenFlagOnly:
        """Expose only the public token flag; no private _token attribute exists."""

        token_configured = True

        async def fetch_repositories(self, *_args, **_kwargs):
            return {}, authenticated_quota(), {}

    service = DepPulseService(
        store,
        PackageMapperClient(client, now_fn=lambda: FIXED_NOW),
        _TokenFlagOnly(),  # type: ignore[arg-type]
        now_fn=lambda: FIXED_NOW,
    )

    quota = service._base_quota()  # noqa: SLF001 - asserts the public-flag wiring

    assert quota.token_configured is True
    assert quota.mode == "authenticated"

