"""Behavior tests for pure health scoring, bus factor, and risk flag evaluation."""

from datetime import UTC, datetime, timedelta

import pytest

from deppulse.models import PackageMapping, RepoSnapshot
from deppulse.scoring import (
    DEFAULT_WEIGHTS,
    compute_bus_factor,
    evaluate_repo_health,
    evaluate_risk_flags,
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


def test_default_weights_match_repopulse_spec() -> None:
    assert DEFAULT_WEIGHTS.activity == pytest.approx(0.35)
    assert DEFAULT_WEIGHTS.maintenance == pytest.approx(0.30)
    assert DEFAULT_WEIGHTS.community == pytest.approx(0.20)
    assert DEFAULT_WEIGHTS.freshness == pytest.approx(0.15)


def test_evaluate_public_apis_reproduces_repopulse_formula() -> None:
    snapshot = _snapshot(
        database_id=54346799,
        full_name="public-apis/public-apis",
        pushed_at=datetime(2026, 11, 1, 18, 22, 8, tzinfo=UTC),
        stars=494964,
        forks=55235,
        has_issues_enabled=True,
        open_issues=64,
        closed_issues=917,
        commits_4w=555,
    )

    verdict = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)

    assert verdict.assessable is True
    assert verdict.reason is None
    assert verdict.profile is not None
    assert verdict.profile.activity == 74
    assert verdict.profile.maintenance == 94
    assert verdict.profile.community == 100
    assert verdict.profile.freshness == 100
    assert verdict.score == 89
    assert verdict.grade == "良好"
    assert verdict.risk_flags == []


def test_evaluate_issue_disabled_repo_renormalizes_remaining_weights() -> None:
    snapshot = _snapshot(
        database_id=2325298,
        full_name="torvalds/linux",
        pushed_at=datetime(2026, 11, 1, 22, 34, 12, tzinfo=UTC),
        stars=254098,
        forks=66968,
        has_issues_enabled=False,
        open_issues=3,
        closed_issues=0,
        commits_4w=4941,
    )

    verdict = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)

    assert verdict.assessable is True
    assert verdict.profile is not None
    assert verdict.profile.activity == 100
    assert verdict.profile.maintenance is None
    assert verdict.profile.community == 97
    assert verdict.profile.freshness == 100
    assert verdict.score == 99
    assert verdict.grade == "良好"


def test_zero_metrics_yield_zero_score_distinct_from_null() -> None:
    snapshot = _snapshot(
        database_id=999,
        full_name="user/dormant-zero",
        pushed_at=ASSESSED_AT - timedelta(days=800),
        stars=0,
        forks=0,
        has_issues_enabled=True,
        open_issues=10,
        closed_issues=0,
        commits_4w=0,
        recent_human_commits=0,
        top_author_share=None,
        unique_human_authors=0,
    )

    verdict = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)

    assert verdict.assessable is True
    assert verdict.reason is None
    assert verdict.profile is not None
    assert verdict.profile.activity == 0
    assert verdict.profile.maintenance == 0
    assert verdict.profile.community == 0
    assert verdict.profile.freshness == 0
    assert verdict.score == 0
    assert verdict.grade == "停滞"


def test_zero_stars_and_forks_with_active_commits_matches_yijian_rili() -> None:
    snapshot = _snapshot(
        database_id=1277063994,
        full_name="a-RunShine/yijian-rili",
        pushed_at=datetime(2026, 10, 30, 5, 55, 32, tzinfo=UTC),
        stars=0,
        forks=0,
        has_issues_enabled=True,
        open_issues=1,
        closed_issues=57,
        commits_4w=65,
    )

    verdict = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)

    assert verdict.assessable is True
    assert verdict.profile is not None
    assert verdict.profile.activity == 49
    assert verdict.profile.maintenance == 98
    assert verdict.profile.community == 0
    assert verdict.profile.freshness == 100
    assert verdict.score == 62
    assert verdict.grade == "平稳"


def test_archived_repo_is_not_assessable_with_null_score_and_archived_flag() -> None:
    snapshot = _snapshot(
        database_id=3228505,
        full_name="atom/atom",
        is_archived=True,
        pushed_at=datetime(2023, 1, 3, 10, 49, 48, tzinfo=UTC),
        stars=60703,
        forks=17169,
        open_issues=960,
        closed_issues=16142,
        commits_4w=0,
    )

    verdict = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)

    assert verdict.assessable is False
    assert verdict.reason == "archived"
    assert verdict.score is None
    assert verdict.grade is None
    assert verdict.profile is None
    flag_codes = {flag.code for flag in verdict.risk_flags}
    assert "archived" in flag_codes
    assert "stale_180d" in flag_codes


