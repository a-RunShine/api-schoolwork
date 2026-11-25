"""GitHub GraphQL batch enrichment with REST 301 transfer recovery."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from deppulse.models import QuotaStatus, RateLimitBucket, RepoSnapshot
from deppulse.scoring import compute_bus_factor
from deppulse.utils import default_now, ensure_utc, merge_previous_names

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"
GITHUB_REST_BASE = "https://api.github.com"

BATCH_SIZE = 12
REDIRECT_STATUSES = frozenset({301, 302, 307, 308})
MISSING_TOKEN_REASON = "GITHUB_TOKEN 未配置，无法执行 GraphQL 批量取数"
INVALID_TOKEN_REASON = "GITHUB_TOKEN 无效或已过期，GraphQL 批量取数不可用"
RATE_LIMITED_REASON = "GitHub GraphQL 配额已耗尽，返回降级结果"

_REPO_FIELDS = """
    id
    databaseId
    nameWithOwner
    description
    primaryLanguage { name }
    isArchived
    pushedAt
    stargazerCount
    forkCount
    hasIssuesEnabled
    openIssues: issues(first: 1, states: OPEN) { totalCount }
    closedIssues: issues(first: 1, states: CLOSED) { totalCount }
    commits4w: defaultBranchRef {
      target {
        ... on Commit {
          history(since: $since4w, first: 1) { totalCount }
        }
      }
    }
    recentHistory: defaultBranchRef {
      target {
        ... on Commit {
          history(first: 100) {
            totalCount
            nodes {
              committedDate
              author { name email user { login } }
            }
          }
        }
      }
    }
"""


SINCE_4W_DAYS = 28


def _since4w(fetched_at: datetime) -> str:
    """Render the GraphQL GitTimestamp for the four-week commit window."""
    return (fetched_at - timedelta(days=SINCE_4W_DAYS)).isoformat().replace("+00:00", "Z")


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return ensure_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def _split_slug(slug: str) -> tuple[str, str] | None:
    parts = slug.strip().strip("/").split("/")
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if not owner or not repo:
        return None
    return owner, repo


def _escape_graphql(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _render_query(slugs: list[str]) -> str:
    blocks: list[str] = []
    for index, slug in enumerate(slugs):
        parts = _split_slug(slug)
        if parts is None:
            continue
        owner, repo = parts
        blocks.append(
            f'  r{index}: repository(owner: "{_escape_graphql(owner)}", '
            f'name: "{_escape_graphql(repo)}") {{{_REPO_FIELDS}}}'
        )
    return (
        "query BatchRepoHealth($since4w: GitTimestamp!) {\n"
        + "\n".join(blocks)
        + "\n  rateLimit { limit cost remaining resetAt }\n}\n"
    )


def _total_count(connection: Any) -> int | None:
    if not isinstance(connection, dict):
        return None
    total = connection.get("totalCount")
    return int(total) if isinstance(total, int) else None


def _default_branch_target(repo: dict[str, Any], container_key: str) -> Any:
    container = repo.get(container_key)
    if not isinstance(container, dict):
        return None
    branch = container.get("defaultBranchRef")
    if not isinstance(branch, dict):
        return None
    return branch.get("target")


def _commits_4w(repo: dict[str, Any]) -> int | None:
    target = _default_branch_target(repo, "commits4w")
    if not isinstance(target, dict):
        return None
    return _total_count(target.get("history"))


def _recent_history(repo: dict[str, Any]) -> dict[str, Any] | None:
    """Return the default branch's commit history connection, when GitHub sampled it."""
    target = _default_branch_target(repo, "recentHistory")
    if not isinstance(target, dict):
        return None
    history = target.get("history")
    return history if isinstance(history, dict) else None


def _recent_commit_nodes(repo: dict[str, Any]) -> list[dict[str, Any]]:
    history = _recent_history(repo)
    if history is None:
        return []
    nodes = history.get("nodes")
    if not isinstance(nodes, list):
        return []
    return [node for node in nodes if isinstance(node, dict)]


