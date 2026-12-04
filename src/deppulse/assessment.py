"""Pure assessment classification: one AssessmentOutcome per package or repository.

The module owns the status precedence, risk-flag evaluation, and the human-readable
messages consumed by the API, CLI, Markdown export, and Web console. It performs no
I/O and never touches the store.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from deppulse.models import (
    AssessmentOutcome,
    Degradation,
    PackageMapping,
    PackageRef,
    RepoSnapshot,
    RiskFlag,
    ScoringResult,
)
from deppulse.scoring import evaluate_repo_health
from deppulse.utils import ensure_utc

GITHUB_HOST = "github.com"

UNSUPPORTED_HOST_MESSAGE = "仓库托管于 {host}，当前仅支持 GitHub 仓库健康度取数"
UNMAPPED_MESSAGE = "未解析到公开代码托管仓库，无法评估健康分。"
ARCHIVED_MESSAGE = "仓库已归档，所有者已停止在代码托管层面维护。"
NO_DATA_MESSAGE = "仓库快照缺少可用指标，无法给出健康分。"
UPSTREAM_UNAVAILABLE_MESSAGE = "上游取数失败，无法生成评估结果。"
REPO_NOT_FOUND_MESSAGE = "仓库未能从上游解析，无法生成评估结果。"
MONOREPO_MESSAGE = "与其他包共用仓库：{names}"

_STALE_DAYS_THRESHOLD = 180.0
_BUS_FACTOR_MIN_COMMITS = 10
_BUS_FACTOR_SHARE_THRESHOLD = 0.80


def evaluate_risk_flags(
    snapshot: RepoSnapshot | None,
    assessed_at: datetime,
    *,
    mapping: PackageMapping | None = None,
    is_deprecated: bool = False,
    is_yanked: bool = False,
    deprecated_reason: str | None = None,
    yanked_reason: str | None = None,
) -> list[RiskFlag]:
    """Evaluate discrete supply-chain Risk Flags without altering the 4-dim health score."""
    flags: list[RiskFlag] = []
    deprecated = is_deprecated or (mapping.is_deprecated if mapping is not None else False)
    yanked = is_yanked or (mapping.is_yanked if mapping is not None else False)
    dep_reason = deprecated_reason or (mapping.deprecated_reason if mapping is not None else None)
    yank_reason = yanked_reason or (mapping.yanked_reason if mapping is not None else None)

    if snapshot is not None and snapshot.is_archived:
        flags.append(
            RiskFlag(
                code="archived",
                severity="high",
                label="仓库已归档",
                message="所有者已在代码托管层面将仓库标记为归档，不再维护。",
                evidence={"database_id": snapshot.database_id, "full_name": snapshot.full_name},
            )
        )

    if deprecated:
        flags.append(
            RiskFlag(
                code="deprecated",
                severity="high",
                label="包已弃用",
                message=dep_reason or "包注册表层面已声明停止推荐使用该包或版本。",
                evidence={"reason": dep_reason} if dep_reason else {},
            )
        )

    if yanked:
        flags.append(
            RiskFlag(
                code="yanked",
                severity="high",
                label="版本已撤回",
                message=yank_reason or "当前指定版本已在包注册表被撤回（yanked）。",
                evidence={"reason": yank_reason} if yank_reason else {},
            )
        )

    if (
        snapshot is not None
        and snapshot.recent_human_commits is not None
        and snapshot.recent_human_commits >= _BUS_FACTOR_MIN_COMMITS
        and snapshot.top_author_share is not None
        and snapshot.top_author_share >= _BUS_FACTOR_SHARE_THRESHOLD
    ):
        pct = round(snapshot.top_author_share * 100, 1)
        flags.append(
            RiskFlag(
                code="bus_factor_1",
                severity="medium",
                label="单点维护风险",
                message=f"近 {snapshot.recent_human_commits} 次非机器人提交中单一作者占比 {pct}%。",
                evidence={
                    "recent_human_commits": snapshot.recent_human_commits,
                    "top_author_share": snapshot.top_author_share,
                    "unique_human_authors": snapshot.unique_human_authors,
                },
            )
        )

    if snapshot is not None and snapshot.previous_names:
        flags.append(
            RiskFlag(
                code="ownership_transfer",
                severity="medium",
                label="所有权转移 / 改名",
                message=f"仓库曾使用历史名称 {', '.join(snapshot.previous_names)}。",
                evidence={
                    "previous_names": list(snapshot.previous_names),
                    "current_name": snapshot.full_name,
                    "database_id": snapshot.database_id,
                },
            )
        )

    if snapshot is not None and snapshot.pushed_at is not None:
        pushed_delta = ensure_utc(assessed_at) - ensure_utc(snapshot.pushed_at)
        age_days = pushed_delta.total_seconds() / 86400.0
        if age_days > _STALE_DAYS_THRESHOLD:
            flags.append(
                RiskFlag(
                    code="stale_180d",
                    severity="medium",
                    label="长期未推送代码",
                    message=f"距离最近一次代码推送已超过 180 天（{int(age_days)} 天）。",
                    evidence={
                        "days_since_push": round(age_days, 1),
                        "pushed_at": ensure_utc(snapshot.pushed_at).isoformat(),
                    },
                )
            )

    return flags


def assess_package(
    package: PackageRef,
    mapping: PackageMapping,
    snapshot: RepoSnapshot | None,
    *,
    sibling_names: Sequence[str] = (),
    degradation: Degradation | None = None,
    assessed_at: datetime,
) -> AssessmentOutcome:
    """Classify one manifest package into the single AssessmentOutcome contract."""
    frozen_assessed_at = ensure_utc(assessed_at)
    risk_flags = evaluate_risk_flags(
        snapshot, frozen_assessed_at, mapping=mapping
    )

    if mapping.repo_full_name and mapping.repo_host and mapping.repo_host != GITHUB_HOST:
        return AssessmentOutcome(
            status="not_assessable",
            reason="unsupported_host",
            risk_flags=risk_flags,
            message=UNSUPPORTED_HOST_MESSAGE.format(host=mapping.repo_host),
        )

    if not mapping.repo_full_name:
        return AssessmentOutcome(
            status="unmapped",
            risk_flags=risk_flags,
            message=UNMAPPED_MESSAGE,
        )

    if snapshot is not None:
        scoring = evaluate_repo_health(snapshot, frozen_assessed_at)
        if scoring.verdict is not None:
            return AssessmentOutcome(
                status="assessed",
                verdict=scoring.verdict,
                risk_flags=risk_flags,
                degradation=degradation,
                message=_monorepo_note(package, sibling_names),
            )
        return AssessmentOutcome(
            status="not_assessable",
            reason=scoring.reason,
            risk_flags=risk_flags,
            message=_not_assessable_message(scoring),
        )

    return AssessmentOutcome(
        status="degraded",
        risk_flags=risk_flags,
        degradation=degradation
        or Degradation(code="upstream_unavailable", message=UPSTREAM_UNAVAILABLE_MESSAGE),
    )


def assess_repository(
    snapshot: RepoSnapshot | None,
    assessed_at: datetime,
    *,
    degradation: Degradation | None = None,
) -> AssessmentOutcome:
    """Classify a repository detail result with the same AssessmentOutcome contract."""
    if snapshot is None:
        return AssessmentOutcome(
            status="degraded",
            degradation=degradation
            or Degradation(code="upstream_unavailable", message=UPSTREAM_UNAVAILABLE_MESSAGE),
        )

    scoring = evaluate_repo_health(snapshot, ensure_utc(assessed_at))
    risk_flags = evaluate_risk_flags(snapshot, ensure_utc(assessed_at))
    if scoring.verdict is not None:
        return AssessmentOutcome(
            status="assessed",
            verdict=scoring.verdict,
            risk_flags=risk_flags,
            degradation=degradation,
        )
    return AssessmentOutcome(
        status="not_assessable",
        reason=scoring.reason,
        risk_flags=risk_flags,
        message=_not_assessable_message(scoring),
    )


def _not_assessable_message(scoring: ScoringResult) -> str:
    if scoring.reason == "archived":
        return ARCHIVED_MESSAGE
    return NO_DATA_MESSAGE


def _monorepo_note(package: PackageRef, sibling_names: Sequence[str]) -> str | None:
    siblings = sorted({name for name in sibling_names if name and name != package.name})
    if not siblings:
        return None
    return MONOREPO_MESSAGE.format(names=", ".join(siblings))


__all__ = [
    "ARCHIVED_MESSAGE",
    "NO_DATA_MESSAGE",
    "REPO_NOT_FOUND_MESSAGE",
    "UPSTREAM_UNAVAILABLE_MESSAGE",
    "UNMAPPED_MESSAGE",
    "UNSUPPORTED_HOST_MESSAGE",
    "assess_package",
    "assess_repository",
    "evaluate_risk_flags",
]