def test_all_dimensions_missing_returns_no_data_not_assessable() -> None:
    snapshot = _snapshot(
        pushed_at=None,
        stars=None,
        forks=None,
        has_issues_enabled=True,
        open_issues=None,
        closed_issues=None,
        commits_4w=None,
    )

    verdict = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)

    assert verdict.assessable is False
    assert verdict.reason == "no_data"
    assert verdict.score is None
    assert verdict.grade is None
    assert verdict.profile is None


def test_evaluate_health_is_deterministic_for_frozen_assessed_at() -> None:
    snapshot = _snapshot(pushed_at=ASSESSED_AT - timedelta(days=200))

    v1 = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)
    v2 = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)
    v_later = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT + timedelta(days=300))

    assert v1 == v2
    assert v1.score is not None and v_later.score is not None
    assert v_later.score < v1.score


def test_grade_boundaries_and_custom_weights() -> None:
    # Maintenance-only repo (other dims missing) directly sets score to maintenance score
    for maintenance_closed, expected_grade in [
        (75, "良好"),
        (74, "平稳"),
        (50, "平稳"),
        (49, "偏弱"),
        (25, "偏弱"),
        (24, "停滞"),
    ]:
        snap = _snapshot(
            pushed_at=None,
            stars=None,
            forks=None,
            commits_4w=None,
            open_issues=100 - maintenance_closed,
            closed_issues=maintenance_closed,
        )
        verdict = evaluate_repo_health(snap, assessed_at=ASSESSED_AT)
        assert verdict.score == maintenance_closed
        assert verdict.grade == expected_grade

    custom_snap = _snapshot(
        pushed_at=ASSESSED_AT - timedelta(days=5),  # freshness = 100
        stars=0,
        forks=0,  # community = 0
        open_issues=10,
        closed_issues=0,  # maintenance = 0
        commits_4w=0,  # activity = 0
    )
    verdict_fresh_heavy = evaluate_repo_health(
        custom_snap,
        assessed_at=ASSESSED_AT,
        weights={"activity": 0.10, "maintenance": 0.10, "community": 0.10, "freshness": 0.70},
    )
    assert verdict_fresh_heavy.score == 70
    assert verdict_fresh_heavy.grade == "平稳"


def test_compute_bus_factor_filters_bots_and_falls_back_to_email_and_name() -> None:
    commits = [
        # Bot via user.login *[bot]
        {
            "committedDate": "2026-10-01T00:00:00Z",
            "author": {
                "name": "dependabot[bot]",
                "email": "49699333+dependabot[bot]@users.noreply.github.com",
                "user": {"login": "dependabot[bot]"},
            },
        },
        # Bot via bare dependabot / Renovate case-insensitive without user object
        {
            "committedDate": "2026-10-02T00:00:00Z",
            "author": {"name": "Dependabot", "email": "support@dependabot.com", "user": None},
        },
        {
            "committedDate": "2026-10-03T00:00:00Z",
            "author": {"name": "Renovate", "email": "bot@renovateapp.com", "user": None},
        },
        {
            "committedDate": "2026-10-04T00:00:00Z",
            "author": {
                "name": "github-actions",
                "email": "actions@github.com",
                "user": {"login": "github-actions[bot]"},
            },
        },
        # Human Alice via user.login (same user, mixed case)
        *[
            {
                "committedDate": f"2026-10-{10 + i:02d}T12:00:00Z",
                "author": {
                    "name": "Alice",
                    "email": f"alice{i}@example.com",
                    "user": {"login": "Alice" if i % 2 == 0 else "alice"},
                },
            }
            for i in range(8)
        ],
        # Human Bob via fallback normalized email (user is None, name differs)
        {
            "committedDate": "2026-10-20T00:00:00Z",
            "author": {"name": "Bob B.", "email": "Bob@Example.COM ", "user": None},
        },
        {
            "committedDate": "2026-10-21T00:00:00Z",
            "author": {"name": "Robert", "email": "bob@example.com", "user": None},
        },
        # Human Carol via fallback name when both user and email are missing
        {
            "committedDate": "2026-10-31T00:00:00Z",
            "author": {"name": " Carol ", "email": None, "user": None},
        },
    ]

    summary = compute_bus_factor(commits)

    assert summary.total_commits == 15
    assert summary.bot_commits == 4
    assert summary.recent_human_commits == 11
    assert summary.unique_human_authors == 3
    assert summary.top_author_share == pytest.approx(8 / 11)
    assert summary.window_span_days == pytest.approx(30.0)


