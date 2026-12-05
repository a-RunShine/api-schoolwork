"""Model-seam tests for the single-source quota module and its validator."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from deppulse import quota
from deppulse.models import QuotaStatus, RateLimitBucket

RESET_AT = datetime(2026, 11, 25, 13, 0, tzinfo=UTC)


def test_authenticated_constructor_sets_clean_authenticated_state() -> None:
    status = quota.authenticated(limit=5000, remaining=4321, reset_at=RESET_AT)

    assert status.token_configured is True
    assert status.mode == "authenticated"
    assert status.degraded is False
    assert status.rate_limited is False
    assert status.degraded_reason is None
    assert status.limit == 5000
    assert status.remaining == 4321
    assert status.reset_at == RESET_AT


def test_unauthenticated_constructor_carries_no_degradation() -> None:
    status = quota.unauthenticated()

    assert status.token_configured is False
    assert status.mode == "unauthenticated"
    assert status.degraded is False
    assert status.rate_limited is False
    assert status.degraded_reason is None


def test_invalid_credential_constructor_degrades_with_reason() -> None:
    status = quota.invalid_credential("凭证无效", limit=5000, remaining=0)

    assert status.token_configured is True
    assert status.mode == "degraded"
    assert status.degraded is True
    assert status.rate_limited is False
    assert status.degraded_reason == "凭证无效"
    assert status.limit == 5000
    assert status.remaining == 0


def test_rate_limited_constructor_sets_both_flags_and_reason() -> None:
    buckets = {"graphql": RateLimitBucket(limit=5000, remaining=0, reset_at=RESET_AT)}
    status = quota.rate_limited(
        "配额耗尽", limit=5000, remaining=0, reset_at=RESET_AT, buckets=buckets
    )

    assert status.token_configured is True
    assert status.mode == "rate_limited"
    assert status.degraded is True
    assert status.rate_limited is True
    assert status.degraded_reason == "配额耗尽"
    assert status.reset_at == RESET_AT
    assert status.buckets["graphql"].remaining == 0


def test_unavailable_constructor_degrades_with_reason() -> None:
    status = quota.unavailable("上游不可用")

    assert status.token_configured is True
    assert status.mode == "degraded"
    assert status.degraded is True
    assert status.rate_limited is False
    assert status.degraded_reason == "上游不可用"


def test_constructors_do_not_share_bucket_dicts() -> None:
    first = quota.authenticated()
    second = quota.authenticated()

    first.buckets["graphql"] = RateLimitBucket(remaining=1)

    assert second.buckets == {}


@pytest.mark.parametrize(
    "overrides",
    [
        # unauthenticated must not claim a credential or degradation
        {"mode": "unauthenticated", "token_configured": True},
        {"mode": "unauthenticated", "degraded": True},
        {"mode": "unauthenticated", "degraded_reason": "不该有原因"},
        # authenticated must be clean and credentialed
        {"mode": "authenticated", "token_configured": False},
        {"mode": "authenticated", "degraded": True},
        {"mode": "authenticated", "rate_limited": True},
        {"mode": "authenticated", "degraded_reason": "不该有原因"},
        # degraded requires a token and a reason, and must not claim rate limiting
        {"mode": "degraded", "token_configured": True, "degraded": True},
        {
            "mode": "degraded",
            "token_configured": False,
            "degraded": True,
            "degraded_reason": "原因",
        },
        {
            "mode": "degraded",
            "token_configured": True,
            "degraded": False,
            "degraded_reason": "原因",
        },
        {
            "mode": "degraded",
            "token_configured": True,
            "degraded": True,
            "rate_limited": True,
            "degraded_reason": "原因",
        },
        # rate_limited requires both flags and a reason
        {
            "mode": "rate_limited",
            "token_configured": True,
            "degraded": True,
            "rate_limited": True,
        },
        {
            "mode": "rate_limited",
            "token_configured": True,
            "degraded": True,
            "rate_limited": False,
            "degraded_reason": "原因",
        },
        {
            "mode": "rate_limited",
            "token_configured": True,
            "degraded": False,
            "rate_limited": True,
            "degraded_reason": "原因",
        },
    ],
)
def test_validator_rejects_contradictory_status(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        QuotaStatus(**overrides)


def test_default_quota_status_is_a_valid_unauthenticated_state() -> None:
    status = QuotaStatus()

    assert status.mode == "unauthenticated"
    assert status.token_configured is False
    assert status.degraded is False
