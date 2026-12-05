"""Canonical Pydantic v2 domain models for DepPulse."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Ecosystem = Literal["npm", "pypi", "go"]
HealthGrade = Literal["良好", "平稳", "偏弱", "停滞"]
NotAssessableReason = Literal["archived", "no_data", "unsupported_host"]
AssessmentStatus = Literal["assessed", "not_assessable", "unmapped", "degraded"]
DegradationCode = Literal["stale_cache", "upstream_unavailable", "repo_not_found"]
RiskFlagCode = Literal[
    "archived",
    "deprecated",
    "yanked",
    "bus_factor_1",
    "ownership_transfer",
    "stale_180d",
]
RiskSeverity = Literal["high", "medium", "low"]
QuotaMode = Literal["authenticated", "unauthenticated", "degraded", "rate_limited"]


class PackageRef(BaseModel):
    """Canonical reference to a dependency package declared in a manifest."""

    ecosystem: Ecosystem
    name: str = Field(min_length=1)
    version: str | None = None
    scope: str | None = None
    raw_spec: str | None = None

    @property
    def version_key(self) -> str:
        """Return the normalized storage version key (empty string when unpinned)."""
        return self.version or ""


class PackageMapping(BaseModel):
    """Resolved package-to-repository mapping and registry status metadata."""

    ecosystem: Ecosystem
    name: str = Field(min_length=1)
    version: str | None = None
    version_key: str = ""
    repo_host: str | None = None
    repo_full_name: str | None = None
    database_id: int | None = None
    monorepo_dir: str | None = None
    relation_provenance: str | None = None
    is_deprecated: bool = False
    deprecated_reason: str | None = None
    is_yanked: bool = False
    yanked_reason: str | None = None
    advisory_ids: list[str] = Field(default_factory=list)
    homepage_url: str | None = None
    source: str = "deps.dev"
    fetched_at: datetime

    @model_validator(mode="after")
    def _sync_version_key(self) -> "PackageMapping":
        if not self.version_key and self.version:
            self.version_key = self.version
        return self


class CommitActorUser(BaseModel):
    """GitHub user identity attached to a Git commit actor."""

    login: str | None = None


class CommitAuthor(BaseModel):
    """Git commit author metadata matching GitHub GraphQL GitActor."""

    name: str | None = None
    email: str | None = None
    user: CommitActorUser | None = None


class CommitRecord(BaseModel):
    """Commit node from a repository's recent default-branch history."""

    model_config = ConfigDict(populate_by_name=True)

    committed_date: datetime | str | None = Field(default=None, alias="committedDate")
    author: CommitAuthor | None = None


class BusFactorSummary(BaseModel):
    """Recent commit concentration summary computed after filtering bots."""

    total_commits: int = 0
    bot_commits: int = 0
    recent_human_commits: int = 0
    unique_human_authors: int | None = 0
    top_author_share: float | None = None
    window_span_days: float | None = None


class RepoSnapshot(BaseModel):
    """Point-in-time raw metrics snapshot for a repository keyed by numeric database_id."""

    database_id: int = Field(ge=1)
    node_id: str | None = None
    full_name: str = Field(min_length=1)
    previous_names: list[str] = Field(default_factory=list)
    description: str | None = None
    language: str | None = None
    is_archived: bool = False
    pushed_at: datetime | None = None
    stars: int | None = Field(default=None, ge=0)
    forks: int | None = Field(default=None, ge=0)
    has_issues_enabled: bool = True
    open_issues: int | None = Field(default=None, ge=0)
    closed_issues: int | None = Field(default=None, ge=0)
    commits_4w: int | None = Field(default=None, ge=0)
    recent_human_commits: int | None = Field(default=None, ge=0)
    top_author_share: float | None = Field(default=None, ge=0.0, le=1.0)
    unique_human_authors: int | None = Field(default=None, ge=0)
    commit_window_days: float | None = Field(default=None, ge=0.0)
    fetched_at: datetime