def _measured_human_commits(repo: dict[str, Any], measured: int) -> int | None:
    """Keep the measured count only when a commit history sample was actually returned."""
    return measured if _recent_history(repo) is not None else None


def _merged_previous_names(
    prior: RepoSnapshot | None,
    *,
    requested_slug: str,
    canonical_full_name: str,
) -> list[str]:
    """Collect prior/requested names and delegate canonical merge semantics."""
    existing: list[str] = []
    extra: list[str] = []
    if prior is not None:
        existing.extend(prior.previous_names)
        if prior.full_name:
            extra.append(prior.full_name)
    if requested_slug:
        extra.append(requested_slug)
    return merge_previous_names(
        existing,
        current_full_name=canonical_full_name,
        extra_names=extra,
    )


def _snapshot_from_graphql(
    repo: dict[str, Any],
    requested_slug: str,
    fetched_at: datetime,
    prior: RepoSnapshot | None,
) -> RepoSnapshot | None:
    database_id = repo.get("databaseId")
    if not isinstance(database_id, int) or database_id < 1:
        return None
    bus_factor = compute_bus_factor(_recent_commit_nodes(repo))
    full_name = str(repo.get("nameWithOwner") or requested_slug)
    has_issues = bool(repo.get("hasIssuesEnabled", True))
    language = repo.get("primaryLanguage")
    return RepoSnapshot(
        database_id=database_id,
        node_id=repo.get("id"),
        full_name=full_name,
        previous_names=_merged_previous_names(
            prior,
            requested_slug=requested_slug,
            canonical_full_name=full_name,
        ),
        description=repo.get("description"),
        language=language.get("name") if isinstance(language, dict) else None,
        is_archived=bool(repo.get("isArchived", False)),
        pushed_at=_parse_datetime(repo.get("pushedAt")),
        stars=repo.get("stargazerCount"),
        forks=repo.get("forkCount"),
        has_issues_enabled=has_issues,
        open_issues=_total_count(repo.get("openIssues")) if has_issues else None,
        closed_issues=_total_count(repo.get("closedIssues")) if has_issues else None,
        commits_4w=_commits_4w(repo),
        recent_human_commits=_measured_human_commits(repo, bus_factor.recent_human_commits),
        top_author_share=bus_factor.top_author_share,
        unique_human_authors=bus_factor.unique_human_authors,
        commit_window_days=bus_factor.window_span_days,
        fetched_at=fetched_at,
    )


def _snapshot_from_rest(
    payload: dict[str, Any],
    requested_slug: str,
    fetched_at: datetime,
    prior: RepoSnapshot | None,
) -> RepoSnapshot | None:
    database_id = payload.get("id")
    if not isinstance(database_id, int) or database_id < 1:
        return None
    full_name = str(payload.get("full_name") or requested_slug)
    has_issues = bool(payload.get("has_issues", True))
    return RepoSnapshot(
        database_id=database_id,
        node_id=payload.get("node_id"),
        full_name=full_name,
        previous_names=_merged_previous_names(
            prior,
            requested_slug=requested_slug,
            canonical_full_name=full_name,
        ),
        description=payload.get("description"),
        language=payload.get("language"),
        is_archived=bool(payload.get("archived", False)),
        pushed_at=_parse_datetime(payload.get("pushed_at")),
        stars=payload.get("stargazers_count"),
        forks=payload.get("forks_count"),
        has_issues_enabled=has_issues,
        # ADR-0002 / CODING_STANDARDS: open_issues_count mixes pull requests, so the
        # REST fallback must stay null until GraphQL supplies PR-excluded counts.
        open_issues=None,
        closed_issues=None,
        commits_4w=None,
        # No commit history is sampled over REST, so Bus Factor stays unsampled (None).
        recent_human_commits=None,
        top_author_share=None,
        unique_human_authors=None,
        commit_window_days=None,
        fetched_at=fetched_at,
    )


def _reset_at_from_headers(headers: httpx.Headers) -> datetime | None:
    raw = headers.get("x-ratelimit-reset")
    if not raw:
        return None
    try:
        return datetime.fromtimestamp(int(raw), tz=UTC)
    except (TypeError, ValueError):
        return None


