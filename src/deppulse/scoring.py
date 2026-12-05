"""Pure, deterministic RepoPulse 4-dimension scoring and Bus Factor engine."""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from deppulse.models import (
    BusFactorSummary,
    CommitRecord,
    DimensionWeights,
    HealthGrade,
    HealthProfile,
    HealthVerdict,
    RepoSnapshot,
    ScoringResult,
)
from deppulse.utils import ensure_utc

DEFAULT_WEIGHTS = DimensionWeights()

_BOT_EXACT_NAMES = frozenset(
    {
        "dependabot",
        "renovate",
        "renovate bot",
        "dependabot-preview",
    }
)
_BOT_EMAILS = frozenset(
    {
        "bot@renovateapp.com",
        "support@dependabot.com",
    }
)


def _round_half_up(value: float) -> int:
    # Match JavaScript Math.round semantics on non-negative normalized values.
    return math.floor(value + 0.5)


def _clamp(value: int, lo: int = 0, hi: int = 100) -> int:
    return max(lo, min(hi, value))


def _parse_commit_datetime(raw: datetime | str | None) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return ensure_utc(raw)
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return ensure_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def norm_activity(commits_4w: int | None) -> int | None:
    """Normalize 4-week commit count using log10 compression against a 5,000 cap."""
    if commits_4w is None:
        return None
    v = math.log10(1 + max(0, commits_4w)) / math.log10(1 + 5000)
    return _clamp(_round_half_up(v * 100))


def compute_closure_rate(
    open_issues: int | None,
    closed_issues: int | None,
    *,
    has_issues_enabled: bool = True,
) -> float | None:
    """Compute issue closure percentage (0.0-100.0) when issues are enabled and non-empty."""
    if not has_issues_enabled or open_issues is None or closed_issues is None:
        return None
    total = open_issues + closed_issues
    if total <= 0:
        return None
    return _round_half_up((closed_issues / total) * 1000) / 10.0


def norm_maintenance(closure_rate: float | None) -> int | None:
    """Normalize issue closure rate percentage into 0-100."""
    if closure_rate is None:
        return None
    return _clamp(_round_half_up(closure_rate))


def norm_community(stars: int | None, forks: int | None) -> int | None:
    """Normalize stock stars and forks via log10 compression combined at 70/30 ratio."""
    if stars is None or forks is None:
        return None
    s = math.log10(1 + max(0, stars)) / math.log10(1 + 400000)
    f = math.log10(1 + max(0, forks)) / math.log10(1 + 80000)
    return _clamp(_round_half_up(((s * 0.7) + (f * 0.3)) * 100))


def norm_freshness(pushed_at: datetime | None, assessed_at: datetime) -> int | None:
    """Normalize age since pushed_at: 100 within 30 days, linear decay to 0 at 730 days."""
    if pushed_at is None:
        return None
    days = (ensure_utc(assessed_at) - ensure_utc(pushed_at)).total_seconds() / 86400.0
    if days <= 30.0:
        return 100
    raw = 100.0 - (days - 30.0) * (100.0 / 700.0)
    if raw <= 0.0:
        return 0
    return _clamp(_round_half_up(raw))


def grade_of(score: int | None) -> tuple[HealthGrade | None, str | None]:
    """Map numeric health score to canonical grade label and guidance note."""
    if score is None:
        return None, None
    if score >= 75:
        return "良好", "活跃维护，可以放心依赖。"
    if score >= 50:
        return "平稳", "正常运转，细节上可再观察。"
    if score >= 25:
        return "偏弱", "维护力度不足，引入前请评估替代方案。"
    return "停滞", "长期缺少推进，不建议新项目依赖。"


def _is_bot_token(token: str | None) -> bool:
    if not token:
        return False
    norm = token.strip().lower()
    if not norm:
        return False
    if norm.endswith("[bot]") or norm in _BOT_EXACT_NAMES or norm in _BOT_EMAILS:
        return True
    if "@" in norm:
        local = norm.split("@", 1)[0]
        if local.endswith("[bot]") or local in {"dependabot", "renovate"}:
            return True
    return False


