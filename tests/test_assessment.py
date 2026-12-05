"""Behavior tests for the pure AssessmentOutcome seam."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from deppulse.assessment import (
    ARCHIVED_MESSAGE,
    NO_DATA_MESSAGE,
    UNMAPPED_MESSAGE,
    UNSUPPORTED_HOST_MESSAGE,
    assess_package,
    assess_repository,
    evaluate_risk_flags,
)
from deppulse.models import (
    AssessmentOutcome,
    Degradation,
    HealthVerdict,
    PackageMapping,
    PackageRef,
    RepoSnapshot,
)

ASSESSED_AT = datetime(2026, 11, 2, 6, 36, 39, tzinfo=UTC)


def _snapshot(**overrides: object) -> RepoSnapshot:
    defaults: dict[str, object] = {
        "database_id": 1,
        "node_id": "R_kgDOExample",
        "full_name": "org/repo",
        "previous_names": [],
        "is_archived": False,
        "pushed_at": ASSESSED_AT - timedelta(days=5),
        "stars": 1000,
        "forks": 200,
        "has_issues_enabled": True,
        "open_issues": 10,
        "closed_issues": 90,
        "commits_4w": 50,
        "recent_human_commits": 20,
        "top_author_share": 0.4,
        "unique_human_authors": 5,
        "fetched_at": ASSESSED_AT,
    }
    defaults.update(overrides)
    return RepoSnapshot(**defaults)


def _mapping(**overrides: object) -> PackageMapping:
    defaults: dict[str, object] = {
        "ecosystem": "npm",
        "name": "request",
        "version": "2.88.2",
        "repo_host": "github.com",
        "repo_full_name": "org/repo",
        "fetched_at": ASSESSED_AT,
    }
    defaults.update(overrides)
    return PackageMapping(**defaults)


def _package(name: str = "request") -> PackageRef:
    return PackageRef(ecosystem="npm", name=name, version="2.88.2")


def _codes(outcome: AssessmentOutcome) -> set[str]:
    return {flag.code for flag in outcome.risk_flags}


def test_assessed_outcome_carries_verdict_and_no_duplicate_flag_source() -> None:
    outcome = assess_package(_package(), _mapping(), _snapshot(), assessed_at=ASSESSED_AT)

    assert outcome.status == "assessed"
    assert outcome.reason is None
    assert outcome.verdict is not None
    assert outcome.verdict.score is not None
    assert outcome.risk_flags == []
    assert outcome.degradation is None
    assert outcome.message is None
    assert "risk_flags" not in type(outcome.verdict).model_fields


def test_assessed_outcome_with_stale_cache_degradation_keeps_verdict() -> None:
    degradation = Degradation(code="stale_cache", message="上游取数失败，使用缓存快照。")

    outcome = assess_package(
        _package(),
        _mapping(),
        _snapshot(),
        degradation=degradation,
        assessed_at=ASSESSED_AT,
    )

    assert outcome.status == "assessed"
    assert outcome.verdict is not None
    assert outcome.degradation == degradation


def test_monorepo_siblings_become_a_human_readable_note() -> None:
    outcome = assess_package(
        _package("@babel/core"),
        _mapping(name="@babel/core"),
        _snapshot(full_name="babel/babel"),
        sibling_names=["@babel/parser", "@babel/core"],
        assessed_at=ASSESSED_AT,
    )

    assert outcome.status == "assessed"
    assert outcome.message == "与其他包共用仓库：@babel/parser"


def test_archived_snapshot_is_not_assessable_with_reason_and_flags() -> None:
    outcome = assess_package(
        _package("atom"),
        _mapping(name="atom", repo_full_name="atom/atom"),
        _snapshot(
            full_name="atom/atom",
            is_archived=True,
            pushed_at=ASSESSED_AT - timedelta(days=400),
        ),
        assessed_at=ASSESSED_AT,
    )

    assert outcome.status == "not_assessable"
    assert outcome.reason == "archived"
    assert outcome.verdict is None
    assert outcome.message == ARCHIVED_MESSAGE
    assert {"archived", "stale_180d"} <= _codes(outcome)


def test_snapshot_without_usable_metrics_is_not_assessable_no_data() -> None:
    outcome = assess_package(
        _package(),
        _mapping(),
        _snapshot(
            pushed_at=None,
            stars=None,
            forks=None,
            open_issues=None,
            closed_issues=None,
            commits_4w=None,
        ),
        assessed_at=ASSESSED_AT,
    )

    assert outcome.status == "not_assessable"
    assert outcome.reason == "no_data"
    assert outcome.verdict is None
    assert outcome.message == NO_DATA_MESSAGE


def test_non_github_host_is_not_assessable_unsupported_host() -> None:
    mapping = _mapping(
        name="gitlab-lib",
        repo_host="gitlab.com",
        repo_full_name="group/project",
        is_deprecated=True,
        deprecated_reason="no longer maintained",
    )

    outcome = assess_package(_package("gitlab-lib"), mapping, None, assessed_at=ASSESSED_AT)

    assert outcome.status == "not_assessable"
    assert outcome.reason == "unsupported_host"
    assert outcome.verdict is None
    assert outcome.message == UNSUPPORTED_HOST_MESSAGE.format(host="gitlab.com")
    assert _codes(outcome) == {"deprecated"}


def test_package_without_repository_is_unmapped_and_keeps_package_flags() -> None:
    mapping = _mapping(
        name="legacy-lib",
        repo_host=None,
        repo_full_name=None,
        is_deprecated=True,
        is_yanked=True,
    )

    outcome = assess_package(_package("legacy-lib"), mapping, None, assessed_at=ASSESSED_AT)

    assert outcome.status == "unmapped"
    assert outcome.reason is None
    assert outcome.verdict is None
    assert outcome.message == UNMAPPED_MESSAGE
    assert _codes(outcome) == {"deprecated", "yanked"}


def test_missing_snapshot_is_degraded_with_upstream_unavailable_code() -> None:
    degradation = Degradation(code="upstream_unavailable", message="GITHUB_TOKEN 未配置")

    outcome = assess_package(
        _package(),
        _mapping(),
        None,
        degradation=degradation,
        assessed_at=ASSESSED_AT,
    )

    assert outcome.status == "degraded"
    assert outcome.verdict is None
    assert outcome.reason is None
    assert outcome.degradation == degradation
    assert outcome.message is None


def test_missing_snapshot_can_carry_repo_not_found_code() -> None:
    degradation = Degradation(code="repo_not_found", message="仓库未能从上游解析")

    outcome = assess_package(
        _package(), _mapping(), None, degradation=degradation, assessed_at=ASSESSED_AT
    )

    assert outcome.status == "degraded"
    assert outcome.degradation is not None
    assert outcome.degradation.code == "repo_not_found"


def test_every_risk_flag_is_evaluated_from_snapshot_and_mapping() -> None:
    snapshot = _snapshot(
        full_name="new-owner/lib",
        previous_names=["old-owner/lib"],
        pushed_at=ASSESSED_AT - timedelta(days=180, seconds=1),
        recent_human_commits=10,
        top_author_share=0.80,
    )
    mapping = _mapping(
        name="legacy-lib",
        repo_full_name="new-owner/lib",
        is_deprecated=True,
        is_yanked=True,
    )

    codes = {flag.code for flag in evaluate_risk_flags(snapshot, ASSESSED_AT, mapping=mapping)}

    assert codes == {
        "deprecated",
        "yanked",
        "bus_factor_1",
        "ownership_transfer",
        "stale_180d",
    }


def test_bus_factor_flag_requires_a_measured_human_commit_sample() -> None:
    measured = _snapshot(recent_human_commits=10, top_author_share=1.0)
    unsampled = _snapshot(recent_human_commits=None, top_author_share=1.0)

    measured_codes = {flag.code for flag in evaluate_risk_flags(measured, ASSESSED_AT)}
    unsampled_codes = {flag.code for flag in evaluate_risk_flags(unsampled, ASSESSED_AT)}

    assert "bus_factor_1" in measured_codes
    assert "bus_factor_1" not in unsampled_codes


def test_repository_assessment_uses_the_same_outcome_contract() -> None:
    assessed = assess_repository(_snapshot(), ASSESSED_AT)
    archived = assess_repository(_snapshot(is_archived=True), ASSESSED_AT)
    degraded = assess_repository(
        None,
        ASSESSED_AT,
        degradation=Degradation(code="upstream_unavailable", message="上游取数失败"),
    )

    assert assessed.status == "assessed"
    assert assessed.verdict is not None
    assert archived.status == "not_assessable"
    assert archived.reason == "archived"
    assert archived.verdict is None
    assert degraded.status == "degraded"
    assert degraded.degradation is not None


def test_assessed_verdict_requires_a_score() -> None:
    with pytest.raises(ValueError):
        HealthVerdict()
    with pytest.raises(ValueError):
        HealthVerdict(score=None)


def test_outcome_rejects_mismatched_status_shapes() -> None:
    verdict = assess_repository(_snapshot(), ASSESSED_AT).verdict
    assert verdict is not None

    with pytest.raises(ValueError):
        AssessmentOutcome(status="assessed", verdict=None)
    with pytest.raises(ValueError):
        AssessmentOutcome(status="not_assessable", verdict=verdict, message="x")
    with pytest.raises(ValueError):
        AssessmentOutcome(status="not_assessable", reason="archived", verdict=verdict, message="x")
    with pytest.raises(ValueError):
        AssessmentOutcome(status="unmapped")
    with pytest.raises(ValueError):
        AssessmentOutcome(status="degraded", message="x")
    with pytest.raises(ValueError):
        AssessmentOutcome(
            status="assessed",
            verdict=verdict,
            degradation=Degradation(code="repo_not_found", message="x"),
        )