def _reset_at_from_payload(payload: Any) -> datetime | None:
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    rate_limit = data.get("rateLimit")
    if not isinstance(rate_limit, dict):
        return None
    return _parse_datetime(rate_limit.get("resetAt"))


def _int_header(headers: httpx.Headers, name: str) -> int | None:
    raw = headers.get(name)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _database_id_from_location(location: str) -> int | None:
    if not location:
        return None
    path = urlsplit(location).path or location
    parts = unquote(path).rstrip("/").split("/")
    for index, part in enumerate(parts):
        if part == "repositories" and index + 1 < len(parts):
            try:
                return int(parts[index + 1])
            except ValueError:
                return None
    return None


def _quota_from_response(response: httpx.Response) -> QuotaStatus:
    return QuotaStatus(
        token_configured=True,
        mode="authenticated",
        limit=_int_header(response.headers, "x-ratelimit-limit"),
        remaining=_int_header(response.headers, "x-ratelimit-remaining"),
        reset_at=_reset_at_from_headers(response.headers),
    )


def _is_rate_limit_error(errors: Any) -> bool:
    if not isinstance(errors, list):
        return False
    for error in errors:
        if not isinstance(error, dict):
            continue
        if str(error.get("type", "")).upper() == "RATE_LIMITED":
            return True
        if "rate limit" in str(error.get("message", "")).lower():
            return True
    return False


