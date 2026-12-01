# API Pitfalls & Empirical Boundaries

所有条目均引自既有实测证据与决策记录，不重复粘贴抓包正文：

- **2026-11-01（`bea0a01`）**：GitHub `open_issues_count` 统计 open issue 加 open PR，直接用于计算关闭率会导致活跃项目被严重误判，见 [ADR-0002](../adr/0002-issue-closure-rate-via-search.md)。
- **2026-11-01（`bea0a01`）**：`stargazers` 带星标时间戳头在大仓库返回 `404`；`updated_at` 会被非代码元数据操作刷新；`full_name` 在转移后返回 `301` 到数字 `repositories/{id}`，见 [ADR-0001](../adr/0001-community-heat-as-snapshot.md) 与 [ADR-0003](../adr/0003-repo-identity-by-id.md)。
- **2026-11-25**：实测证实 `deps.dev` v3 `GetProject` 的 `scorecard.date` 滞后约 92 天且 `openIssuesCount` 仍混入 PR；`:dependencies` 不支持 Go；非 GitHub/GitLab/Bitbucket 的 Go 模块映射为空。来源：[2026-11-25-deppulse-feasibility.md](../research/2026-11-25-deppulse-feasibility.md) 第 1.1 节与 [ADR-0005](../adr/0005-deps-dev-plus-versioned-registry-mapping.md)。
- **2026-11-25**：实测证实 npm 注册表使用 `Accept: application/vnd.npm.install-v1+json` 会彻底省去 `repository` 字段，必须调 `GET /{pkg}/{version}`（2.5–5.2 KB）。来源：[2026-11-25-deppulse-feasibility.md](../research/2026-11-25-deppulse-feasibility.md) 第 1.2 节与 [ADR-0005](../adr/0005-deps-dev-plus-versioned-registry-mapping.md)。
- **2026-11-25**：按 GraphQL SDL 与官方文档核实，GitHub GraphQL 无匿名访问模式且 `repository(owner, name)` 不接受数字 `databaseId`，单批查询应控制在 10–15 个仓库以避免 10 秒超时与节点/CPU 限制。来源：[2026-11-25-deppulse-feasibility.md](../research/2026-11-25-deppulse-feasibility.md) 第 2 节与 [ADR-0004](../adr/0004-graphql-batch-enrichment-with-rest-301-fallback.md)。