class DimensionWeights(BaseModel):
    """Configurable 4-dimension weights summing to 1.0."""

    activity: float = Field(default=0.35, ge=0.0)
    maintenance: float = Field(default=0.30, ge=0.0)
    community: float = Field(default=0.20, ge=0.0)
    freshness: float = Field(default=0.15, ge=0.0)

    @model_validator(mode="after")
    def _validate_sum(self) -> "DimensionWeights":
        total = self.activity + self.maintenance + self.community + self.freshness
        if abs(total - 1.0) > 1e-6:
            msg = f"Dimension weights must sum to 1.0, got {total:.6f}"
            raise ValueError(msg)
        return self

    def as_dict(self) -> dict[str, float]:
        """Return weights keyed by dimension name."""
        return {
            "activity": self.activity,
            "maintenance": self.maintenance,
            "community": self.community,
            "freshness": self.freshness,
        }


class HealthProfile(BaseModel):
    """Four normalized 0-100 dimension scores (None when a dimension is unavailable)."""

    activity: int | None = Field(default=None, ge=0, le=100)
    maintenance: int | None = Field(default=None, ge=0, le=100)
    community: int | None = Field(default=None, ge=0, le=100)
    freshness: int | None = Field(default=None, ge=0, le=100)

    def as_dict(self) -> dict[str, int | None]:
        """Return dimension scores keyed by dimension name."""
        return {
            "activity": self.activity,
            "maintenance": self.maintenance,
            "community": self.community,
            "freshness": self.freshness,
        }


class RiskFlag(BaseModel):
    """Discrete supply-chain maintenance risk warning independent of 4-dim score."""

    code: RiskFlagCode
    severity: RiskSeverity
    label: str
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class HealthVerdict(BaseModel):
    """Deterministic score result, present only when a repository is assessable."""

    score: int = Field(ge=0, le=100)
    grade: HealthGrade | None = None
    grade_note: str | None = None
    profile: HealthProfile | None = None
    assessed_at: datetime | None = None


class ScoringResult(BaseModel):
    """Internal scoring output: either a verdict or the reason it is unavailable."""

    verdict: HealthVerdict | None = None
    reason: NotAssessableReason | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> "ScoringResult":
        if (self.verdict is None) == (self.reason is None):
            raise ValueError("ScoringResult must carry exactly one of verdict or reason")
        return self


class Degradation(BaseModel):
    """Why an outcome could not be produced from fresh upstream data."""

    code: DegradationCode
    message: str = Field(min_length=1)


class AssessmentOutcome(BaseModel):
    """Single assessment conclusion shared by API items, repo detail, CLI, and console."""

    status: AssessmentStatus
    reason: NotAssessableReason | None = None
    verdict: HealthVerdict | None = None
    risk_flags: list[RiskFlag] = Field(default_factory=list)
    degradation: Degradation | None = None
    message: str | None = None

    @model_validator(mode="after")
    def _status_shape(self) -> "AssessmentOutcome":
        if self.status == "assessed":
            if self.verdict is None:
                raise ValueError("assessed outcomes require a verdict")
            if self.reason is not None:
                raise ValueError("assessed outcomes must not carry a not_assessable reason")
        elif self.status == "not_assessable":
            if self.verdict is not None or self.reason is None:
                raise ValueError("not_assessable outcomes require a reason and no verdict")
            if not self.message:
                raise ValueError("not_assessable outcomes require a message")
            if self.degradation is not None:
                raise ValueError("not_assessable outcomes must not carry a degradation")
        elif self.status == "unmapped":
            if self.verdict is not None or self.reason is not None:
                raise ValueError("unmapped outcomes carry neither verdict nor reason")
            if not self.message:
                raise ValueError("unmapped outcomes require a message")
            if self.degradation is not None:
                raise ValueError("unmapped outcomes must not carry a degradation")
        elif self.status == "degraded":
            if self.verdict is not None or self.reason is not None:
                raise ValueError("degraded outcomes carry neither verdict nor reason")
            if self.degradation is None:
                raise ValueError("degraded outcomes require a degradation")
            if self.message is not None:
                raise ValueError("degraded outcomes put their explanation in degradation.message")
        if (
            self.degradation is not None
            and self.status == "assessed"
            and self.degradation.code != "stale_cache"
        ):
            raise ValueError("assessed outcomes may only carry stale_cache degradation")
        return self


class RateLimitBucket(BaseModel):
    """Rate limit telemetry for an upstream API bucket."""

    limit: int | None = None
    remaining: int | None = None
    reset_at: datetime | None = None