class GitHubEnrichmentClient:
    """Fetch repository snapshots via batched GraphQL with REST 301 recovery."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        token: str | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._client = client
        self._token = token or None
        self._now_fn = now_fn or default_now

    @property
    def token_configured(self) -> bool:
        """Return whether a GitHub credential is available, without exposing its value."""
        return bool(self._token)

    async def fetch_repositories(
        self,
        slugs: list[str],
        existing_by_slug: dict[str, RepoSnapshot] | None = None,
    ) -> tuple[dict[str, RepoSnapshot], QuotaStatus, dict[str, str]]:
        """Fetch snapshots for deduplicated slugs in GraphQL batches of 10-15."""
        fetched_at = self._now_fn()
        if not self._token:
            return (
                {},
                QuotaStatus(
                    token_configured=False,
                    mode="degraded",
                    degraded=True,
                    degraded_reason=MISSING_TOKEN_REASON,
                ),
                {},
            )

        existing = self._normalized_existing(existing_by_slug)
        unique = self._dedupe_slugs(slugs)

        snapshots: dict[str, RepoSnapshot] = {}
        redirects: dict[str, str] = {}
        quota = QuotaStatus(token_configured=True, mode="authenticated")

        for start in range(0, len(unique), BATCH_SIZE):
            chunk = unique[start : start + BATCH_SIZE]
            chunk_snapshots, chunk_redirects, quota = await self._fetch_chunk(
                chunk, existing, fetched_at
            )
            snapshots.update(chunk_snapshots)
            redirects.update(chunk_redirects)
            if quota.rate_limited or quota.degraded:
                break

        return snapshots, quota, redirects

    async def fetch_repository_by_id(
        self, database_id: int
    ) -> tuple[RepoSnapshot | None, QuotaStatus]:
        """Resolve a canonical snapshot from a numeric database_id via REST + GraphQL."""
        fetched_at = self._now_fn()
        if not self._token:
            return None, QuotaStatus(
                token_configured=False,
                mode="degraded",
                degraded=True,
                degraded_reason=MISSING_TOKEN_REASON,
            )
        response = await self._request(
            "GET", GITHUB_REST_BASE + "/repositories/" + str(database_id)
        )
        if response is None:
            return None, QuotaStatus(
                token_configured=True,
                mode="degraded",
                degraded=True,
                degraded_reason="仓库按 database_id 查询失败",
            )
        quota = _quota_from_response(response)
        if response.status_code == 401:
            return None, quota.model_copy(
                update={
                    "mode": "degraded",
                    "degraded": True,
                    "degraded_reason": INVALID_TOKEN_REASON,
                }
            )
        if response.status_code in {403, 429}:
            quota = quota.model_copy(
                update={
                    "mode": "rate_limited",
                    "degraded": True,
                    "rate_limited": True,
                    "degraded_reason": RATE_LIMITED_REASON,
                }
            )
            return None, quota
        if response.status_code != 200:
            return None, quota

        payload = self._json(response)
        if not isinstance(payload, dict):
            return None, quota
        base = _snapshot_from_rest(payload, str(payload.get("full_name") or ""), fetched_at, None)
        if base is None:
            return None, quota

        enriched, enrichment_quota, _ = await self.fetch_repositories([base.full_name])
        quota = enrichment_quota
        canonical = enriched.get(base.full_name)
        if canonical is None:
            return base, quota
        canonical.previous_names = _merged_previous_names(
            base,
            requested_slug=base.full_name,
            canonical_full_name=canonical.full_name,
        )
        return canonical, quota

    async def _fetch_chunk(
        self,
        chunk: list[str],
        existing: dict[str, RepoSnapshot],
        fetched_at: datetime,
    ) -> tuple[dict[str, RepoSnapshot], dict[str, str], QuotaStatus]:
        response = await self._request(
            "POST",
            GITHUB_GRAPHQL_URL,
            json_body={
                "query": _render_query(chunk),
                "variables": {"since4w": _since4w(fetched_at)},
            },
        )
        if response is None:
            return {}, {}, QuotaStatus(
                token_configured=True,
                mode="degraded",
                degraded=True,
                degraded_reason="GitHub GraphQL 请求失败",
            )

        quota = _quota_from_response(response)
        if response.status_code == 401:
            quota = quota.model_copy(
                update={
                    "mode": "degraded",
                    "degraded": True,
                    "degraded_reason": INVALID_TOKEN_REASON,
                }
            )
            return {}, {}, quota
        if response.status_code in {403, 429}:
            quota = quota.model_copy(
                update={
                    "mode": "rate_limited",
                    "degraded": True,
                    "rate_limited": True,
                    "degraded_reason": RATE_LIMITED_REASON,
                    "reset_at": quota.reset_at or _reset_at_from_payload(self._json(response)),
                }
            )
            return {}, {}, quota

        payload = self._json(response)
        if not isinstance(payload, dict):
            return {}, {}, quota.model_copy(
                update={
                    "mode": "degraded",
                    "degraded": True,
                    "degraded_reason": "GitHub GraphQL 返回无法解析的响应",
                }
            )

        if _is_rate_limit_error(payload.get("errors")):
            reset_at = quota.reset_at or _reset_at_from_payload(payload)
            quota = quota.model_copy(
                update={
                    "mode": "rate_limited",
                    "degraded": True,
                    "rate_limited": True,
                    "degraded_reason": RATE_LIMITED_REASON,
                    "reset_at": reset_at,
                }
            )
            return {}, {}, quota

        data = payload.get("data")
        if not isinstance(data, dict):
            data = {}

        prior_by_id = {snap.database_id: snap for snap in existing.values()}
        snapshots: dict[str, RepoSnapshot] = {}
        redirects: dict[str, str] = {}
        for index, slug in enumerate(chunk):
            node = data.get("r" + str(index))
            prior = existing.get(slug.lower())
            canonical = str(node.get("nameWithOwner") or "") if isinstance(node, dict) else ""
            if isinstance(node, dict) and canonical.lower() == slug.lower():
                snapshot = _snapshot_from_graphql(node, slug, fetched_at, prior)
                if snapshot is not None:
                    snapshots[slug] = snapshot
                    continue
            recovered, redirect_target = await self._recover_via_rest(
                slug, prior, prior_by_id, fetched_at
            )
            if recovered is not None:
                snapshots[slug] = recovered
            if redirect_target is not None:
                redirects[slug] = redirect_target

        quota.buckets = {
            "graphql": RateLimitBucket(
                limit=quota.limit,
                remaining=quota.remaining,
                reset_at=quota.reset_at,
            )
        }
        return snapshots, redirects, quota

    async def _fetch_single_graphql(
        self,
        canonical_slug: str,
        fetched_at: datetime,
        prior: RepoSnapshot | None,
    ) -> RepoSnapshot | None:
        """Fetch one canonical slug via GraphQL; never recurses into REST recovery."""
        response = await self._request(
            "POST",
            GITHUB_GRAPHQL_URL,
            json_body={
                "query": _render_query([canonical_slug]),
                "variables": {"since4w": _since4w(fetched_at)},
            },
        )
        if response is None or response.status_code != 200:
            return None
        payload = self._json(response)
        if not isinstance(payload, dict):
            return None
        if _is_rate_limit_error(payload.get("errors")):
            return None
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        node = data.get("r0")
        if not isinstance(node, dict):
            return None
        canonical = str(node.get("nameWithOwner") or "")
        if canonical.lower() != canonical_slug.lower():
            return None
        return _snapshot_from_graphql(node, canonical_slug, fetched_at, prior)

    async def _recover_via_rest(
        self,
        slug: str,
        prior: RepoSnapshot | None,
        prior_by_id: dict[int, RepoSnapshot],
        fetched_at: datetime,
    ) -> tuple[RepoSnapshot | None, str | None]:
        parts = _split_slug(slug)
        if parts is None:
            return None, None
        owner, repo = parts
        response = await self._request(
            "GET",
            GITHUB_REST_BASE + "/repos/" + owner + "/" + repo,
            follow_redirects=False,
        )
        if response is None:
            return None, None

        if response.status_code in REDIRECT_STATUSES:
            target_id = _database_id_from_location(response.headers.get("location", ""))
            if target_id is None:
                return None, None
            follow = await self._request(
                "GET", GITHUB_REST_BASE + "/repositories/" + str(target_id)
            )
            if follow is None or follow.status_code != 200:
                return None, None
            payload = self._json(follow)
            if not isinstance(payload, dict):
                return None, None
            snapshot = _snapshot_from_rest(
                payload, slug, fetched_at, prior_by_id.get(target_id, prior)
            )
            if snapshot is None:
                return None, None
            if snapshot.full_name.lower() != slug.lower():
                enriched = await self._fetch_single_graphql(
                    snapshot.full_name, fetched_at, snapshot
                )
                if enriched is not None:
                    enriched.previous_names = _merged_previous_names(
                        snapshot,
                        requested_slug=snapshot.full_name,
                        canonical_full_name=enriched.full_name,
                    )
                    return enriched, enriched.full_name
            return snapshot, snapshot.full_name

        if response.status_code != 200:
            return None, None
        payload = self._json(response)
        if not isinstance(payload, dict):
            return None, None
        snapshot = _snapshot_from_rest(payload, slug, fetched_at, prior)
        return snapshot, None

    async def _request(
        self,
        method: str,
        url: str,
        *,
        json_body: dict[str, Any] | None = None,
        follow_redirects: bool | None = None,
    ) -> httpx.Response | None:
        headers = {
            "Authorization": "Bearer " + str(self._token),
            "Accept": "application/vnd.github+json",
        }
        kwargs: dict[str, Any] = {"headers": headers}
        if json_body is not None:
            kwargs["json"] = json_body
        if follow_redirects is not None:
            kwargs["follow_redirects"] = follow_redirects
        try:
            return await self._client.request(method, url, **kwargs)
        except httpx.HTTPError:
            return None

    def _json(self, response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError:
            return None

    def _dedupe_slugs(self, slugs: list[str]) -> list[str]:
        unique: list[str] = []
        seen: set[str] = set()
        for slug in slugs:
            key = slug.strip().strip("/")
            if not key or _split_slug(key) is None:
                continue
            lowered = key.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            unique.append(key)
        return unique

    def _normalized_existing(
        self, existing_by_slug: dict[str, RepoSnapshot] | None
    ) -> dict[str, RepoSnapshot]:
        if not existing_by_slug:
            return {}
        return {key.lower(): value for key, value in existing_by_slug.items()}
