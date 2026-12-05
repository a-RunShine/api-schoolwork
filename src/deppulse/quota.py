"""Pure named constructors for the single-source upstream quota status.

Credential identity and data degradation are separate concerns: a missing token
is ``unauthenticated`` and never a degradation by itself, while a rejected token
or an unreachable upstream is ``degraded`` with a reason. Nothing here performs
I/O; callers pass the telemetry they already received from the upstream.
"""

from __future__ import annotations

from datetime import datetime

from deppulse.models import QuotaMode, QuotaStatus, RateLimitBucket

Buckets = dict[str, RateLimitBucket] | None


def _build(
    *,
    mode: QuotaMode,
    token_configured: bool,
    degraded: bool,
    rate_limited: bool,
    degraded_reason: str | None,
    limit: int | None,
    remaining: int | None,
    reset_at: datetime | None,
    buckets: Buckets,
) -> QuotaStatus:
    return QuotaStatus(
        token_configured=token_configured,
        mode=mode,
        degraded=degraded,
        rate_limited=rate_limited,
        degraded_reason=degraded_reason,
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        buckets=dict(buckets or {}),
    )


def authenticated(
    *,
    limit: int | None = None,
    remaining: int | None = None,
    reset_at: datetime | None = None,
    buckets: Buckets = None,
) -> QuotaStatus:
    """A usable credential and no degradation."""
    return _build(
        mode="authenticated",
        token_configured=True,
        degraded=False,
        rate_limited=False,
        degraded_reason=None,
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        buckets=buckets,
    )


def unauthenticated() -> QuotaStatus:
    """No credential; this is an identity state, not a data degradation."""
    return _build(
        mode="unauthenticated",
        token_configured=False,
        degraded=False,
        rate_limited=False,
        degraded_reason=None,
        limit=None,
        remaining=None,
        reset_at=None,
        buckets=None,
    )


def _degraded(
    reason: str,
    *,
    limit: int | None,
    remaining: int | None,
    reset_at: datetime | None,
    buckets: Buckets,
) -> QuotaStatus:
    return _build(
        mode="degraded",
        token_configured=True,
        degraded=True,
        rate_limited=False,
        degraded_reason=reason,
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        buckets=buckets,
    )


def invalid_credential(
    reason: str,
    *,
    limit: int | None = None,
    remaining: int | None = None,
    reset_at: datetime | None = None,
    buckets: Buckets = None,
) -> QuotaStatus:
    """A configured credential was rejected upstream."""
    return _degraded(
        reason,
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        buckets=buckets,
    )


def unavailable(
    reason: str,
    *,
    limit: int | None = None,
    remaining: int | None = None,
    reset_at: datetime | None = None,
    buckets: Buckets = None,
) -> QuotaStatus:
    """Upstream could not serve the request for a reason other than quota."""
    return _degraded(
        reason,
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        buckets=buckets,
    )


def rate_limited(
    reason: str,
    *,
    limit: int | None = None,
    remaining: int | None = None,
    reset_at: datetime | None = None,
    buckets: Buckets = None,
) -> QuotaStatus:
    """The upstream quota is exhausted; both degraded and rate_limited hold."""
    return _build(
        mode="rate_limited",
        token_configured=True,
        degraded=True,
        rate_limited=True,
        degraded_reason=reason,
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        buckets=buckets,
    )
