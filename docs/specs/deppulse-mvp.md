# DepPulse MVP Specification

## Problem Statement

Existing dependency checks (`Dependabot`, `npm audit`, `pip-audit`) focus on disclosed CVEs. Engineering teams adopting open-source packages or reviewing dependency manifests have no lightweight way to catch maintenance supply-chain risks before a CVE is ever filed: packages whose upstream repository is already `Archived`, stalled (`Freshness` > 180 days), concentrated in a single human contributor (`Bus Factor = 1`), quietly transferred via `301` ownership changes, or misread due to PR-inflated `open_issues_count`. Meanwhile, picking a healthier replacement requires opening multiple registry and GitHub tabs manually.

## Solution

Upgrade `RepoPulse` into `DepPulse`: a single-process Python (`FastAPI` + `SQLite`) service and single-page Web Console that accepts a `Manifest` (`package.json`, `requirements.txt`, `pyproject.toml`, `go.mod`) or a set of 2–4 `Alternative` candidates, resolves each `Package` to its `Repository` via `deps.dev` and versioned registry fallbacks, deduplicates monorepo targets by GitHub numeric `database_id`, enriches repository snapshots in batches via GitHub GraphQL v4 (with REST `301` fallback), preserves the calibrated 4-dimension `Health Score` (`null` vs `0`), overlays independent `Risk Flags`, surfaces built-in replacement suggestions where known, and exports an auditable JSON/Markdown summary. An optional CLI/GitHub Action script lets teams invoke the same API on dependency changes without maintaining a GitHub App webhook server.

## User Stories

1. As a developer evaluating a project's dependencies, I want to upload or paste a `package.json`, `requirements.txt`, `pyproject.toml`, or `go.mod` manifest, so that I see every dependency's `Health Score`, `Health Grade`, and `Risk Flags` in one view.
2. As a developer inspecting a flagged package, I want to separate package-level deprecation/yanking (`Deprecated`) from repository archival (`Archived`), so that I understand whether the risk is at the package registry or source repository level.
3. As a developer auditing a repository with missing upstream links (such as an off-forge Go module or homepage-only PyPI package), I want to see an explicit `Unmapped` state rather than a fabricated `0` score, so that missing metadata is never mistaken for an unhealthy project.
4. As a developer evaluating an `Archived` repository, I want to see `Not Assessable` (`null` score) rather than `0`, so that deliberate archival is distinguished from active-but-failing maintenance.
5. As a developer reviewing a repo that disables GitHub Issues (`has_issues_enabled = false`), I want the `Maintenance Responsiveness` dimension marked unavailable and the remaining dimensions renormalized, so that issue-disabled projects like `linux` are still assessed fairly.
6. As a maintainer reviewing high-risk packages, I want to see `Bus Factor` (unique human contributors and top-author share over the recent 100-commit window excluding bots), so that single-maintainer concentration is flagged even when recent commit volume looks high.
7. As a security reviewer, I want any `301` repository rename or ownership transfer detected and recorded against the immutable numeric `database_id`, so that sudden owner changes are surfaced without losing historical cache continuity.
8. As a developer facing a flagged dependency (e.g. `request`, `moment`, `pypdf2`, `tslint`), I want built-in `Alternative` suggestions when available, and an honest notice plus a side-by-side comparison workspace when no built-in mapping exists, so that I can verify healthier replacements using live metrics.
9. As an engineer choosing between 2–4 candidate libraries, I want a dedicated package comparison endpoint and UI tab displaying aligned 4-dimension `Health Profiles`, `Bus Factor`, `Risk Flags`, and freshness, so that I can justify package selection objectively.
10. As an API consumer or operator, I want upstream GitHub GraphQL/REST rate-limit telemetry visible in API responses and the console footer while `GITHUB_TOKEN` remains strictly server-side, so that quota consumption and cached/degraded responses remain transparent and secure.
11. As a team lead needing audit evidence, I want to export a manifest scan as JSON or Markdown and optionally run a lightweight GitHub Action against the backend API, so that dependency decisions are reproducible and reviewable.

## Implementation Decisions

- **Pure scoring and assessment core**: Preserve the exact RepoPulse 4-dimension normalization formulas and default weights (`activity` 0.35, `maintenance` 0.30, `community` 0.20, `freshness` 0.15) with an explicit `assessed_at` timestamp input so identical snapshots always yield deterministic scores. Compute `Bus Factor` from the recent non-bot commit window (flagging `bus_factor_1` when human commit count >= 10 and top human contributor share >= 0.80). The pure `assessment` module owns status precedence and emits discrete `Risk Flags` (`archived`, `deprecated`, `yanked`, `bus_factor_1`, `ownership_transfer`, `stale_180d`) alongside the outcome without modifying the 4-dimension score formula.
- **Canonical snapshot and outcome shapes**:

```text
PackageRef:    { ecosystem: "npm"|"pypi"|"go", name: str, version: str|None }
RepoSnapshot:  { database_id: int, node_id: str|None, full_name: str,
                 previous_names: list[str], is_archived: bool, pushed_at: datetime,
                 stars: int, forks: int, has_issues_enabled: bool,
                 open_issues: int|None, closed_issues: int|None,
                 commits_4w: int|None, recent_human_commits: int,
                 top_author_share: float|None, unique_human_authors: int|None,
                 fetched_at: datetime }
HealthVerdict: { score: int, grade: str|None, grade_note: str|None,
                 profile: dict[str, int|None]|None, assessed_at: datetime|None }
AssessmentOutcome: { status: "assessed"|"not_assessable"|"unmapped"|"degraded",
                     reason: "archived"|"no_data"|"unsupported_host"|None,
                     verdict: HealthVerdict|None,
                     risk_flags: list[RiskFlag],
                     degradation: { code: "stale_cache"|"upstream_unavailable"|"repo_not_found",
                                    message: str }|None,
                     message: str|None }
ManifestItemResult: { package: PackageRef, mapping: PackageMapping|None,
                      repository: RepoSnapshot|None, outcome: AssessmentOutcome,
                      alternatives: list[AlternativeCandidate],
                      alternatives_note: str|None, monorepo_shared_with: list[str] }
RepoDetailResponse: { repository: RepoSnapshot, outcome: AssessmentOutcome,
                      cache_stale: bool, quota: QuotaStatus }
```

- **Single assessment result**: `outcome.status` has exactly four values and `error` is removed. `verdict` exists only when the repository is assessable and always carries an integer `score`; `reason` only for `not_assessable`; `risk_flags` live only on the outcome; `degradation` carries a code and a human-readable message. Status precedence is unsupported host → `not_assessable` (`unsupported_host`), no repository → `unmapped`, snapshot present → `assessed` or `not_assessable` (`archived`/`no_data`), no snapshot → `degraded`. An assessed result served from a stale cache carries `stale_cache` degradation so the item outcome names the reason. `scan.degraded` means at least one item outcome used degraded data (including `stale_cache`), while `quota.degraded` only describes the upstream quota/credential state; the two can differ, and the specific cause stays on the item outcome's `degradation`. Scans stored before this contract are not migrated or served, and `list_scans` skips them; anyone needing that history should export before upgrading.

- **Two-stage package mapping with monorepo deduplication**: Resolve each parsed `PackageRef` first via `deps.dev` API v3 `GetVersion`, falling back to version-specific registry endpoints (`GET /{pkg}/{version}` on npm—never `application/vnd.npm.install-v1+json`—and `GET /pypi/{pkg}/{version}/json` with PEP 753 `project_urls` normalization on PyPI). Deduplicate resolved GitHub repositories by normalized `(owner/repo)` before upstream querying and persist by numeric `database_id`.
- **Batched GraphQL enrichment + REST 301 recovery**: Query deduplicated repositories in chunks of 10–15 via GitHub GraphQL v4 aliases (`databaseId`, `id`, `nameWithOwner`, `isArchived`, `pushedAt`, `stargazerCount`, `forkCount`, `hasIssuesEnabled`, separate open/closed `issues` counts, `history(since)` 4-week count, and `history(first: 100)` commit authors). Whenever GraphQL returns `NOT_FOUND` or no cached `database_id` exists on a newly seen slug, invoke REST `GET /repos/{owner}/{repo}` with `follow_redirects=False` to detect and record `301` transfers, or `GET /repositories/{database_id}` for persistent resolution.
- **Quota status as a single source (ADR-0008)**: `QuotaStatus` has four modes — `authenticated` (credential present, no degradation), `unauthenticated` (no credential, not a degradation by itself), `degraded` (credential rejected or upstream unavailable, with a required reason), and `rate_limited` (quota exhausted; `degraded` and `rate_limited` both true, with a required reason). The `degraded` / `rate_limited` booleans always agree with `mode`; every status is built through the named constructors in the pure `quota` module, and a model validator rejects contradictory combinations. A missing credential carries no `degraded_reason`; when it prevents a fetch, the service attaches the missing-token reason to the item's `degradation` instead. `scan.degraded` stays true when any item outcome is `degraded` or carries a `degradation`, or when `quota.degraded` is true, so an unset `GITHUB_TOKEN` served from fresh cache is `quota.mode=unauthenticated` with `scan.degraded=false`. Cached snapshots remain servable; no fake `0` scores.
- **Refresh policy as a single pipeline input**: `use_cache` (default `true`) is passed once through `analyze_manifest` and `compare_packages` into the shared assessment pipeline, and from there into both the package-mapping layer and the repository-snapshot layer; no layer reads a separate flag. `use_cache=false` means "try fresh upstream first", not "never use cache": a mapping fetch that finds no repository stays `Unmapped` with no fallback to a cached mapping, while a repository refresh that fails falls back to the cached snapshot, keeps the item `assessed`, and attaches a `stale_cache` degradation with a readable reason. `GET /api/packages/compare` exposes the same optional `use_cache` query parameter. The repository-detail `refresh` parameter and the default TTL behavior are unchanged. See [ADR-0007](../adr/0007-refresh-policy-as-single-pipeline-input.md).
- **SQLite (`WAL`) cache tables**: Persist `package_mappings` (24h TTL), `repositories` (keyed by `database_id`, storing `previous_names` and snapshots with 6h TTL), and `manifest_scans` (scan records and serialized results for history/export).
- **Seed alternative mapping + comparison workspace**: Maintain a curated JSON/dict catalog (~35 common high-risk npm/PyPI/Go packages to modern replacements); never fabricate suggestions for packages absent from the catalog.
- **Server-side credential boundary and lightweight CI add-on**: Read `GITHUB_TOKEN` strictly from server environment; expose a minimal CLI entrypoint and ~15-line GitHub Action workflow example targeting `/api/analyze/manifest`.

