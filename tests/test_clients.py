"""Behavior tests for upstream mapping and GitHub enrichment clients."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from deppulse.clients.github import (
    BATCH_SIZE,
    MISSING_TOKEN_REASON,
    GitHubEnrichmentClient,
)
from deppulse.clients.mapping import (
    PackageMapperClient,
    deduplicate_repo_slugs,
    normalize_repo_url,
)
from deppulse.models import PackageMapping, PackageRef, RepoSnapshot

FIXED_NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
TOKEN = "ghp_secret_token_value"

ALIAS_RE = re.compile(r'(\w+): repository\(owner: "([^"]+)", name: "([^"]+)"\)')


def run(coro):
    return asyncio.run(coro)


def _json_response(
    payload: object,
    status: int = 200,
    headers: dict | None = None,
) -> httpx.Response:
    return httpx.Response(status, json=payload, headers=headers or {})


def _mapper(handler, now=FIXED_NOW) -> PackageMapperClient:
    return PackageMapperClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        now_fn=lambda: now,
    )


def _enricher(handler, token: str | None = TOKEN, now=FIXED_NOW) -> GitHubEnrichmentClient:
    return GitHubEnrichmentClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        token=token,
        now_fn=lambda: now,
    )


def _commit(login: str, email: str, name: str, date: str) -> dict:
    return {
        "committedDate": date,
        "author": {"name": name, "email": email, "user": {"login": login}},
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
        else [_commit("alice", "alice@example.com", "Alice", "2026-11-10T00:00:00Z")]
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


def _graphql_handler(repos, *, rate_limit=None, status=200, errors=None):
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if not request.url.path.endswith("/graphql"):
            return _json_response({}, status=404)
        body = json.loads(request.content)
        calls.append(body)
        data: dict = {}
        collected: list = []
        for alias, owner, name in ALIAS_RE.findall(body.get("query", "")):
            key = (owner + "/" + name).lower()
            node = repos.get(key) if isinstance(repos, dict) else None
            if node is None:
                data[alias] = None
                collected.append(
                    {
                        "type": "NOT_FOUND",
                        "path": [alias],
                        "message": "Could not resolve to a Repository",
                    }
                )
            else:
                data[alias] = node
        data["rateLimit"] = rate_limit or {
            "limit": 5000,
            "cost": 1,
            "remaining": 4999,
            "resetAt": "2026-11-25T13:00:00Z",
        }
        payload: dict = {"data": data}
        merged = collected + list(errors or [])
        if merged:
            payload["errors"] = merged
        return _json_response(payload, status=status)

    handler.calls = calls  # type: ignore[attr-defined]
    return handler


# --------------------------------------------------------------------------
# Repository URL normalization
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("git+https://github.com/Owner/Repo.git", ("github.com", "Owner/Repo")),
        ("git+ssh://git@github.com/owner/repo.git", ("github.com", "owner/repo")),
        ("ssh://git@github.com/owner/repo", ("github.com", "owner/repo")),
        ("git://github.com/owner/repo.git", ("github.com", "owner/repo")),
        ("git@github.com:owner/repo.git", ("github.com", "owner/repo")),
        ("github:owner/repo", ("github.com", "owner/repo")),
        ("https://gitlab.com/group/sub/project.git", ("gitlab.com", "group/sub/project")),
        ("https://bitbucket.org/team/repo", ("bitbucket.org", "team/repo")),
    ],
)
def test_normalize_repo_url_variants(raw: str, expected: tuple[str, str]) -> None:
    assert normalize_repo_url(raw) == expected


def test_normalize_repo_url_rejects_blank_and_non_url() -> None:
    assert normalize_repo_url("") == (None, None)
    assert normalize_repo_url(None) == (None, None)
    assert normalize_repo_url("not a url") == (None, None)


# --------------------------------------------------------------------------
# deps.dev
# --------------------------------------------------------------------------


def test_deps_dev_pinned_version_maps_related_project() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return _json_response(
            {
                "relatedProjects": [
                    {
                        "projectKey": {"id": "gitlab.com/other/repo"},
                        "relationType": "OTHER",
                        "relationProvenance": "UNVERIFIED_METADATA",
                    },
                    {
                        "projectKey": {"id": "github.com/psf/requests"},
                        "relationType": "SOURCE_REPO",
                        "relationProvenance": "UNVERIFIED_METADATA",
                    },
                ],
                "isDeprecated": True,
                "deprecatedReason": "use httpx",
                "advisoryKeys": [{"id": "GHSA-1"}, {"id": "GHSA-2"}],
                "links": [{"label": "HOMEPAGE", "url": "https://requests.dev"}],
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001 - test inspects injected client
            return await mapper.resolve(
                PackageRef(ecosystem="pypi", name="requests", version="2.32.0")
            )

    mapping = run(scenario())

    assert seen_urls[0] == (
        "https://api.deps.dev/v3/systems/PYPI/packages/requests/versions/2.32.0"
    )
    assert (mapping.repo_host, mapping.repo_full_name) == ("github.com", "psf/requests")
    assert mapping.is_deprecated is True
    assert mapping.deprecated_reason == "use httpx"
    assert mapping.advisory_ids == ["GHSA-1", "GHSA-2"]
    assert mapping.homepage_url == "https://requests.dev"
    assert mapping.source == "deps.dev"
    assert mapping.fetched_at == FIXED_NOW


def test_deps_dev_unpinned_uses_is_default_version() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if "/versions/" in str(request.url):
            return _json_response(
                {
                    "relatedProjects": [
                        {
                            "projectKey": {"id": "github.com/gin-gonic/gin"},
                            "relationType": "SOURCE_REPO",
                        }
                    ]
                }
            )
        return _json_response(
            {
                "versions": [
                    {"versionKey": {"version": "1.0.0"}, "isDefault": False},
                    {"versionKey": {"version": "1.9.1"}, "isDefault": True},
                ]
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="go", name="github.com/gin-gonic/gin")
            )

    mapping = run(scenario())

    assert seen_urls[0] == (
        "https://api.deps.dev/v3/systems/GO/packages/github.com%2Fgin-gonic%2Fgin"
    )
    assert seen_urls[1].endswith("/versions/1.9.1")
    assert mapping.repo_full_name == "gin-gonic/gin"
    assert mapping.version_key == ""


def test_deps_dev_never_calls_get_project_for_scorecard() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return _json_response({"relatedProjects": []})

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="npm", name="lodash", version="4.17.21")
            )

    run(scenario())
    assert not any("/v3/projects/" in url for url in seen_urls)


# --------------------------------------------------------------------------
# npm registry fallback
# --------------------------------------------------------------------------


def test_npm_single_version_fallback_never_sends_install_v1_header() -> None:
    npm_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.deps.dev"):
            return _json_response({"relatedProjects": []})
        npm_requests.append(request)
        return _json_response(
            {
                "repository": {
                    "type": "git",
                    "url": "git+https://github.com/babel/babel.git",
                    "directory": "packages/babel-core",
                },
                "deprecated": "no longer maintained",
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="npm", name="@babel/core", version="7.25.2")
            )

    mapping = run(scenario())

    assert len(npm_requests) == 1
    assert npm_requests[0].url.path == "/@babel/core/7.25.2"
    accept = npm_requests[0].headers.get("accept", "")
    assert "install-v1" not in accept
    assert (mapping.repo_host, mapping.repo_full_name) == ("github.com", "babel/babel")
    assert mapping.monorepo_dir == "packages/babel-core"
    assert mapping.is_deprecated is True
    assert mapping.deprecated_reason == "no longer maintained"


def test_npm_unpinned_hits_latest_version_endpoint() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.deps.dev"):
            return _json_response({"relatedProjects": []})
        seen.append(url)
        return _json_response({"repository": "github:lodash/lodash"})

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(PackageRef(ecosystem="npm", name="lodash"))

    mapping = run(scenario())

    assert seen == ["https://registry.npmjs.org/lodash/latest"]
    assert mapping.repo_full_name == "lodash/lodash"


# --------------------------------------------------------------------------
# PyPI PEP 753 + yanked
# --------------------------------------------------------------------------


def test_pypi_pep753_project_urls_and_yanked_flag() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.deps.dev"):
            return _json_response({"relatedProjects": []})
        assert url == "https://pypi.org/pypi/requests/2.32.0/json"
        return _json_response(
            {
                "info": {
                    "yanked": True,
                    "yanked_reason": "broken release",
                    "home_page": "https://requests.dev",
                    "project_urls": {
                        "Homepage": "https://requests.dev",
                        "Source Code": "https://github.com/psf/requests",
                        "Issue Tracker": "https://github.com/psf/requests/issues",
                    },
                }
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="pypi", name="requests", version="2.32.0")
            )

    mapping = run(scenario())

    assert (mapping.repo_host, mapping.repo_full_name) == ("github.com", "psf/requests")
    assert mapping.is_yanked is True
    assert mapping.yanked_reason == "broken release"
    assert mapping.homepage_url == "https://requests.dev"


def test_pypi_prefers_pep753_source_over_homepage() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith("https://api.deps.dev"):
            return _json_response({"relatedProjects": []})
        return _json_response(
            {
                "info": {
                    "yanked": False,
                    "project_urls": {
                        "Homepage": "https://example.com",
                        "Repository": "https://github.com/pallets/flask",
                    },
                }
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="pypi", name="flask", version="3.0.0")
            )

    mapping = run(scenario())

    assert (mapping.repo_host, mapping.repo_full_name) == ("github.com", "pallets/flask")
    assert mapping.homepage_url == "https://example.com"


def test_pypi_unpinned_uses_project_json_endpoint() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.deps.dev"):
            return _json_response({"relatedProjects": []})
        seen.append(url)
        return _json_response(
            {
                "info": {
                    "yanked": False,
                    "project_urls": {"Repository": "https://gitlab.com/pallets/flask.git"},
                }
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(PackageRef(ecosystem="pypi", name="flask"))

    mapping = run(scenario())

    assert seen == ["https://pypi.org/pypi/flask/json"]
    assert (mapping.repo_host, mapping.repo_full_name) == ("gitlab.com", "pallets/flask")


# --------------------------------------------------------------------------
# Go inference
# --------------------------------------------------------------------------


def test_go_module_path_github_is_inferred_when_deps_dev_misses() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"relatedProjects": []})

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="go", name="github.com/kubernetes/client-go/v2")
            )

    mapping = run(scenario())

    assert (mapping.repo_host, mapping.repo_full_name) == (
        "github.com",
        "kubernetes/client-go",
    )
    assert mapping.source == "go-inference"


def test_go_vanity_module_without_repo_stays_unmapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"relatedProjects": []})

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(PackageRef(ecosystem="go", name="golang.org/x/net"))

    mapping = run(scenario())

    assert mapping.repo_host is None
    assert mapping.repo_full_name is None


# --------------------------------------------------------------------------
# Monorepo deduplication
# --------------------------------------------------------------------------


def test_deduplicate_repo_slugs_groups_case_insensitively() -> None:
    mappings = [
        PackageMapping(
            ecosystem="npm",
            name="@babel/core",
            version="7.25.2",
            repo_host="github.com",
            repo_full_name="babel/babel",
            fetched_at=FIXED_NOW,
        ),
        PackageMapping(
            ecosystem="npm",
            name="@babel/parser",
            version="7.25.2",
            repo_host="github.com",
            repo_full_name="Babel/Babel",
            fetched_at=FIXED_NOW,
        ),
        PackageMapping(
            ecosystem="pypi",
            name="requests",
            repo_host="github.com",
            repo_full_name="psf/requests",
            fetched_at=FIXED_NOW,
        ),
        PackageMapping(ecosystem="go", name="golang.org/x/net", fetched_at=FIXED_NOW),
    ]

    groups = deduplicate_repo_slugs(mappings)

    assert set(groups) == {"babel/babel", "psf/requests"}
    assert [m.name for m in groups["babel/babel"]] == ["@babel/core", "@babel/parser"]


# --------------------------------------------------------------------------
# GitHub GraphQL enrichment
# --------------------------------------------------------------------------


def test_github_without_token_degrades_without_calling_graphql() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _json_response({"data": {}})

    async def scenario():
        enricher = _enricher(handler, token=None)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["psf/requests"])

    snapshots, quota, redirects = run(scenario())

    assert requests == []
    assert snapshots == {}
    assert redirects == {}
    assert quota.token_configured is False
    assert quota.mode == "degraded"
    assert quota.degraded is True
    assert quota.degraded_reason == MISSING_TOKEN_REASON
    assert "GITHUB_TOKEN" in quota.degraded_reason


def test_github_graphql_batches_chunks_of_ten_to_fifteen() -> None:
    repos = {}
    slugs = []
    for index in range(27):
        slug = "owner" + str(index) + "/repo" + str(index)
        slugs.append(slug)
        repos[slug] = _graphql_repo(1000 + index, slug)
    handler = _graphql_handler(repos)

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(slugs + [slugs[0].upper()])

    snapshots, quota, redirects = run(scenario())

    assert 10 <= BATCH_SIZE <= 15
    assert len(handler.calls) == 3  # type: ignore[attr-defined]
    since4w = handler.calls[0]["variables"]["since4w"]  # type: ignore[attr-defined]
    assert since4w == (FIXED_NOW - timedelta(days=28)).isoformat().replace("+00:00", "Z")
    counts = [len(ALIAS_RE.findall(call["query"])) for call in handler.calls]  # type: ignore[attr-defined]
    assert counts == [BATCH_SIZE, BATCH_SIZE, 27 - 2 * BATCH_SIZE]
    assert len(snapshots) == 27
    assert redirects == {}
    assert quota.token_configured is True
    assert quota.mode == "authenticated"
    assert quota.degraded is False


def test_github_graphql_excludes_pull_requests_from_issue_counts() -> None:
    query_holder: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        query_holder.append(body["query"])
        payload = _graphql_handler(
            {"public-apis/public-apis": _graphql_repo(41795826, "public-apis/public-apis")}
        )(request)
        return payload

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["public-apis/public-apis"])

    snapshots, _, _ = run(scenario())

    query = query_holder[0]
    assert "states: OPEN" in query
    assert "states: CLOSED" in query
    assert "open_issues_count" not in query
    snapshot = snapshots["public-apis/public-apis"]
    assert snapshot.open_issues == 5
    assert snapshot.closed_issues == 20


def test_github_graphql_computes_bus_factor_from_recent_history() -> None:
    nodes = [
        _commit("alice", "alice@example.com", "Alice", "2026-11-01T00:00:00Z"),
        _commit("alice", "alice@example.com", "Alice", "2026-11-02T00:00:00Z"),
        _commit("alice", "alice@example.com", "Alice", "2026-11-03T00:00:00Z"),
        _commit("dependabot[bot]", "bot@example.com", "dependabot", "2026-11-04T00:00:00Z"),
        _commit("bob", "bob@example.com", "Bob", "2026-11-05T00:00:00Z"),
    ]
    handler = _graphql_handler(
        {"acme/widgets": _graphql_repo(555, "acme/widgets", nodes=nodes)}
    )

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["acme/widgets"])

    snapshots, _, _ = run(scenario())

    snapshot = snapshots["acme/widgets"]
    assert snapshot.recent_human_commits == 4
    assert snapshot.unique_human_authors == 2
    assert snapshot.top_author_share == 0.75
    assert snapshot.commits_4w == 12
    assert snapshot.stars == 100
    assert snapshot.forks == 10
    assert snapshot.language == "Python"


def _redirect_handler(graphql_repos: dict[str, dict]):
    """Serve a 301 for facebook/react plus an optional GraphQL canonical target."""
    graphql = _graphql_handler(graphql_repos)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/graphql"):
            return graphql(request)
        if request.url.path == "/repos/facebook/react":
            return httpx.Response(
                301,
                headers={"Location": "https://api.github.com/repositories/10270250"},
            )
        if request.url.path == "/repositories/10270250":
            return _json_response(
                {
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
            )
        return _json_response({}, status=404)

    return handler


def test_github_301_transfer_records_previous_names_and_reenriches_graphql() -> None:
    handler = _redirect_handler(
        {
            "react/react": _graphql_repo(
                10270250,
                "react/react",
                open_issues=42,
                closed_issues=500,
                commits_4w=77,
                nodes=[
                    _commit("alice", "alice@example.com", "Alice", "2026-11-01T00:00:00Z"),
                    _commit("alice", "alice@example.com", "Alice", "2026-11-02T00:00:00Z"),
                ],
            )
        }
    )
    existing = {
        "old/react": RepoSnapshot(
            database_id=10270250,
            full_name="old/react",
            previous_names=["reallyold/react"],
            fetched_at=FIXED_NOW,
        )
    }

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(
                ["facebook/react"], existing_by_slug=existing
            )

    snapshots, _, redirects = run(scenario())

    snapshot = snapshots["facebook/react"]
    assert snapshot.database_id == 10270250
    assert snapshot.full_name == "react/react"
    assert snapshot.previous_names == [
        "reallyold/react",
        "old/react",
        "facebook/react",
    ]
    assert redirects == {"facebook/react": "react/react"}
    assert snapshot.open_issues == 42
    assert snapshot.closed_issues == 500
    assert snapshot.commits_4w == 77
    assert snapshot.recent_human_commits == 2
    assert snapshot.top_author_share == 1.0


def test_github_301_transfer_falls_back_to_null_issues_without_graphql() -> None:
    handler = _redirect_handler({})

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["facebook/react"])

    snapshots, _, redirects = run(scenario())

    snapshot = snapshots["facebook/react"]
    assert snapshot.full_name == "react/react"
    assert snapshot.previous_names == ["facebook/react"]
    assert redirects == {"facebook/react": "react/react"}
    # open_issues_count (900) mixes PRs, so it must never leak into open_issues.
    assert snapshot.open_issues is None
    assert snapshot.closed_issues is None


def test_github_rest_redirect_is_not_followed_automatically() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/repos/"):
            seen.append(request.url.path)
        if request.url.path == "/repos/facebook/react":
            return httpx.Response(
                301, headers={"Location": "https://api.github.com/repositories/1"}
            )
        return _json_response({}, status=404)

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["facebook/react"])

    snapshots, _, _ = run(scenario())

    assert seen == ["/repos/facebook/react"]
    assert snapshots == {}


def test_github_rate_limited_403_degrades_with_reset_time() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response(
            {"message": "API rate limit exceeded"},
            status=403,
            headers={"x-ratelimit-reset": "1794000000", "x-ratelimit-remaining": "0"},
        )

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["acme/widgets"])

    snapshots, quota, _ = run(scenario())

    assert snapshots == {}
    assert quota.token_configured is True
    assert quota.mode == "rate_limited"
    assert quota.rate_limited is True
    assert quota.degraded is True
    assert quota.reset_at == datetime.fromtimestamp(1794000000, tz=UTC)
    assert TOKEN not in json.dumps(quota.model_dump(mode="json"))


def test_github_graphql_rate_limited_error_degrades() -> None:
    handler = _graphql_handler(
        {},
        errors=[{"type": "RATE_LIMITED", "message": "API rate limit exceeded"}],
    )

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["acme/widgets"])

    _, quota, _ = run(scenario())

    assert quota.mode == "rate_limited"
    assert quota.rate_limited is True
    assert quota.reset_at == datetime(2026, 11, 25, 13, 0, tzinfo=UTC)


def test_github_invalid_token_401_degrades_without_leaking_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"message": "Bad credentials"}, status=401)

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["acme/widgets"])

    _, quota, _ = run(scenario())

    assert quota.mode == "degraded"
    assert quota.degraded is True
    serialized = json.dumps(quota.model_dump(mode="json"))
    assert TOKEN not in serialized
    assert "Bad credentials" not in serialized


def test_github_fetch_repository_by_id_uses_rest_then_graphql() -> None:
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/repositories/10270250":
            return _json_response(
                {
                    "id": 10270250,
                    "full_name": "facebook/react",
                    "pushed_at": "2026-11-21T00:00:00Z",
                }
            )
        return _graphql_handler(
            {"facebook/react": _graphql_repo(10270250, "facebook/react")}
        )(request)

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repository_by_id(10270250)

    snapshot, quota = run(scenario())

    assert seen_paths[0] == "/repositories/10270250"
    assert seen_paths[1] == "/graphql"
    assert snapshot is not None
    assert snapshot.database_id == 10270250
    assert snapshot.full_name == "facebook/react"
    assert snapshot.commits_4w == 12
    assert quota.token_configured is True


# --------------------------------------------------------------------------
# deps.dev pinned-version 404 fallback + conditional registry fallback
# --------------------------------------------------------------------------


def test_deps_dev_pinned_version_404_falls_back_to_default_version() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen_urls.append(url)
        if url.startswith("https://registry.npmjs.org/"):
            return _json_response({}, status=404)
        if url.endswith("/packages/left-pad/versions/9.9.9"):
            return _json_response({}, status=404)
        if url.endswith("/packages/left-pad"):
            return _json_response(
                {
                    "versions": [
                        {"versionKey": {"version": "1.0.0"}, "isDefault": False},
                        {"versionKey": {"version": "1.3.0"}, "isDefault": True},
                    ]
                }
            )
        if url.endswith("/packages/left-pad/versions/1.3.0"):
            return _json_response(
                {
                    "relatedProjects": [
                        {
                            "projectKey": {"id": "github.com/stevemao/left-pad"},
                            "relationType": "SOURCE_REPO",
                        }
                    ]
                }
            )
        return _json_response({}, status=404)

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="npm", name="left-pad", version="9.9.9")
            )

    mapping = run(scenario())

    assert seen_urls[0].endswith("/packages/left-pad/versions/9.9.9")
    assert seen_urls[1].endswith("/packages/left-pad")
    assert seen_urls[2].endswith("/packages/left-pad/versions/1.3.0")
    assert (mapping.repo_host, mapping.repo_full_name) == (
        "github.com",
        "stevemao/left-pad",
    )
    assert mapping.source == "deps.dev"


def test_npm_pinned_version_404_falls_back_to_latest() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.deps.dev"):
            return _json_response({}, status=404)
        seen.append(url)
        if url.endswith("/left-pad/9.9.9"):
            return _json_response({}, status=404)
        return _json_response({"repository": "github:stevemao/left-pad"})

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="npm", name="left-pad", version="9.9.9")
            )

    mapping = run(scenario())

    assert seen == [
        "https://registry.npmjs.org/left-pad/9.9.9",
        "https://registry.npmjs.org/left-pad/latest",
    ]
    assert mapping.repo_full_name == "stevemao/left-pad"


def test_pypi_pinned_version_404_falls_back_to_project_json() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.deps.dev"):
            return _json_response({}, status=404)
        seen.append(url)
        if url.endswith("/pypi/flask/9.9.9/json"):
            return _json_response({}, status=404)
        return _json_response(
            {"info": {"project_urls": {"Repository": "https://github.com/pallets/flask"}}}
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="pypi", name="flask", version="9.9.9")
            )

    mapping = run(scenario())

    assert seen == [
        "https://pypi.org/pypi/flask/9.9.9/json",
        "https://pypi.org/pypi/flask/json",
    ]
    assert mapping.repo_full_name == "pallets/flask"


def test_healthy_deps_dev_hit_skips_npm_registry_call() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        return _json_response(
            {
                "relatedProjects": [
                    {
                        "projectKey": {"id": "github.com/pallets/flask"},
                        "relationType": "SOURCE_REPO",
                    }
                ]
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="npm", name="flask-like", version="1.0.0")
            )

    mapping = run(scenario())

    assert seen == [
        "https://api.deps.dev/v3/systems/NPM/packages/flask-like/versions/1.0.0"
    ]
    assert mapping.repo_full_name == "pallets/flask"


def test_healthy_deps_dev_hit_skips_pypi_registry_unless_deprecated() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen.append(url)
        if url.startswith("https://pypi.org"):
            return _json_response({}, status=404)
        return _json_response(
            {
                "relatedProjects": [
                    {
                        "projectKey": {"id": "github.com/psf/requests"},
                        "relationType": "SOURCE_REPO",
                    }
                ],
                "isDeprecated": True,
                "deprecatedReason": "use httpx",
            }
        )

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="pypi", name="requests", version="2.32.0")
            )

    mapping = run(scenario())

    # deps.dev hit is reused; PyPI is still consulted because the package is deprecated,
    # and the pinned release 404 falls back to the project-level payload.
    assert seen == [
        "https://api.deps.dev/v3/systems/PYPI/packages/requests/versions/2.32.0",
        "https://pypi.org/pypi/requests/2.32.0/json",
        "https://pypi.org/pypi/requests/json",
    ]
    assert mapping.repo_full_name == "psf/requests"
    assert mapping.is_deprecated is True
    assert mapping.deprecated_reason == "use httpx"


def test_non_github_host_is_kept_distinct_from_github() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith("https://api.deps.dev"):
            return _json_response(
                {
                    "relatedProjects": [
                        {
                            "projectKey": {"id": "gitlab.com/gitlab-org/gitlab"},
                            "relationType": "SOURCE_REPO",
                        }
                    ]
                }
            )
        return _json_response({}, status=404)

    async def scenario():
        mapper = _mapper(handler)
        async with mapper._client:  # noqa: SLF001
            return await mapper.resolve(
                PackageRef(ecosystem="pypi", name="gitlab-lib", version="1.0.0")
            )

    mapping = run(scenario())

    assert mapping.repo_host == "gitlab.com"
    assert mapping.repo_full_name == "gitlab-org/gitlab"
    assert mapping.repo_host != "github.com"


# --------------------------------------------------------------------------
# Missing Bus Factor samples stay None
# --------------------------------------------------------------------------


def test_rest_snapshot_records_missing_commit_sample_as_none() -> None:
    handler = _redirect_handler({})

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["facebook/react"])

    snapshots, _, _ = run(scenario())

    snapshot = snapshots["facebook/react"]
    assert snapshot.recent_human_commits is None
    assert snapshot.unique_human_authors is None


def test_graphql_snapshot_without_history_keeps_commit_sample_none() -> None:
    repo = _graphql_repo(777, "acme/no-history")
    repo["recentHistory"] = {"defaultBranchRef": None}
    handler = _graphql_handler({"acme/no-history": repo})

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["acme/no-history"])

    snapshots, _, _ = run(scenario())

    snapshot = snapshots["acme/no-history"]
    assert snapshot.recent_human_commits is None
    assert snapshot.top_author_share is None


def test_graphql_snapshot_with_history_keeps_measured_count() -> None:
    nodes = [
        _commit("alice", "alice@example.com", "Alice", "2026-11-01T00:00:00Z"),
        _commit("bob", "bob@example.com", "Bob", "2026-11-02T00:00:00Z"),
    ]
    handler = _graphql_handler(
        {"acme/history": _graphql_repo(778, "acme/history", nodes=nodes)}
    )

    async def scenario():
        enricher = _enricher(handler)
        async with enricher._client:  # noqa: SLF001
            return await enricher.fetch_repositories(["acme/history"])

    snapshots, _, _ = run(scenario())

    assert snapshots["acme/history"].recent_human_commits == 2


def test_github_client_exposes_token_configured_property() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return _json_response({"data": {}})

    with_token = _enricher(handler, token=TOKEN)
    without_token = _enricher(handler, token=None)

    assert with_token.token_configured is True
    assert without_token.token_configured is False

