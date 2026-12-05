# 文档索引

工程文档按用途分组。改代码前应先读 `AGENTS.md`（导航指针），本文件是 docs 内部的目录。

## 设计与规范

- [DESIGN.md](DESIGN.md) — 前端设计系统。配色 token（浅色 + 深色）、硬约束、动效规则、布局稳定性契约。改界面时读。
- [SECURITY.md](SECURITY.md) — 凭证边界。令牌怎么流转、前端能拿到什么、无令牌时的降级表现。

## 架构决策

`adr/` — 8 份 ADR，每条记录一个不可回退的判断：

- [0001](adr/0001-community-heat-as-snapshot.md) — 社区热度按快照算，不计算 star 增速
- [0002](adr/0002-issue-closure-rate-via-search.md) — 用搜索接口统计 issue 关闭率，不用 `open_issues_count`
- [0003](adr/0003-repo-identity-by-id.md) — 仓库以数字 `database_id` 为稳定标识，不用 `full_name`
- [0004](adr/0004-graphql-batch-enrichment-with-rest-301-fallback.md) — GraphQL 批量取数，REST 兜底 301 重定向
- [0005](adr/0005-deps-dev-plus-versioned-registry-mapping.md) — 版本化注册表映射，不以 deps.dev scorecard 为主判据
- [0006](adr/0006-assessment-outcome-as-single-result.md) — 评估结果收敛为单一 `AssessmentOutcome`，风险标签移出 `HealthVerdict`
- [0007](adr/0007-refresh-policy-as-single-pipeline-input.md) — 刷新策略作为流水线单一输入，先取新数据、失败回退缓存快照
- [0008](adr/0008-quota-status-single-source.md) — 配额状态单一来源，凭证身份与数据降级分开表达

## 规格与研究

- [specs/deppulse-mvp.md](specs/deppulse-mvp.md) — MVP 规格。判断功能是否在范围内时读。
- [research/2026-11-25-deppulse-feasibility.md](research/2026-11-25-deppulse-feasibility.md) — 可行性研究，含 GitHub App 运维成本对比。

## 答辩材料

- [defense/答辩稿-DepPulse.md](defense/答辩稿-DepPulse.md) — 12 分钟答辩逐字稿（清单级 `DepPulse` 版）。
- [defense/问答备答.md](defense/问答备答.md) — 现场问答备答，按「事实 → 取舍 → 边界」组织。

## 变更记录

- [CHANGELOG-guardrails.md](CHANGELOG-guardrails.md) — 2026-12 工程守卫建设：CI、设计系统文档、测试重构的完整记录，以及代码评审抓到的两个阻断缺陷。

## 跨会话记忆

`wiki/` — 记录已核验的决策、偏好与接口边界：

- [wiki/index.md](wiki/index.md) — 索引
- [wiki/user-preferences.md](wiki/user-preferences.md) — 用户确认过的产品边界
- [wiki/decisions-log.md](wiki/decisions-log.md) — 按日期的决策演进
- [wiki/subsystems.md](wiki/subsystems.md) — 各子系统职责与测试接缝
- [wiki/api-pitfalls.md](wiki/api-pitfalls.md) — 上游接口的实测陷阱