def _extract_commit_fields(
    item: CommitRecord | Mapping[str, Any],
) -> tuple[datetime | None, str | None, str | None, str | None]:
    if isinstance(item, CommitRecord):
        dt = _parse_commit_datetime(item.committed_date)
        author = item.author
        login = author.user.login if author and author.user else None
        email = author.email if author else None
        name = author.name if author else None
        return dt, login, email, name

    raw_dt = item.get("committedDate", item.get("committed_date"))
    dt = _parse_commit_datetime(raw_dt)
    author = item.get("author")
    if not isinstance(author, Mapping):
        return dt, None, None, None
    user = author.get("user")
    login = user.get("login") if isinstance(user, Mapping) else None
    email = author.get("email")
    name = author.get("name")
    return dt, login, email, name


def _normalize_actor_key(
    login: str | None,
    email: str | None,
    name: str | None,
) -> tuple[bool, str | None]:
    clean_login = login.strip().lower() if isinstance(login, str) and login.strip() else None
    clean_email = email.strip().lower() if isinstance(email, str) and email.strip() else None
    clean_name = name.strip().lower() if isinstance(name, str) and name.strip() else None

    if _is_bot_token(clean_login):
        return True, None
    if clean_login is None and (_is_bot_token(clean_email) or _is_bot_token(clean_name)):
        return True, None
    if clean_login is not None:
        return False, f"login:{clean_login}"
    if clean_email is not None:
        return False, f"email:{clean_email}"
    if clean_name is not None:
        return False, f"name:{clean_name}"
    return False, None


def compute_bus_factor(
    commits: Sequence[CommitRecord | Mapping[str, Any]],
) -> BusFactorSummary:
    """Compute bot-filtered contributor concentration across a recent commit sample."""
    total_commits = len(commits)
    bot_commits = 0
    author_counts: Counter[str] = Counter()
    dates: list[datetime] = []

    for item in commits:
        dt, login, email, name = _extract_commit_fields(item)
        if dt is not None:
            dates.append(dt)
        is_bot, actor_key = _normalize_actor_key(login, email, name)
        if is_bot:
            bot_commits += 1
            continue
        if actor_key is not None:
            author_counts[actor_key] += 1

    recent_human = sum(author_counts.values())
    unique_humans = len(author_counts)
    top_share = (
        max(author_counts.values()) / recent_human if recent_human > 0 else None
    )
    window_days: float | None = None
    if dates:
        span = (max(dates) - min(dates)).total_seconds() / 86400.0
        window_days = max(0.0, span)

    return BusFactorSummary(
        total_commits=total_commits,
        bot_commits=bot_commits,
        recent_human_commits=recent_human,
        unique_human_authors=unique_humans,
        top_author_share=top_share,
        window_span_days=window_days,
    )


def _resolve_weights(
    weights: DimensionWeights | Mapping[str, float] | None,
) -> dict[str, float]:
    if weights is None:
        return DEFAULT_WEIGHTS.as_dict()
    if isinstance(weights, DimensionWeights):
        return weights.as_dict()
    return DimensionWeights(**weights).as_dict()


def evaluate_repo_health(
    snapshot: RepoSnapshot,
    assessed_at: datetime,
    *,
    weights: DimensionWeights | Mapping[str, float] | None = None,
) -> ScoringResult:
    """Evaluate the 4-dimension Health Score and Grade, or explain why it is unavailable."""
    resolved_weights = _resolve_weights(weights)
    frozen_assessed_at = ensure_utc(assessed_at)

    if snapshot.is_archived:
        return ScoringResult(reason="archived")

    closure_rate = compute_closure_rate(
        snapshot.open_issues,
        snapshot.closed_issues,
        has_issues_enabled=snapshot.has_issues_enabled,
    )
    dims = {
        "activity": norm_activity(snapshot.commits_4w),
        "maintenance": norm_maintenance(closure_rate),
        "community": norm_community(snapshot.stars, snapshot.forks),
        "freshness": norm_freshness(snapshot.pushed_at, frozen_assessed_at),
    }

    present = [(k, v) for k, v in dims.items() if v is not None]
    if not present:
        return ScoringResult(reason="no_data")

    total_weight = sum(resolved_weights[k] for k, _ in present)
    if total_weight <= 0.0:
        return ScoringResult(reason="no_data")

    weighted_sum = sum(v * resolved_weights[k] for k, v in present)
    score = _clamp(_round_half_up(weighted_sum / total_weight))
    grade, grade_note = grade_of(score)

    return ScoringResult(
        verdict=HealthVerdict(
            score=score,
            grade=grade,
            grade_note=grade_note,
            profile=HealthProfile(**dims),
            assessed_at=frozen_assessed_at,
        )
    )
