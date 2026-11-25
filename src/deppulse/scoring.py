"""Pure, deterministic RepoPulse 4-dimension scoring, Bus Factor, and Risk Flag engine."""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from deppulse.models import (
    BusFactorSummary,
    CommitRecord,
    DimensionWeights,
    HealthGrade,
    HealthProfile,
    HealthVerdict,
    PackageMapping,
    RepoSnapshot,
    RiskFlag,
)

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
_STALE_DAYS_THRESHOLD = 180.0
_BUS_FACTOR_MIN_COMMITS = 10
_BUS_FACTOR_SHARE_THRESHOLD = 0.80


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _round_half_up(value: float) -> int:
    # Match JavaScript Math.round semantics on non-negative normalized values.
    return math.floor(value + 0.5)


def _clamp(value: int, lo: int = 0, hi: int = 100) -> int:
    return max(lo, min(hi, value))


def _parse_commit_datetime(raw: datetime | str | None) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return _ensure_utc(raw)
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return _ensure_utc(datetime.fromisoformat(text))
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
    days = (_ensure_utc(assessed_at) - _ensure_utc(pushed_at)).total_seconds() / 86400.0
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
        pushed_delta = _ensure_utc(assessed_at) - _ensure_utc(snapshot.pushed_at)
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
                        "pushed_at": _ensure_utc(snapshot.pushed_at).isoformat(),
                    },
                )
            )

    return flags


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
    mapping: PackageMapping | None = None,
    is_deprecated: bool = False,
    is_yanked: bool = False,
) -> HealthVerdict:
    """Evaluate 4-dimension Health Score, Grade, and independent Risk Flags deterministically."""
    resolved_weights = _resolve_weights(weights)
    frozen_assessed_at = _ensure_utc(assessed_at)
    risk_flags = evaluate_risk_flags(
        snapshot,
        frozen_assessed_at,
        mapping=mapping,
        is_deprecated=is_deprecated,
        is_yanked=is_yanked,
    )

    if snapshot.is_archived:
        return HealthVerdict(
            assessable=False,
            reason="archived",
            score=None,
            grade=None,
            grade_note=None,
            profile=None,
            risk_flags=risk_flags,
            assessed_at=frozen_assessed_at,
        )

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
        return HealthVerdict(
            assessable=False,
            reason="no_data",
            score=None,
            grade=None,
            grade_note=None,
            profile=None,
            risk_flags=risk_flags,
            assessed_at=frozen_assessed_at,
        )

    total_weight = sum(resolved_weights[k] for k, _ in present)
    if total_weight <= 0.0:
        return HealthVerdict(
            assessable=False,
            reason="no_data",
            score=None,
            grade=None,
            grade_note=None,
            profile=None,
            risk_flags=risk_flags,
            assessed_at=frozen_assessed_at,
        )

    weighted_sum = sum(v * resolved_weights[k] for k, v in present)
    score = _clamp(_round_half_up(weighted_sum / total_weight))
    grade, grade_note = grade_of(score)

    return HealthVerdict(
        assessable=True,
        reason=None,
        score=score,
        grade=grade,
        grade_note=grade_note,
        profile=HealthProfile(**dims),
        risk_flags=risk_flags,
        assessed_at=frozen_assessed_at,
    )
