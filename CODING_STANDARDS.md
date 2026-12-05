# DepPulse Coding Standards

Enforced across `src/deppulse/` and `tests/` by `ruff check`, `pytest`, and code review.

## 1. Domain & Boundary Rules (No Workarounds)
- **Use canonical terminology** from `GLOSSARY.md`: keep `Package` (ecosystem + name + version) separate from `Repository` (GitHub numeric `database_id`), `Unmapped` separate from `Not Assessable`, and `null` separate from `0` in `Health Score`.
- **Honor ADR-0001..0008**:
  - Never compute star growth rate (`ADR-0001`).
  - Never treat `open_issues_count` or `deps.dev` `openIssuesCount` as pure open issues (`ADR-0002`, `ADR-0004`, `ADR-0005`).
  - Never key cached repositories by `full_name`; always key by numeric `database_id` and record `301` redirects as `ownership_transfer` (`ADR-0003`, `ADR-0004`).
  - Never send `Accept: application/vnd.npm.install-v1+json` when resolving npm repositories (`ADR-0005`).
  - Never read `deps.dev` cached `scorecard` as primary health truth (`ADR-0005`).
  - Never let a cache layer read its own refresh flag; `use_cache` is one pipeline input for both mapping and repository layers, and a failed repository refresh falls back to the cached snapshot with `stale_cache` (`ADR-0007`).
  - Never construct `QuotaStatus` outside the pure `quota` module; a missing credential is `unauthenticated`, not a degradation, and the booleans must agree with `mode` (`ADR-0008`).
- **Credential boundary**: `GITHUB_TOKEN` stays strictly in server-side env (`os.environ`). Never log it, embed it in API responses, or expose it to frontend code. Mask any diagnostic suffix to last 4 chars at most.

## 2. Architecture & Code Quality
- **Pure scoring core**: Health scoring and `Risk Flag` evaluation accept frozen snapshot inputs + an explicit `assessed_at` timestamp; zero I/O or wall-clock calls inside scoring functions.
- **One assessment result (ADR-0006)**: `AssessmentOutcome` is the only place that carries status, not-assessable reason, verdict, risk flags, degradation, and the human-readable message. Do not reintroduce item-level `status`, `verdict`, `risk_flags`, or `error`, and do not add a second flag source.
- **Dependency injection for HTTP**: All upstream clients (`deps.dev`, npm, PyPI, GitHub GraphQL/REST) accept an `httpx.AsyncClient` so tests use `httpx.MockTransport` without monkeypatching internals or hitting live networks.
- **Explicit error/degradation states**: Distinguish `assessed`, `unmapped`, `not_assessable`, and `degraded` cleanly; never coerce missing metrics into `0`.
- **Small, single-purpose modules**: Keep functions concise with early returns and shallow nesting; extract shared helpers instead of duplicating normalization or retry logic.

## 3. Frontend (single-page console)
- **Consume the design tokens, never hardcode.** Color, radius, shadow, motion duration and easing come from `:root` in `src/deppulse/static/index.html`. Adding a raw hex, a literal duration, or a one-off radius is a bug, not a shortcut. The full token set, the hard constraints (no pure black, no cool grey, no gradients, radius 6–12px) and the light/dark pairing are in `docs/DESIGN.md`.
- **Layout stability is a contract.** Controls that express the page skeleton — toolbar, KPI strip, table head, status bar — keep the same coordinates across every state: empty, error, loading, loaded, selected, filtered, history reload. Do not conditionally mount or unmount them to fit content; disable them instead. Verify with `node scripts/check_layout_stability.mjs --serve`.
- **Escape untrusted text.** Any value interpolated into `innerHTML` goes through `esc()`. Package names, repository names and upstream descriptions are controlled by third parties.
- **Two layers of UI tests.** Structural assertions (element ids, data-filter keys, branch order) protect wiring; terminology and language assertions protect the vocabulary defined in `GLOSSARY.md`. Neither replaces the other — do not trade one for the other when a copy change makes a test fail.

## 4. Quality Gates
Before marking any ticket done, run:
```bash
uv run ruff check src tests
uv run pytest
node scripts/check_layout_stability.mjs --serve   # needs Chrome + Node 22, hits real upstream
```

CI enforces the first two on every push and pull request; the layout check runs in its own job and fails (rather than skips) when Chrome is missing.
