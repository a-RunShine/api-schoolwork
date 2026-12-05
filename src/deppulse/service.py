"""DepPulse orchestration service: manifest scans, comparisons, repo detail, exports."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from deppulse.alternatives import suggest_alternatives
from deppulse.assessment import (
    REPO_NOT_FOUND_MESSAGE,
    assess_package,
    assess_repository,
)
from deppulse.clients.github import GitHubEnrichmentClient
from deppulse.clients.mapping import PackageMapperClient, deduplicate_repo_slugs
from deppulse.manifests import parse_manifest_result
from deppulse.models import (
    Degradation,
    Ecosystem,
    ManifestItemResult,
    ManifestScanResult,
    PackageCompareResponse,
    PackageMapping,
    PackageRef,
    QuotaStatus,
    RepoDetailResponse,
    RepoSnapshot,
)
from deppulse.quota import authenticated as authenticated_quota
from deppulse.quota import unauthenticated as unauthenticated_quota
from deppulse.storage import DepPulseStore
from deppulse.utils import default_now, ensure_utc

BUS_FACTOR_UNSAMPLED = "未采样"
MISSING_TOKEN_REASON = "GITHUB_TOKEN 未配置，无法执行 GraphQL 批量取数"

MAX_COMPARE_PACKAGES = 4
MIN_COMPARE_PACKAGES = 2
INLINE_CODE_MARKER = "`"


def _code(value: Any) -> str:
    """Render a value as an inline Markdown code span."""
    text = "-" if value is None or str(value).strip() == "" else str(value).strip()
    return INLINE_CODE_MARKER + text + INLINE_CODE_MARKER


def _cell(value: Any) -> str:
    """Escape a value for safe inclusion inside a Markdown table cell."""
    if value is None:
        return "-"
    text = str(value).strip()
    if not text:
        return "-"
    return text.replace("|", "\\|").replace("\n", " ")


def _iso(value: datetime | None) -> str | None:
    return ensure_utc(value).isoformat() if value is not None else None


class DepPulseService:
    """Orchestrate mapping, batched enrichment, scoring, caching, and export."""

    def __init__(
        self,
        store: DepPulseStore,
        mapper: PackageMapperClient,
        github: GitHubEnrichmentClient,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._mapper = mapper
        self._github = github
        self._now_fn = now_fn or default_now

    # -- public API -------------------------------------------------------

    async def analyze_manifest(
        self,
        content: str,
        *,
        manifest_type: str | None = None,
        filename: str | None = None,
        use_cache: bool = True,
    ) -> ManifestScanResult:
        """Parse, map, enrich, score, persist, and return a full manifest scan."""
        parsed = parse_manifest_result(content, manifest_type=manifest_type, filename=filename)
        assessed_at = self._now_fn()

        items, quota, unique_repos_count = await self._assess_packages(
            parsed.packages, use_cache=use_cache, assessed_at=assessed_at
        )

        counts = _count_statuses(items)
        result = ManifestScanResult(
            scan_id=uuid.uuid4().hex,
            manifest_type=parsed.manifest_type,
            filename=filename,
            ecosystem=parsed.ecosystem,
            total_packages=len(items),
            assessed_count=counts["assessed"],
            not_assessable_count=counts["not_assessable"],
            unmapped_count=counts["unmapped"],
            flagged_count=sum(1 for item in items if item.outcome.risk_flags),
            unique_repos_count=unique_repos_count,
            degraded=bool(_scan_degraded(items) or quota.degraded),
            created_at=assessed_at,
            assessed_at=assessed_at,
            items=items,
            quota=quota,
        )
        self._store.save_scan(result)
        return result

    async def compare_packages(
        self,
        ecosystem: Ecosystem,
        names: list[str],
        *,
        use_cache: bool = True,
    ) -> PackageCompareResponse:
        """Assess 2-4 deduplicated package names in one ecosystem side by side."""
        cleaned = _normalize_compare_names(names)
        assessed_at = self._now_fn()
        packages = [PackageRef(ecosystem=ecosystem, name=name) for name in cleaned]

        items, quota, _unique_repos_count = await self._assess_packages(
            packages, use_cache=use_cache, assessed_at=assessed_at
        )

        return PackageCompareResponse(
            ecosystem=ecosystem,
            assessed_at=assessed_at,
            items=items,
            quota=quota,
        )

    async def inspect_repo(
        self, database_id: int, *, refresh: bool = False
    ) -> RepoDetailResponse | None:
        """Serve repository detail from cache, or refresh it via upstream fetch."""
        assessed_at = self._now_fn()
        cached = self._store.get_repository(database_id)
        snapshot = None if refresh else cached

        if snapshot is not None:
            quota = self._base_quota()
        elif not self._github_token_configured():
            if cached is None:
                return None
            snapshot = cached
            quota = self._base_quota()
        else:
            fetched, quota = await self._github.fetch_repository_by_id(database_id)
            if fetched is None:
                if cached is None:
                    return None
                # Keep the quota the fetch actually reported (rejected credential,
                # rate limit, upstream failure) instead of claiming a clean state.
                snapshot = cached
            else:
                snapshot = self._store.upsert_repository(fetched)

        return RepoDetailResponse(
            repository=snapshot,
            outcome=assess_repository(snapshot, assessed_at),
            cache_stale=not self._store.repository_is_fresh(snapshot, now=assessed_at),
            quota=quota,
        )

    def render_scan_markdown(self, scan: ManifestScanResult) -> str:
        """Render an auditable Markdown report from a completed manifest scan."""
        lines: list[str] = [
            "# DepPulse 依赖清单审计报告",
            "",
            "## 扫描摘要",
            "",
            "- 扫描 ID: " + _code(scan.scan_id),
            "- 清单类型: " + _code(scan.manifest_type),
            "- 文件名: " + _cell(scan.filename),
            "- 评估时间: " + _cell(_iso(scan.assessed_at)),
            "- 包总数: " + str(scan.total_packages),
            "- 已评估: " + str(scan.assessed_count),
            "- 不可评估: " + str(scan.not_assessable_count),
            "- 未映射: " + str(scan.unmapped_count),
            "- 存在风险标签: " + str(scan.flagged_count),
            "- 唯一仓库数: " + str(scan.unique_repos_count),
            "- 降级状态: " + ("是" if scan.degraded else "否"),
            "",
            "## 逐包评估",
            "",
            "| 包 | 状态 | 健康分 | 等级 | database_id | Bus Factor | 风险标签 | 替代方案 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]

        for item in scan.items:
            outcome = item.outcome
            verdict = outcome.verdict
            snapshot = item.repository
            lines.append(
                "| "
                + " | ".join(
                    [
                        _cell(f"{item.package.name}@{item.package.version or 'latest'}"),
                        _cell(outcome.status),
                        _cell(verdict.score if verdict is not None else None),
                        _cell(verdict.grade if verdict is not None else None),
                        _cell(snapshot.database_id if snapshot is not None else None),
                        _cell(_bus_factor_cell(snapshot)),
                        _cell(", ".join(flag.label for flag in outcome.risk_flags)),
                        _cell(", ".join(alt.name for alt in item.alternatives)),
                    ]
                )
                + " |"
            )

        quota = scan.quota
        lines.extend(["", "## 配额与降级", ""])
        if quota is None:
            lines.append("- 未记录上游配额信息。")
        else:
            lines.extend(
                [
                    "- 凭证状态: " + ("已配置" if quota.token_configured else "未配置"),
                    "- 模式: " + _code(quota.mode),
                    "- 是否降级: " + ("是" if quota.degraded else "否"),
                    "- 是否触发配额耗尽: " + ("是" if quota.rate_limited else "否"),
                    "- GraphQL 配额: " + _cell(quota.remaining) + " / " + _cell(quota.limit),
                    "- 配额重置时间: " + _cell(_iso(quota.reset_at)),
                    "- 降级原因: " + _cell(quota.degraded_reason),
                ]
            )

        notes: list[str] = []
        for item in scan.items:
            if item.monorepo_shared_with:
                notes.append(
                    "- "
                    + _code(item.package.name)
                    + " 与其他包共享仓库: "
                    + ", ".join(item.monorepo_shared_with)
                )
            if item.outcome.status == "degraded" and item.outcome.degradation is not None:
                notes.append(
                    "- "
                    + _code(item.package.name)
                    + " 降级原因: "
                    + item.outcome.degradation.message
                )
            elif item.outcome.degradation is not None:
                notes.append(
                    "- "
                    + _code(item.package.name)
                    + " 数据降级: "
                    + item.outcome.degradation.message
                )
            elif item.outcome.message and item.outcome.status != "assessed":
                notes.append(
                    "- " + _code(item.package.name) + " 状态说明: " + item.outcome.message
                )
        if notes:
            lines.extend(["", "## 备注", "", *notes])

        return "\n".join(lines).rstrip() + "\n"

    # -- assessment pipeline ---------------------------------------------

    async def _assess_packages(
        self,
        packages: list[PackageRef],
        *,
        use_cache: bool,
        assessed_at: datetime,
    ) -> tuple[list[ManifestItemResult], QuotaStatus, int]:
        mappings, prior_ids_by_slug = await self._resolve_mappings(
            packages, use_cache=use_cache, assessed_at=assessed_at
        )
        groups = deduplicate_repo_slugs(mappings)
        snapshots_by_slug, degradations_by_slug, quota = await self._resolve_repositories(
            groups,
            prior_ids_by_slug=prior_ids_by_slug,
            use_cache=use_cache,
            assessed_at=assessed_at,
        )

        items = [
            self._build_item(
                package,
                mapping,
                groups=groups,
                snapshots_by_slug=snapshots_by_slug,
                degradations_by_slug=degradations_by_slug,
                assessed_at=assessed_at,
            )
            for package, mapping in zip(packages, mappings, strict=True)
        ]
        return items, quota, len(groups)

    async def _resolve_mappings(
        self,
        packages: list[PackageRef],
        *,
        use_cache: bool,
        assessed_at: datetime,
    ) -> tuple[list[PackageMapping], dict[str, int]]:
        resolved: dict[int, PackageMapping] = {}
        cached_by_index: dict[int, PackageMapping] = {}
        pending: list[int] = []

        for index, package in enumerate(packages):
            cached = self._store.get_mapping(
                package.ecosystem, package.name, package.version_key
            )
            if cached is not None:
                cached_by_index[index] = cached
            if (
                use_cache
                and cached is not None
                and self._store.mapping_is_fresh(cached, now=assessed_at)
            ):
                resolved[index] = cached
            else:
                pending.append(index)

        # When a refreshed mapping points at a renamed repository, its numeric id is
        # lost (the upstream resolver never supplies one). Keep the prior id as a
        # repository-layer fallback hint so a failed refresh can still serve the
        # cached snapshot instead of degrading.
        prior_ids_by_slug: dict[str, int] = {}
        if pending:
            fetched = await asyncio.gather(
                *(self._mapper.resolve(packages[index]) for index in pending)
            )
            for index, mapping in zip(pending, fetched, strict=True):
                resolved[index] = self._store.upsert_mapping(mapping)
                prior = cached_by_index.get(index)
                if (
                    prior is not None
                    and prior.database_id is not None
                    and mapping.database_id is None
                ):
                    slug = (mapping.repo_full_name or "").strip().strip("/").lower()
                    if slug:
                        prior_ids_by_slug.setdefault(slug, prior.database_id)

        return [resolved[index] for index in range(len(packages))], prior_ids_by_slug

    async def _resolve_repositories(
        self,
        groups: dict[str, list[PackageMapping]],
        *,
        prior_ids_by_slug: dict[str, int],
        use_cache: bool,
        assessed_at: datetime,
    ) -> tuple[dict[str, RepoSnapshot], dict[str, Degradation], QuotaStatus]:
        quota = self._base_quota()
        if not groups:
            return {}, {}, quota

        fresh: dict[str, RepoSnapshot] = {}
        cached_fallback: dict[str, RepoSnapshot] = {}
        to_fetch: list[str] = []

        for slug, mappings in groups.items():
            cached = self._store.get_repository_by_slug(slug)
            if cached is None:
                cached = self._repository_from_mapping_ids(mappings)
            identity_fallback = False
            if cached is None:
                prior_id = prior_ids_by_slug.get(slug)
                if prior_id is not None:
                    cached = self._store.get_repository(prior_id)
                    identity_fallback = cached is not None
            if cached is None:
                to_fetch.append(_preferred_slug(mappings, fallback=slug))
            elif (
                use_cache
                and not identity_fallback
                and self._store.repository_is_fresh(cached, now=assessed_at)
            ):
                fresh[slug] = cached
            else:
                # ``use_cache=False`` still keeps the cached snapshot as a fallback
                # when the refresh fails; it just cannot satisfy the request directly.
                # A snapshot found only through the prior mapping's id belongs to an
                # older name, so it is likewise fallback-only.
                cached_fallback[slug] = cached
                to_fetch.append(_preferred_slug(mappings, fallback=slug))

        fetched: dict[str, RepoSnapshot] = {}
        if to_fetch:
            fetched_by_slug, quota, _redirects = await self._github.fetch_repositories(
                to_fetch, existing_by_slug=cached_fallback or None
            )
            for slug, snapshot in fetched_by_slug.items():
                stored = self._store.upsert_repository(snapshot)
                fetched[slug.strip().strip("/").lower()] = stored

        snapshots: dict[str, RepoSnapshot] = {}
        degradations: dict[str, Degradation] = {}
        for slug in groups:
            snapshot = (
                fresh.get(slug) or fetched.get(slug) or cached_fallback.get(slug)
            )
            if snapshot is None:
                degradations[slug] = _missing_snapshot_degradation(quota)
                continue
            snapshots[slug] = snapshot
            if slug not in fresh and slug not in fetched:
                degradations[slug] = _stale_snapshot_degradation(quota)

        if not to_fetch:
            quota = self._base_quota()
        return snapshots, degradations, quota

    def _repository_from_mapping_ids(
        self, mappings: list[PackageMapping]
    ) -> RepoSnapshot | None:
        for mapping in mappings:
            if mapping.database_id is None:
                continue
            cached = self._store.get_repository(mapping.database_id)
            if cached is not None:
                return cached
        return None

    def _build_item(
        self,
        package: PackageRef,
        mapping: PackageMapping,
        *,
        groups: dict[str, list[PackageMapping]],
        snapshots_by_slug: dict[str, RepoSnapshot],
        degradations_by_slug: dict[str, Degradation],
        assessed_at: datetime,
    ) -> ManifestItemResult:
        alternatives, alternatives_note = suggest_alternatives(package.ecosystem, package.name)
        slug = (mapping.repo_full_name or "").strip().strip("/").lower()
        shared_with: list[str] = []
        if slug:
            group = groups.get(slug, [])
            names = {sibling.name for sibling in group}
            if len(group) > 1 and len(names) > 1:
                shared_with = sorted(name for name in names if name != package.name)

        snapshot = snapshots_by_slug.get(slug)
        if snapshot is not None:
            mapping = self._sync_mapping_database_id(mapping, snapshot)

        outcome = assess_package(
            package,
            mapping,
            snapshot,
            sibling_names=shared_with,
            degradation=degradations_by_slug.get(slug),
            assessed_at=assessed_at,
        )
        return ManifestItemResult(
            package=package,
            mapping=mapping,
            repository=snapshot,
            outcome=outcome,
            alternatives=alternatives,
            alternatives_note=alternatives_note,
            monorepo_shared_with=shared_with,
        )

    def _sync_mapping_database_id(
        self, mapping: PackageMapping, snapshot: RepoSnapshot
    ) -> PackageMapping:
        if mapping.database_id == snapshot.database_id:
            return mapping
        updated = mapping.model_copy(update={"database_id": snapshot.database_id})
        self._store.upsert_mapping(updated)
        return updated

    # -- helpers ----------------------------------------------------------

    def _github_token_configured(self) -> bool:
        return self._github.token_configured

    def _base_quota(self, *, authenticated: bool | None = None) -> QuotaStatus:
        configured = (
            self._github_token_configured() if authenticated is None else authenticated
        )
        return authenticated_quota() if configured else unauthenticated_quota()


def _preferred_slug(mappings: list[PackageMapping], *, fallback: str) -> str:
    for mapping in mappings:
        if mapping.repo_full_name:
            return mapping.repo_full_name.strip().strip("/")
    return fallback


def _normalize_compare_names(names: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in names:
        if not isinstance(raw, str):
            raise ValueError("Package names must be strings.")
        name = raw.strip()
        if not name:
            raise ValueError("Package names must not be empty.")
        if "," in name:
            raise ValueError("Pass one package name per value; do not embed commas.")
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(name)
    if len(cleaned) < MIN_COMPARE_PACKAGES:
        raise ValueError("At least 2 distinct package names are required for comparison.")
    if len(cleaned) > MAX_COMPARE_PACKAGES:
        raise ValueError("At most 4 distinct package names may be compared at once.")
    return cleaned


def _stale_snapshot_degradation(quota: QuotaStatus) -> Degradation:
    if quota.mode == "unauthenticated":
        message = "上游取数失败，使用缓存快照：" + MISSING_TOKEN_REASON
    elif quota.degraded_reason:
        message = "上游取数失败，使用缓存快照：" + quota.degraded_reason
    else:
        message = "上游取数失败，使用缓存快照。"
    return Degradation(code="stale_cache", message=message)


def _missing_snapshot_degradation(quota: QuotaStatus) -> Degradation:
    # An unauthenticated quota carries no degraded_reason by design; the missing
    # data is explained on the item, where the reason actually belongs.
    if quota.mode == "unauthenticated":
        return Degradation(code="upstream_unavailable", message=MISSING_TOKEN_REASON)
    if quota.degraded_reason:
        return Degradation(code="upstream_unavailable", message=quota.degraded_reason)
    return Degradation(code="repo_not_found", message=REPO_NOT_FOUND_MESSAGE)


def _scan_degraded(items: list[ManifestItemResult]) -> bool:
    return any(
        item.outcome.status == "degraded" or item.outcome.degradation is not None
        for item in items
    )


def _count_statuses(items: list[ManifestItemResult]) -> dict[str, int]:
    counts = {"assessed": 0, "not_assessable": 0, "unmapped": 0, "degraded": 0}
    for item in items:
        counts[item.outcome.status] = counts.get(item.outcome.status, 0) + 1
    return counts


def _bus_factor_cell(snapshot: RepoSnapshot | None) -> str | None:
    if snapshot is None:
        return None
    if snapshot.recent_human_commits is None:
        return BUS_FACTOR_UNSAMPLED
    if snapshot.unique_human_authors is None:
        return None
    share = snapshot.top_author_share
    if share is None:
        return f"{snapshot.unique_human_authors} 位 / -"
    return f"{snapshot.unique_human_authors} 位 / 首位 {round(share * 100, 1)}%"
