# 评估结果收敛为单一 AssessmentOutcome，风险标签移出 HealthVerdict

Status: accepted

同一次评估原先散落在多处：`item.status`、`item.verdict`、`item.risk_flags`、`verdict.risk_flags`、`scan.degraded`、`quota.degraded`。API 消费者、CLI、Markdown 导出与 Web 控制台各自解释这些字段，CLI 还要合并两份风险标签；更糟的是陈旧缓存兜底时扫描被标记为降级，而 `quota.degraded` 为 false、也没有任何 `degraded_reason`，运营者拿不到可读的原因。

我们决定新增一个纯 `assessment` module，由它按固定优先级产出唯一的 `AssessmentOutcome`：`status` 只取 `assessed | not_assessable | unmapped | degraded`，`reason` 只用于 `not_assessable`，`verdict` 只在 `assessed` 时存在，`risk_flags` 始终挂在这一层，`degradation` 携带 `code` 与 `message`（`stale_cache | upstream_unavailable | repo_not_found`），人读说明放在 `message`（降级时读 `degradation.message`）。`HealthVerdict` 退回纯评分结果，只保留 `score`、`grade`、`grade_note`、`profile`、`assessed_at`；`evaluate_repo_health` 改为返回内部 `ScoringResult`，二选一携带 verdict 或不可评估原因。`ManifestItemResult` 与 `RepoDetailResponse` 都只携带 outcome，不再留 item 级 status/verdict/flags/error。

风险标签必须挂在 outcome 而不是 verdict 上，原因是它们并不从属于健康分：已弃用、版本撤回等包注册表层面的标签在没有仓库、没有评分时依然成立，无法映射的包也要显示。把标签放在 verdict 上会强迫消费者读一个没有分数的 verdict 形状对象，这正是原先需要两份标签与合并逻辑的根源。

陈旧缓存不再用布尔量表示：resolver 为每个仓库返回带 code 和 message 的降级值，扫描级 `degraded` 由 item outcome 与 quota 共同推导。因上游失败而使用陈旧快照时，item 仍是 `assessed`（分数可用），但 outcome 带 `stale_cache` 降级与原因；没有可用快照时才是 `degraded`。这样扫描状态、配额状态与原因不会再互相矛盾。

代价是一次破坏性的接口变更，没有兼容别名，也没有双写过渡；API、CLI、Markdown 导出、Web 控制台与测试必须在同一个 PR 内一起切换。备选方案是保留旧字段并新增 outcome，但那会让中间状态继续要求消费者合并字段，违背这次收敛的目的。

状态词表同时删除了从未有生产者的 `error`；如果将来确需表达单条意外失败，用 `degraded` 加原因表达。
