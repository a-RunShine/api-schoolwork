# 放弃 star 增速指标，社区热度只做存量快照

GitHub REST API 的 `GET /repos/{owner}/{repo}/stargazers` 在带上 `Accept: application/vnd.github.star+json` 时本应返回每个 star 的 `starred_at`，但实测该行为不稳定：`a-RunShine/sunshine-skills`（1 star）返回 200，`microsoft/vscode`（19.4 万 star）与 `torvalds/linux`（25.4 万 star）返回 404，`facebook/react` 返回 301。

因此"star 增速"这个指标无法对任意仓库稳定计算。我们决定把"社区热度"定义为 star 与 fork 的**存量快照**，并在设计文档中单列一节说明此能力边界，而不是用翻页估算速率——对几十万 star 的仓库逐页取时间戳实际上不可行。

考虑的替代方案：按同语言仓库的 star 百分位做相对热度（保留为可选增强，不作为默认指标）。代价是产品失去"增长趋势"这一维度，收益是不存在一个"对大小仓库表现为随机失败"的指标。