class QuotaStatus(BaseModel):
    """Server-side upstream rate-limit and degradation status (never carries secrets).

    Build these through ``deppulse.quota``; the validator below only lets one
    consistent shape per mode through, so booleans and reason cannot drift.
    """

    token_configured: bool = False
    mode: QuotaMode = "unauthenticated"
    degraded: bool = False
    rate_limited: bool = False
    degraded_reason: str | None = None
    limit: int | None = None
    remaining: int | None = None
    reset_at: datetime | None = None
    buckets: dict[str, RateLimitBucket] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _mode_consistency(self) -> "QuotaStatus":
        if self.mode == "unauthenticated":
            if self.token_configured:
                raise ValueError("unauthenticated quota must not claim a credential")
            if self.degraded or self.rate_limited:
                raise ValueError("unauthenticated quota is not a degradation")
            if self.degraded_reason is not None:
                raise ValueError("unauthenticated quota carries no degraded_reason")
        elif self.mode == "authenticated":
            if not self.token_configured:
                raise ValueError("authenticated quota requires token_configured=true")
            if self.degraded or self.rate_limited:
                raise ValueError("authenticated quota is not degraded or rate limited")
            if self.degraded_reason is not None:
                raise ValueError("authenticated quota carries no degraded_reason")
        elif self.mode == "degraded":
            if not self.token_configured:
                raise ValueError("degraded quota requires token_configured=true")
            if not self.degraded:
                raise ValueError("degraded quota requires degraded=true")
            if self.rate_limited:
                raise ValueError("degraded quota must use the rate_limited mode instead")
            if not self.degraded_reason:
                raise ValueError("degraded quota requires a degraded_reason")
        elif self.mode == "rate_limited":
            if not self.token_configured:
                raise ValueError("rate_limited quota requires token_configured=true")
            if not self.degraded:
                raise ValueError("rate_limited quota requires degraded=true")
            if not self.rate_limited:
                raise ValueError("rate_limited quota requires rate_limited=true")
            if not self.degraded_reason:
                raise ValueError("rate_limited quota requires a degraded_reason")
        return self


class AlternativeCandidate(BaseModel):
    """Curated replacement suggestion within the same package ecosystem."""

    ecosystem: Ecosystem
    name: str
    reason: str
    notes: str | None = None


class ManifestItemResult(BaseModel):
    """Assessment output for a single dependency entry inside a manifest scan."""

    package: PackageRef
    mapping: PackageMapping | None = None
    repository: RepoSnapshot | None = None
    outcome: AssessmentOutcome
    alternatives: list[AlternativeCandidate] = Field(default_factory=list)
    alternatives_note: str | None = None
    monorepo_shared_with: list[str] = Field(default_factory=list)


class ManifestScanSummary(BaseModel):
    """Summary metadata stored and listed for historical manifest scans."""

    scan_id: str = Field(min_length=1)
    manifest_type: str = Field(min_length=1)
    filename: str | None = None
    ecosystem: Ecosystem | None = None
    total_packages: int = Field(default=0, ge=0)
    assessed_count: int = Field(default=0, ge=0)
    not_assessable_count: int = Field(default=0, ge=0)
    unmapped_count: int = Field(default=0, ge=0)
    flagged_count: int = Field(default=0, ge=0)
    unique_repos_count: int = Field(default=0, ge=0)
    degraded: bool = False
    created_at: datetime


class ManifestScanResult(ManifestScanSummary):
    """Complete manifest scan result including per-dependency verdicts and quota status."""

    assessed_at: datetime
    items: list[ManifestItemResult] = Field(default_factory=list)
    quota: QuotaStatus | None = None


class PackageCompareResponse(BaseModel):
    """Aligned comparison output for 2-4 candidate packages in one ecosystem."""

    ecosystem: Ecosystem
    assessed_at: datetime
    items: list[ManifestItemResult] = Field(default_factory=list)
    quota: QuotaStatus | None = None


class HealthCheckResponse(BaseModel):
    """Service liveness and database health check payload."""

    status: Literal["ok"] = "ok"
    version: str = "0.1.0"
    database: Literal["ok"] = "ok"
    token_configured: bool = False


class RepoDetailResponse(BaseModel):
    """Structured response for GET /api/repos/{database_id}."""

    repository: RepoSnapshot
    outcome: AssessmentOutcome
    cache_stale: bool = False
    quota: QuotaStatus
