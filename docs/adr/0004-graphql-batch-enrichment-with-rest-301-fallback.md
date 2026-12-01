# 用 GitHub GraphQL 批量取数替代 Search API，保留 REST 301 回退

Status: accepted (supersedes REST `/search/issues` transport of ADR-0002 for DepPulse batch enrichment; preserves ADR-0002's rule of excluding pull requests from issue closure rate)

RepoPulse 在 [ADR-0002](0002-issue-closure-rate-via-search.md) 中通过两次 REST `/search/issues` 请求规避了 `open_issues_count` 混入 PR 的问题，但搜索配额只有 30 次/分钟，扫描一份含 60 个依赖的清单需要 120 次搜索请求（至少等待 4 分钟以上），无法支撑批量清单体检。

我们决定将仓库取数主通道切换为 GitHub GraphQL API v4（`POST https://api.github.com/graphql`）：按每批 10–15 个去重仓库使用查询别名，一次请求内取回基础字段、`isArchived`、`pushedAt`、`issues(states: OPEN/CLOSED).totalCount`、近 4 周提交计数（`history(since: ...)`）以及近 100 次提交作者列表（用于计算 Bus Factor），仅消耗 5,000 点/小时的核心点配额而不占用 Search API 配额。

同时必须保留 REST 回退路径并同时持久化数字 `databaseId` 与 GraphQL 全局 `id`：GraphQL 的 `repository(owner, name)` 不接受数字 `databaseId` 且在仓库改名时存在返回 `NOT_FOUND` 的已知边界；当 GraphQL 缺失结果或需探测仓库转移时，回退 REST `GET /repos/{owner}/{name}`（禁用自动重定向以显式记录 `301` 所有权转移）或 `GET /repositories/{databaseId}`。

备选方案是继续用 REST `/search/issues` 加全局串行队列限速，但这会让任何冷启动超过 15 个仓库的清单扫描等待数分钟；改用 GraphQL 批量的代价是必须持有服务端 `GITHUB_TOKEN`（GraphQL 不支持匿名模式），这在 DepPulse 的服务端代理架构下成立。