## Testing Decisions

- **Behavior-focused tests through high seams**: Test manifest parsing (`package.json`, `requirements.txt`, `pyproject.toml`, `go.mod`), pure scoring + `Bus Factor` + `Risk Flag` rules, and FastAPI endpoints (`POST /api/analyze/manifest`, `GET /api/packages/compare`, `GET /api/repos/{database_id}`, `GET /api/scans`, `GET /api/scans/{scan_id}/export`) against temporary SQLite databases and `httpx.MockTransport` HTTP fixtures.
- **Mandatory regression fixtures**: Explicitly verify PR-filtered issue closure rate (`public-apis` case), `archived -> null` vs `has_issues_enabled=false` partial renormalization (`linux` case), `301` ownership transfer recording by `database_id`, monorepo deduplication (e.g. `@babel/core` + `@babel/parser` hitting GitHub once), npm `install-v1` header absence, PyPI `yanked` / PEP 753 URL extraction, and `GITHUB_TOKEN` omission/rate-limit degradation.
- **Refresh policy at the service seam**: Verify `use_cache=false` refetches mappings and repositories even when both caches are fresh, a failed repository refresh still returns `assessed` with a `stale_cache` degradation, a failed mapping fetch stays `unmapped`, the default path serves fresh caches without upstream calls, and the compare endpoint forwards the parameter.
- **Live & browser verification**: After tests pass, verify the running `uvicorn` app locally via HTTP requests and headless Chrome screenshot inspection of the Web Console.

## Out of Scope

- Full GitHub App registration, RSA `.pem` JWT signing, or public webhook tunneling.
- Multi-tenant user accounts, OAuth login flows, or subscription billing/pricing engines.
- Full recursive transitive dependency resolution across arbitrary lockfile formats beyond declared manifests and optional `package-lock.json` direct/top-level entries.
- Full CVE/advisory database mirroring or static AST malware analysis (surface direct `deps.dev` advisory presence as a factual signal only).

## Further Notes

- Canonical vocabulary: [GLOSSARY.md](../../GLOSSARY.md)
- Architecture Decision Records: [0001](../adr/0001-community-heat-as-snapshot.md), [0002](../adr/0002-issue-closure-rate-via-search.md), [0003](../adr/0003-repo-identity-by-id.md), [0004](../adr/0004-graphql-batch-enrichment-with-rest-301-fallback.md), [0005](../adr/0005-deps-dev-plus-versioned-registry-mapping.md), [0006](../adr/0006-assessment-outcome-as-single-result.md), [0007](../adr/0007-refresh-policy-as-single-pipeline-input.md), [0008](../adr/0008-quota-status-single-source.md)
- Feasibility research: [2026-11-25-deppulse-feasibility.md](../research/2026-11-25-deppulse-feasibility.md)