def test_compute_bus_factor_handles_empty_or_bot_only_commits() -> None:
    empty_summary = compute_bus_factor([])
    assert empty_summary.recent_human_commits == 0
    assert empty_summary.unique_human_authors == 0
    assert empty_summary.top_author_share is None
    assert empty_summary.window_span_days is None

    bot_only = compute_bus_factor(
        [
            {
                "committedDate": "2026-10-01T00:00:00Z",
                "author": {
                    "name": "renovate[bot]",
                    "email": None,
                    "user": {"login": "renovate[bot]"},
                },
            }
        ]
    )
    assert bot_only.bot_commits == 1
    assert bot_only.recent_human_commits == 0
    assert bot_only.unique_human_authors == 0
    assert bot_only.top_author_share is None
    assert bot_only.window_span_days == pytest.approx(0.0)


def test_risk_flags_emit_independently_without_altering_numeric_score() -> None:
    baseline = _snapshot(
        full_name="new-owner/lib",
        previous_names=[],
        pushed_at=ASSESSED_AT - timedelta(days=180),  # exactly 180d -> NOT > 180d
        recent_human_commits=9,  # below threshold 10
        top_author_share=1.0,
    )
    baseline_verdict = evaluate_repo_health(baseline, assessed_at=ASSESSED_AT)
    assert baseline_verdict.risk_flags == []

    flagged_snapshot = _snapshot(
        full_name="new-owner/lib",
        previous_names=["old-owner/lib"],
        pushed_at=ASSESSED_AT - timedelta(days=180, seconds=1),  # > 180d
        recent_human_commits=10,
        top_author_share=0.80,
    )
    mapping = PackageMapping(
        ecosystem="pypi",
        name="legacy-lib",
        version="1.0.0",
        repo_host="github.com",
        repo_full_name="new-owner/lib",
        is_deprecated=True,
        is_yanked=True,
        fetched_at=ASSESSED_AT,
    )

    flagged_verdict = evaluate_repo_health(
        flagged_snapshot,
        assessed_at=ASSESSED_AT,
        mapping=mapping,
    )

    # Flags do not modify the 4-dimension numeric score!
    stale_only_no_flags_snap = _snapshot(
        full_name="new-owner/lib",
        previous_names=[],
        pushed_at=ASSESSED_AT - timedelta(days=180, seconds=1),
        recent_human_commits=20,
        top_author_share=0.5,
    )
    assert flagged_verdict.score == evaluate_repo_health(
        stale_only_no_flags_snap, assessed_at=ASSESSED_AT
    ).score

    codes = {f.code for f in flagged_verdict.risk_flags}
    assert codes == {
        "deprecated",
        "yanked",
        "bus_factor_1",
        "ownership_transfer",
        "stale_180d",
    }

    # Package-level flags still surface even when snapshot is None (Unmapped package)
    unmapped_flags = evaluate_risk_flags(None, ASSESSED_AT, mapping=mapping)
    assert {f.code for f in unmapped_flags} == {"deprecated", "yanked"}


def test_bus_factor_flag_requires_measured_human_commit_sample() -> None:
    measured = _snapshot(
        full_name="solo/measured",
        recent_human_commits=10,
        top_author_share=1.0,
    )
    unsampled = _snapshot(
        full_name="solo/unsampled",
        recent_human_commits=None,
        top_author_share=1.0,
    )

    measured_codes = {f.code for f in evaluate_risk_flags(measured, ASSESSED_AT)}
    unsampled_codes = {f.code for f in evaluate_risk_flags(unsampled, ASSESSED_AT)}

    assert "bus_factor_1" in measured_codes
    assert "bus_factor_1" not in unsampled_codes


def test_missing_human_commit_sample_is_none_not_zero() -> None:
    snapshot = _snapshot(full_name="org/unsampled", recent_human_commits=None)

    verdict = evaluate_repo_health(snapshot, assessed_at=ASSESSED_AT)

    assert verdict.assessable is True
    assert "bus_factor_1" not in {f.code for f in verdict.risk_flags}

