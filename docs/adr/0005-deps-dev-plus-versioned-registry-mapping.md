# 包映射采用 deps.dev v3 与版本级注册表回退，丢弃其滞后 Scorecard 与混 PR 计数

Status: accepted

依赖清单只包含包生态、包名与版本，不包含 GitHub 仓库地址。我们决定先通过免鉴权且允许缓存的 `deps.dev` API v3（`GetVersion`）映射 `relatedProjects`、提取 `isDeprecated`（含 PyPI yanked 状态）与直接 OSV 公告数，并在映射缺失或需 monorepo 子目录提示时回退到版本级官方注册表接口（`GET https://registry.npmjs.org/{pkg}/{version}` 与 `GET https://pypi.org/pypi/{pkg}/{version}/json`，按 PEP 753 规范化 `project_urls`）。所有映射出来的仓库必须按规范化 `(host, owner/repo)` 及 GitHub 数字 `databaseId` 去重，避免 monorepo 多包重复打爆上游配额。

两项实测陷阱约束了具体调用方式（参见 `docs/research/2026-11-25-deppulse-feasibility.md`）：
1. 禁止在 npm 回退请求中携带 `Accept: application/vnd.npm.install-v1+json` 轻量头——2026-11-25 实测该头虽然缩小包体但会完全移除 `repository` 字段，必须使用体积仅 2.5–5.2 KB 的单版本端点 `/{pkg}/{version}`。
2. 禁止直接使用 `deps.dev` `GetProject` 返回的 `scorecard`（2026-11-25 实测滞后约 92 天）和 `openIssuesCount`（同样混入了合并请求且无 `closedIssuesCount`）；仓库健康指标必须以 GitHub 实时 GraphQL 快照为准。

备选方案是只用 `deps.dev` 而不回退官方注册表（会导致大量 Go/非标准项目或 monorepo 子路径缺失），或全量拉取 npm 完整 packument JSON（单包可达数百 KB 至数 MB，内存与带宽开销过大）。
