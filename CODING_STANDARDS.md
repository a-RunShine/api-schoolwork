# DepPulse Coding Standards

Enforced across `src/deppulse/` and `tests/` by `ruff check`, `pytest`, and code review.

## 1. Domain & Boundary Rules (No Workarounds)
- **Use canonical terminology** from `GLOSSARY.md`: keep `Package` (ecosystem + name + version) separate from `Repository` (GitHub numeric `database_id`), `Unmapped` separate from `Not Assessable`, and `null` separate from `0` in `Health Score`.
- **Honor ADR-0001..0005**:
  - Never compute star growth rate (`ADR-0001`).
  - Never treat `open_issues_count` or `deps.dev` `openIssuesCount` as pure open issues (`ADR-0002`, `ADR-0004`, `ADR-0005`).
  - Never key cached repositories by `full_name`; always key by numeric `database_id` and record `301` redirects as `ownership_transfer` (`ADR-0003`, `ADR-0004`).
  - Never send `Accept: application/vnd.npm.install-v1+json` when resolving npm repositories (`ADR-0005`).
  - Never read `deps.dev` cached `scorecard` as primary health truth (`ADR-0005`).
- **Credential boundary**: `GITHUB_TOKEN` stays strictly in server-side env (`os.environ`). Never log it, embed it in API responses, or expose it to frontend code. Mask any diagnostic suffix to last 4 chars at most.

## 2. Architecture & Code Quality
- **Pure scoring core**: Health scoring and `Risk Flag` evaluation accept frozen snapshot inputs + an explicit `assessed_at` timestamp; zero I/O or wall-clock calls inside scoring functions.
- **Dependency injection for HTTP**: All upstream clients (`deps.dev`, npm, PyPI, GitHub GraphQL/REST) accept an `httpx.AsyncClient` so tests use `httpx.MockTransport` without monkeypatching internals or hitting live networks.
- **Explicit error/degradation states**: Distinguish `rate_limited`, `unmapped`, `not_assessable`, and upstream errors cleanly; never coerce missing metrics into `0`.
- **Small, single-purpose modules**: Keep functions concise with early returns and shallow nesting; extract shared helpers instead of duplicating normalization or retry logic.

## 3. Quality Gates
Before marking any ticket done, run:
```bash
uv run ruff check src tests
uv run pytest
```
