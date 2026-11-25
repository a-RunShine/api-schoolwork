# 维护响应用 search/issues 精确计数，不用 open_issues_count

`GET /repos/{owner}/{repo}` 返回的 `open_issues_count` 名字有误导性：它统计的是 open 状态的 issue **加上** open 状态的合并请求。实测 `public-apis/public-apis` 该字段为 2509，其中 open issue 仅 63 个、open PR 达 2446 个；`microsoft/vscode` 该字段 22004，其中 issue 18923、PR 3076。

若用它作"未处理问题数"，public-apis 会被判定为"2509 个问题无人处理"（严重不健康），而实际上它的 issue 关闭率是 closed 917 / (open 63 + closed 917) = 93.6%（相当健康）。两种口径给出完全相反的结论。

因此维护响应维度改用 `GET /search/issues` 两次精确计数：`q=repo:{r}+type:issue+state:open` 与 `type:issue+state:closed`，取各自 `total_count` 计算关闭率。代价是每个仓库多 2 次搜索请求，且搜索接口的配额比核心接口低一个数量级，必须在取数层做缓存与预算控制。

这是本项目最容易被后来者"优化"掉的一处：单看代码会认为用 `open_issues_count` 能省两次请求，是不必要的复杂。
