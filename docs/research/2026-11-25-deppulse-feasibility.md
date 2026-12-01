# DepPulse Technical Feasibility & Architecture Research

**Date**: 2026-11-25  
**Scope**: Upgrading RepoPulse (single-repo GitHub REST v3 health evaluator) into DepPulse (open-source dependency health & maintenance risk governance tool) at course-assignment scale.  
**Verification Basis**: Every API shape, rate limit, and edge case below distinguishes between **live read-only checks executed on 2026-11-25**, **primary official docs / GraphQL SDL**, and **inferred runtime bounds** (e.g., authenticated GitHub GraphQL execution latency, since anonymous requests from shared egress IPs hit `403` during live checks).

---

## Executive Summary

Upgrading RepoPulse to DepPulse is **feasible within a single-developer course-assignment scope** using a three-layer architecture:

1. **Manifest / Package Layer**: Parse `package.json` / lockfiles (npm), `requirements.txt` / `pyproject.toml` (PyPI), and `go.mod` (Go), then resolve package metadata and source repositories via **`deps.dev` API v3** (`https://api.deps.dev/v3/...`) with **version-specific registry fallbacks** (`https://registry.npmjs.org/{pkg}/{version}` and `https://pypi.org/pypi/{pkg}/{version}/json`).
2. **Repository Enrichment Layer**: Replace RepoPulse's per-repo REST + `/search/issues` fan-out with **batched GitHub GraphQL API v4 queries** (`POST https://api.github.com/graphql`) using query aliases across chunks of ~10–15 deduplicated repositories per call, retaining REST `GET /repositories/{id}` only as a rename/301-transfer recovery fallback.
3. **Runtime & Storage Layer**: Run a lightweight **Python 3.12 backend** (`httpx`, stdlib `sqlite3`, `pytest`, optionally adding `fastapi[standard]` / `uvicorn` in a `uv`-managed `.venv`) with a server-side `GITHUB_TOKEN`, SQLite TTL caching keyed by immutable GitHub `databaseId`, and RepoPulse's single-file HTML/API delivery style.

### Key Surprises & Risks Discovered

- **`deps.dev` Scorecard staleness & `openIssuesCount` PR-mixing**: On 2026-11-25, `GET /v3/projects/{id}` returned `scorecard.date = 2026-08-24T00:00:00Z` (~92 days stale) across `lodash`, `react`, `requests`, `gin`, and `public-apis`, while OpenSSF's own `https://api.scorecard.dev/projects/...` returned `2026-11-23` / `2026-11-24`. Additionally, `deps.dev`'s `openIssuesCount` mirrors GitHub's PR-polluted `open_issues_count` (`2719` on `public-apis/public-apis`) and omits `closedIssuesCount`—recreating the exact distortion documented in RepoPulse [ADR-0002](file:///Users/sunshine/Desktop/EVERYTHING/api-development/docs/adr/0002-issue-closure-rate-via-search.md).
- **`deps.dev` path syntax & Go coverage gaps**: `GetDependencies` uses `:dependencies` (not `/dependencies`, which returns `404`), and supports only `npm`, `Cargo`, `Maven`, and `PyPI`—Go requests return `404 dependencies not found`. Furthermore, Go modules on non-GitHub/GitLab/Bitbucket origins (`golang.org/x/net` -> `go.googlesource.com/net`, `gopkg.in/yaml.v3`) return `relatedProjects: []`.
- **npm abbreviated metadata strips `repository`**: Sending `Accept: application/vnd.npm.install-v1+json` to `registry.npmjs.org/{pkg}` shrinks payloads (`request`: 307 KB -> 130 KB) and preserves `deprecated`, **but omits `repository` completely**. Querying `GET /{pkg}/{version}` (or `/{pkg}/latest`) returns ~2.5–5.2 KB per version while retaining both `repository` (including monorepo `directory`) and `deprecated`.
- **GitHub GraphQL has no anonymous mode & weaker 301 semantics**: Unauthenticated GitHub API requests on shared egress IPs failed immediately (`403 API rate limit exceeded`), and GraphQL cannot query by integer `databaseId` (`repository(owner, name)` uses strings; `node(id: ...)` uses global node IDs). Historical GitHub issues also document `NOT_FOUND` edge cases on renamed/reused repo paths under GraphQL.

---

## 1. Package-to-GitHub Mapping APIs

### 1.1 Google `deps.dev` API v3 (`https://api.deps.dev/v3`)

Source: [deps.dev API v3 Documentation](https://docs.deps.dev/api/v3/), [v3alpha Documentation](https://docs.deps.dev/api/v3alpha/), [google/deps.dev README](https://raw.githubusercontent.com/google/deps.dev/main/README.md), and [google/deps.dev#33](https://github.com/google/deps.dev/issues/33).

- **Auth & Terms**: No API key or authentication required. Subject to Google API Terms of Service; generated data is licensed CC-BY 4.0 and clients are **expressly permitted to cache responses** (`docs.deps.dev/api/v3/#terms`).
- **Rate Limits**: No formally specified fixed quota. Per maintainer comment in [google/deps.dev#33](https://github.com/google/deps.dev/issues/33), servers return `HTTP 429` if overwhelmed and callers should apply exponential backoff. Experimental `v3alpha` batch endpoints enforce a hard cap of **5,000 requests per batch** (`400` if exceeded).

| Method | Exact HTTP Endpoint | Relevant Fields Returned | Observed Behavior & Caveats (2026-11-25) |
|---|---|---|---|
| `GetPackage` | `GET /v3/systems/{system}/packages/{name}` | `versions[]` (`isDefault`, `isDeprecated`, `deprecatedReason`, `publishedAt`) | Systems: `GO`, `RUBYGEMS`, `NPM`, `CARGO`, `MAVEN`, `PYPI`, `NUGET`. Must percent-encode `/` and `@` (e.g., `%40babel%2Fcore`, `golang.org%2Fx%2Fnet`). |
| `GetVersion` | `GET /v3/systems/{system}/packages/{name}/versions/{ver}` | `relatedProjects[]` (`projectKey.id`, `relationType`, `relationProvenance`), `links[]`, `isDeprecated`, `deprecatedReason`, `advisoryKeys[]`, `licenses[]`, `attestations[]`, `projectStatus` (PyPI PEP 792) | `relatedProjects` restricts `projectKey.id` to `github.com/user/repo`, `gitlab.com/user/repo`, `bitbucket.org/user/repo`. `advisoryKeys` covers **direct** OSV advisories only. PyPI yanked versions appear as `isDeprecated: true` (verified on `requests@2.32.0`). |
| `GetDependencies` | `GET /v3/systems/{system}/packages/{name}/versions/{ver}:dependencies` | `nodes[]` (`SELF`, `DIRECT`, `INDIRECT`, `bundled`, `errors`), `edges[]` | Uses `:dependencies` (`/` returns `404`). Available for **npm, Cargo, Maven, PyPI only**; Go returns `404 dependencies not found` (use `:requirements` for `go.mod` `directDependencies` / `indirectDependencies`). |
| `GetProject` | `GET /v3/projects/{projectKey.id}` | `openIssuesCount`, `starsCount`, `forksCount`, `license`, `scorecard` (`date`, `overallScore`, `checks[]`), `ossFuzz` | `scorecard.date` lagged ~92 days (`2026-08-24`) behind `api.scorecard.dev` (`2026-11-23`/`24`). `openIssuesCount` includes PRs (`public-apis/public-apis` = `2719`), with no `closedIssuesCount`. |
| `GetProjectPackageVersions` | `GET /v3/projects/{projectKey.id}:packageversions` | Up to 1,500 `versions[]` linked to the repo (`SLSA_ATTESTATION` served first) | Verified on `github.com/babel/babel` (`200`). Useful for discovering all monorepo packages sharing one repo. |
| `GetVersionBatch` / `GetProjectBatch` (`v3alpha`) | `POST /v3alpha/versionbatch`, `POST /v3alpha/projectbatch` | Batch equivalents (plus `purl` on `v3alpha` versions) up to 5,000 items | Verified `200` live, but `v3alpha` explicitly carries **no stability guarantee** (`google/deps.dev` README). |
| `GetDependents` (`v3alpha`) | `GET /v3alpha/systems/{sys}/packages/{name}/versions/{ver}:dependents` | `dependentCount`, `directDependentCount`, `indirectDependentCount` | Verified on `lodash@4.17.21` (`22636` total / `7061` direct). Public dependents only; npm, Cargo, Maven, PyPI. |

**Empirical Mapping Observations & Coverage Limitations**:
- **Coverage exceptions** (`docs.deps.dev/api/v3/#coverage`): PyPI indexes only wheels and sdists; Go indexes only modules fetched via `proxy.golang.org` and their dependencies; project records exist only for GitHub/GitLab/Bitbucket repos associated with known packages.
- **Unverified provenance**: Most npm/PyPI `relatedProjects` entries carry `relationProvenance: "UNVERIFIED_METADATA"` (self-declared; `links` doc explicitly states `"links are not verified for correctness"`), whereas packages published via Trusted Publishing / SLSA report `SLSA_ATTESTATION` or `PYPI_PUBLISH_ATTESTATION`.
- **Go vanity vs non-GitHub hosts**: `k8s.io/client-go@v0.31.0` mapped cleanly via `GO_ORIGIN` to `github.com/kubernetes/client-go`, whereas `golang.org/x/net@v0.30.0` (`links` -> `https://go.googlesource.com/net`) and `gopkg.in/yaml.v3@v3.0.1` returned `relatedProjects: []`.
- **Monorepo subpath loss**: `@babel/core@7.25.2`, `@babel/parser`, and `@types/node@22.10.0` all mapped to root repos (`github.com/babel/babel`, `github.com/definitelytyped/definitelytyped`) without preserving subdirectory paths.

### 1.2 Direct Registry APIs (`registry.npmjs.org` & `pypi.org`)

Sources: [npm Registry API (`REGISTRY-API.md`)](https://github.com/npm/registry/blob/main/docs/REGISTRY-API.md), [npm Package Metadata (`package-metadata.md`)](https://github.com/npm/registry/blob/main/docs/responses/package-metadata.md), [npm `package.json` docs](https://docs.npmjs.com/cli/v10/configuring-npm/package-json), [PyPI JSON API docs](https://docs.pypi.org/api/json/), [PyPA Well-Known Project URLs (PEP 753)](https://packaging.python.org/en/latest/specifications/well-known-project-urls/), [PyPA Project Status Markers (PEP 792)](https://packaging.python.org/en/latest/specifications/project-status-markers/).

| Registry | Endpoint Pattern | Repo & Deprecation Signals | Verified Edge Cases & Operational Notes |
|---|---|---|---|
| **npm** | `GET /{pkg}` (full packument)<br>`GET /{pkg}/{ver}` or `/{pkg}/latest` (single version) | `repository` (`{type, url, directory?}` or string shorthand), `deprecated` string | Full packuments can exceed 10 MB (`@babel/core` = 828 KB, `request` = 307 KB). `Accept: application/vnd.npm.install-v1+json` cuts size (`request` -> 130 KB) and keeps `deprecated` **but strips `repository`**. `GET /{pkg}/{ver}` returns 2.5–5.2 KB with **both** `repository` (incl. `directory`) and `deprecated`, and works for scoped packages (`/@babel/core/7.25.2` -> `200`). URL schemes vary (`git+https://`, `git+ssh://`, `git://`, `github:moment/moment`). Subject to unauthenticated/AUP `429` throttling on heavy uncached traffic. |
| **PyPI** | `GET /pypi/{pkg}/json` (latest)<br>`GET /pypi/{pkg}/{ver}/json` (pinned) | `info.project_urls` dict, `info.home_page`, `info.yanked` (bool), `info.yanked_reason`, `vulnerabilities[]` | `releases` on `/pypi/{pkg}/json` is deprecated (use PEP 691 Index API `application/vnd.pypi.simple.v1+json` for version lists & PEP 792 `project-status`). `/pypi/{pkg}/json` reflects `yanked` for **latest** only (`requests` latest `2.34.2` had `yanked: False`, while `/pypi/requests/2.32.0/json` had `yanked: True`). `project_urls` keys are unstandardized historically (`Source`, `Code`, `Source Code`, `Homepage`); normalize via PEP 753 (strip ASCII punctuation/whitespace, lowercase; prefer `source`/`repository`/`sourcecode`/`github` over `homepage`). Missing repo URLs occur when hosted off-forge (`beautifulsoup4` -> `crummy.com`). Governed by PyPI AUP. |

**Many-to-One Monorepo Mapping Rule**: Because multiple packages (e.g., `@babel/core` + `@babel/parser`, or `lodash` + `lodash.debounce`) resolve to one GitHub repo, DepPulse must deduplicate repositories by normalized `(host, owner/repo)` before querying GitHub, while retaining each package's `directory` hint (`packages/babel-core`) so users know metrics reflect the parent monorepo.

---

## 2. GitHub GraphQL API v4 vs REST API v3

Sources: [GitHub GraphQL Rate Limits & Node Limits](https://docs.github.com/en/graphql/overview/rate-limits-and-query-limits-for-the-graphql-api), [Forming Calls with GraphQL](https://docs.github.com/en/graphql/guides/forming-calls-with-graphql), [REST Rate Limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), [REST Search Rate Limit](https://docs.github.com/en/rest/search/search#rate-limit), [Transferring a Repository](https://docs.github.com/en/repositories/creating-and-managing-repositories/transferring-a-repository), and [`octokit/graphql-schema` SDL](https://raw.githubusercontent.com/octokit/graphql-schema/master/schema.graphql).

### 2.1 Single Aliased Query Capability

Per `octokit/graphql-schema` SDL and GitHub's GraphQL docs, **a single `POST https://api.github.com/graphql` query using aliases (`r0: repository(owner: ..., name: ...)`) can fetch all required fields across multiple repositories**:

```graphql
query BatchRepoHealth {
  r0: repository(owner: "psf", name: "requests") {
    id
    databaseId
    nameWithOwner
    isArchived
    pushedAt
    stargazerCount
    forkCount
    hasIssuesEnabled
    openIssues: issues(first: 1, states: OPEN) { totalCount }
    closedIssues: issues(first: 1, states: CLOSED) { totalCount }
    defaultBranchRef {
      name
      target {
        ... on Commit {
          history(first: 100) {
            totalCount
            nodes {
              committedDate
              author {
                name
                email
                user { login }
              }
            }
          }
        }
      }
    }
  }
  rateLimit { cost remaining resetAt }
}
```

**Schema & Edge-Case Notes (SDL/Doc-Verified, Not Live-Executed with Token)**:
- **`issues(first: 1, states: ...)` vs omitting `first`**: GitHub's node-limit documentation states clients must pass `first` or `last` (`1`–`100`) on any connection; community reports indicate selecting *only* `totalCount` without `edges`/`nodes` can pass without `first`, so passing `first: 1` is the conservative spec-compliant choice (adds 1 node per connection).
- **`Repository` nullability & partial errors**: If one aliased `owner/name` no longer exists or is private, GraphQL returns that alias as `null` plus an entry in top-level `errors[]` while other aliases in the same batch still resolve.
- **Bus Factor estimation caveats (`history(first: 100)`)**: `history(first: 100)` inspects at most the 100 most recent commits on `defaultBranchRef` (null if repo is empty). `GitActor.user` is nullable (`null` when commit email is not linked to a GitHub account), so attribution should fall back to normalized `author.email` / `author.name` while filtering bot accounts (`*[bot]`, `dependabot`, `renovate`). Because 100 commits on a high-velocity repo (e.g., `babel/babel`) may span only days while on a low-velocity repo they span years, report both the **commit-window Bus Factor** (e.g., unique human contributors & top-author commit share over last 100 commits or 90 days) and the time span covered by those 100 commits.

### 2.2 Rate Limit & Cost Model Comparison

| Dimension | GitHub GraphQL API v4 | GitHub REST API v3 (Current RepoPulse Pattern) |
|---|---|---|
| **Unauthenticated Access** | Not supported (requires token; unauth IP check returned `403`). | 60 requests/hr per IP (search: 10 req/min). Unusable on shared IPs. |
| **Authenticated Primary Limit** | **5,000 points/hr** per user (PAT / user OAuth) or per standard GitHub App installation (scales +50/hr per repo >20 or user >20, max **12,500**; GHEC org: **10,000**; Actions `GITHUB_TOKEN`: **1,000/hr per repo**). | **5,000 requests/hr** core (App: 5,000–12,500, GHEC: 15,000, Actions: 1,000/hr per repo), **plus separate Search cap: 30 requests/min** (code search: 10/min). |
| **Billing Unit** | Normalized points: sum of unique connection requests (assuming `first`/`last` maxes out across nested connections) ÷ 100, rounded, **minimum 1 point/call**. | 1 HTTP request = 1 unit from core or search bucket. |
| **Cost for 60 Repositories** | With chunks of **15 repos/query**: each repo has 3 flat connections (`openIssues`, `closedIssues`, `history`), ~45 connection units -> **~1 point/query** (`45/100` rounded -> min `1`), i.e., **4 HTTP POST calls / ~4 primary points total** (inferred from GitHub's cost formula). | Per repo: 1 `/repos/{o}/{r}` + 2 `/search/issues` + 1 `/commits?per_page=100` = 4 calls -> **240 HTTP calls** including **120 search requests**, taking **>=4 minutes** just due to the 30 req/min search cap. |
| **Hard Execution & Secondary Limits** | **500,000 total nodes/call** (15 repos × ~102 nodes ≈ 1,530 nodes); **10-second timeout** (`502`/`504`, incurs extra point penalty); max **100 concurrent reqs**; **2,000 secondary pts/min** (1 pt per query); max **60s GraphQL CPU time / 60s real time**. | Max **100 concurrent reqs**; **900 secondary pts/min** (GET = 1 pt); **90s total CPU time / 60s**. |
| **301 Rename / Ownership Transfer Handling** | `repository(owner, name)` does not accept integer `databaseId`. Community reports show GraphQL occasionally returns `NOT_FOUND` on renamed/reused repos instead of transparent redirects. Persistent lookup requires storing GraphQL global `id` (`node(id: ...)` / `nodes(ids: [...])`). | `GET /repos/{old}/{name}` returns `301` with `https://api.github.com/repositories/{id}` (`ADR-0003`); `GET /repositories/{id}` resolves permanently across renames/transfers. |

**Recommended Hybrid Strategy**: Batch **10–15 repositories per GraphQL query** (keeps execution well below the 10-second timeout while costing ~1 point per batch), store both `databaseId` and GraphQL `id` in SQLite, and fall back to REST `GET /repos/{owner}/{name}` (with `follow_redirects=False` to explicitly log `301` transfers!) or `GET /repositories/{databaseId}` whenever GraphQL returns `NOT_FOUND`.

---

## 3. Lightweight GitHub Integration Options (Assignment Scope)

Sources: [About Authentication with a GitHub App](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/about-authentication-with-a-github-app), [Generating a JWT](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-json-web-token-jwt-for-a-github-app), [Generating an Installation Token](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app), [Validating Webhook Deliveries](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries), [Automatic Token Authentication (`GITHUB_TOKEN`)](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication).

| Option | Auth & Infra Requirements | Operational Complexity (1-Dev Assignment) | Quota & Capability Fit | Recommendation |
|---|---|---|---|---|
| **(a) Full GitHub App** | Register App; store RSA `.pem` private key; sign `RS256` JWTs (`exp <= 10 min`); exchange via `POST /app/installations/{id}/access_tokens` (1 hr expiry; stateless `ghs_APPID_JWT` format since Apr 2026); host public HTTPS webhook endpoint / tunnel (`smee.io`); verify `X-Hub-Signature-256` with constant-time HMAC. | **High**. Public ingress + key rotation + installation/webhook state machine add substantial boilerplate unrelated to dependency scoring. | 5,000–12,500 req or pts/hr per installation; needed only for multi-org PR check runs and automated private-repo onboarding. | **Defer**. Overkill for an assignment; consider only if productizing for multi-tenant SaaS. |
| **(b) GitHub Action / CLI Calling Backend API** | In-repo workflow uses built-in `secrets.GITHUB_TOKEN` (zero token setup); calls local/hosted DepPulse API or runs DepPulse CLI directly in CI. | **Low–Medium**. Only a ~15-line workflow YAML + CLI entrypoint; requires no webhook server or `.pem`/JWT handling. | `GITHUB_TOKEN` gets **1,000 req or pts/hr per repo** (15,000 on GHEC) and works cleanly on `pull_request` manifest diffs. | **Optional Add-on**. Great secondary demo (e.g., PR comment on `package.json` change), not primary UI. |
| **(c) Server-Side Token + On-Demand Manifest / Repo Analysis** | Fine-grained PAT (public read) or classic `public_repo` PAT in server env (`GITHUB_TOKEN`); browser never sees token (preserving RepoPulse's credential boundary). | **Lowest**. Zero webhooks, zero public tunnel, runs completely on `localhost` with `sqlite3` cache. | **5,000 GraphQL pts/hr** + **5,000 REST req/hr** + **30/min search**. Handles manifest upload (`package.json`, `requirements.txt`, `go.mod`), repo URL inspection, and side-by-side package comparison. | **Recommended Core**. Best commercial-realism-to-effort ratio. |

---

## 4. Competitive & Product Landscape

Sources: [OpenSSF Scorecard README](https://github.com/ossf/scorecard/blob/main/README.md) & [Checks](https://github.com/ossf/scorecard/blob/main/docs/checks.md), [deps.dev FAQ](https://docs.deps.dev/faq/), [GitHub Dependabot Alerts](https://docs.github.com/en/code-security/dependabot/dependabot-alerts/about-dependabot-alerts) & [Supported Ecosystems](https://docs.github.com/en/code-security/dependabot/ecosystems-supported-by-dependabot/supported-ecosystems-and-repositories), [Socket Getting Started](https://docs.socket.dev/docs/getting-started.md), [FAQ](https://docs.socket.dev/docs/faq.md), [Maintenance Alerts](https://docs.socket.dev/docs/maintenance.md).

| Tool | Primary Focus | Maintenance / Governance Signals | Gaps Relative to DepPulse |
|---|---|---|---|
| **OpenSSF Scorecard** | Repository security posture (0–10 heuristics: `Code-Review`, `Branch-Protection`, `Pinned-Dependencies`, `Dangerous-Workflow`, `Binary-Artifacts`, OSV `Vulnerabilities`). | `Maintained` (90-day commit/issue-collaborator activity; `archived` = 0); `Contributors` (GitHub profile `Company` diversity over last 30 commits). | Public weekly REST scans omit `CI-Tests`, `Contributors`, `Dependency-Update-Tool`; `Maintained` gives no issue closure rate; `Contributors` relies on self-reported profile `Company` rather than commit Bus Factor; no package comparison. |
| **deps.dev** | Cross-ecosystem dependency graph resolution, OSV CVEs, SPDX licenses, SLSA/publish attestations, dependent counts. | Surfaces registry deprecation/yank (`isDeprecated`), PyPI PEP 792 `projectStatus`, and cached OpenSSF Scorecard. | Cached Scorecard lagged ~3 months (`2026-08-24` vs `2026-11-24`); `openIssuesCount` mixes PRs with no closed-issue count; no Bus Factor calculation; no 301 ownership-transfer tracking. |
| **GitHub Dependabot** | Known CVE alerting (GitHub Advisory DB + JS/TS reachability preview) and automated version/security upgrade PRs. | Version bump PRs implicitly surface newer releases. | Reactive to disclosed CVEs and version bumps; does not flag healthy-looking unmaintained/archived packages without CVEs, Bus Factor risks, or ownership transfers. |
| **Socket.dev** | Proactive supply-chain attack & malware detection (80+ behavioral alerts: install scripts, network/shell/fs APIs, typosquatting), reachability, Firewall. | 3 coarse `Maintenance` alerts: `Deprecated`, `Unmaintained` (>5 years without update), `Socket optimized override available`. | Focused on malicious code behavior rather than maintenance responsiveness (issue closure rate), commit Bus Factor distribution, or recent stagnation (<5 years). |
| **DepPulse (Proposed)** | **Pre-adoption & ongoing maintenance-risk governance** for dependency manifests and package selection. | True issue closure rate (excluding PRs), `archived`/`deprecated`/`yanked` status, **explicit 301 ownership-transfer detection**, recent-commit **Bus Factor** (bot-filtered), freshness (`pushedAt`), plus optional Scorecard context. | Intentionally delegates deep CVE databases (OSV/Dependabot) and static malware AST scanning (Socket) to existing signals rather than duplicating them. |

**Distinct Product Positioning**: Existing tools concentrate heavily on **security posture** (Scorecard), **vulnerability/graph inventory** (Dependabot, `deps.dev`), or **malicious behavioral detection** (Socket). DepPulse addresses the orthogonal question engineering teams face when adopting or auditing dependencies: *"Is this dependency actively maintained by more than one person, responsive to issues rather than drowning in unmerged PRs, still under its expected owner, and healthier than its direct alternatives?"*

---

## 5. Local Environment Check & Lightweight Viability

### 5.1 Observed Local Environment (2026-11-25)

- **Python**: `3.12.12`
- **Installed globally**: `httpx 0.28.1`, `requests 2.34.2`, `sqlite3` (stdlib), `pytest 9.2.0`
- **Package manager**: `uv` (`/Users/sunshine/.local/bin/uv`)
- **Not installed globally**: `fastapi`, `uvicorn`
- **Existing RepoPulse conventions**: Single-file interactive HTML prototype ([README.md](file:///Users/sunshine/Desktop/EVERYTHING/api-development/README.md)), domain glossary ([GLOSSARY.md](file:///Users/sunshine/Desktop/EVERYTHING/api-development/GLOSSARY.md)), and ADRs ([0001](file:///Users/sunshine/Desktop/EVERYTHING/api-development/docs/adr/0001-community-heat-as-snapshot.md), [0002](file:///Users/sunshine/Desktop/EVERYTHING/api-development/docs/adr/0002-issue-closure-rate-via-search.md), [0003](file:///Users/sunshine/Desktop/EVERYTHING/api-development/docs/adr/0003-repo-identity-by-id.md)).

### 5.2 Python Backend + SQLite Viability

- **Dependency-free baseline vs `uv`-managed FastAPI**:
  - *Zero-install option*: Stdlib `http.server.ThreadingHTTPServer` + `httpx` + `sqlite3` works immediately with zero extra packages, though manual routing/JSON validation is boilerplate-heavy.
  - *Recommended `uv` option*: Initialize an isolated project environment (`uv add "fastapi[standard]" httpx pytest`), keeping global Python untouched while gaining Pydantic validation, async `httpx.AsyncClient` fan-out (for concurrent `deps.dev`/registry lookups), and built-in `/docs` OpenAPI spec—well-suited for an API Development course deliverable.
- **SQLite (`sqlite3`) Viability**:
  - Single-file persistence (`WAL` mode) handles assignment-scale workloads (dozens to hundreds of dependencies per manifest, thousands of cached rows) with zero external DB server.
  - **Recommended schema split**:
    1. `package_mappings`: `(system, name, version) -> repo_host, repo_full_name, monorepo_dir, relation_provenance, is_deprecated, is_yanked, advisory_ids_json, fetched_at` (TTL ~24h).
    2. `repositories`: primary key **`database_id`** (per ADR-0003), `node_id`, `full_name`, `previous_names_json` (records 301 ownership transfers/renames), `is_archived`, `pushed_at`, `stargazer_count`, `fork_count`, `has_issues_enabled`, `open_issues`, `closed_issues`, `bus_factor_json`, `scorecard_json`, `fetched_at` (TTL ~6–12h).
    3. `manifest_scans`: stores uploaded/submitted dependency snapshots, computed health grades, and risk flags for historical tracking.
- **Recommended MVP Scope (Assignment-Scale)**:
  1. **Inputs**: `POST /api/analyze/manifest` (parse `package.json`, `requirements.txt`, `pyproject.toml`, `go.mod`), `GET /api/packages/compare` (side-by-side comparison of 2–4 alternatives), and `GET /api/repos/{database_id}` (preserving RepoPulse's ID-centric routing).
  2. **Degradation & Quota Transparency**: Retain RepoPulse's quota-status footer/header (`X-RateLimit-*` / GraphQL `rateLimit`) and explicit `Not Assessable` states when a package has no mapped GitHub repo (e.g., `beautifulsoup4`, `golang.org/x/net`) or when `GITHUB_TOKEN` is absent/exhausted (degrading gracefully to `deps.dev` + registry signals + SQLite cached snapshots).
  3. **Verification**: `pytest` unit tests using `httpx.MockTransport` and recorded JSON fixtures covering monorepo deduplication, `301` repo transfer detection, PR-filtered issue closure rate, `application/vnd.npm.install-v1+json` avoidance, and PyPI PEP 753 URL normalization.
