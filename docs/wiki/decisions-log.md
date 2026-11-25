# Decisions Log

- **2026-11-01 / 2026-11-03（基线固化于 `bea0a01` / `v0-coursework`）**：完成《应用程序接口开发》三次课程实验与 RepoPulse 原型；沉淀领域词汇表 [GLOSSARY.md](../../GLOSSARY.md) 与三项实测决策 [ADR-0001](../adr/0001-community-heat-as-snapshot.md)、[ADR-0002](../adr/0002-issue-closure-rate-via-search.md)、[ADR-0003](../adr/0003-repo-identity-by-id.md)。
- **2026-11-25**：调研子代理完成一手文档与公开端点验证，报告存放在 [2026-11-25-deppulse-feasibility.md](../research/2026-11-25-deppulse-feasibility.md)。
- **2026-11-25**：经多轮设计收敛，完成基线提交 `bea0a01`（tag `v0-coursework`），确立工程约束文件 [CODING_STANDARDS.md](../../CODING_STANDARDS.md) 与 `uv` + `ruff` + `pytest` 门禁。
- **2026-11-25**：对 [GLOSSARY.md](../../GLOSSARY.md) 进行增量更新，新增 `Package`、`Manifest`、`Alternative`、`Risk Flag`、`Bus Factor`、`Unmapped`、`Deprecated` 边界定义，明确包与仓库多对一分离。
- **2026-11-25**：记录 [ADR-0004](../adr/0004-graphql-batch-enrichment-with-rest-301-fallback.md)（用 GitHub GraphQL 批量取数替代 Search API 窄配额，同时保留 REST `301` 与 `databaseId` 回退）与 [ADR-0005](../adr/0005-deps-dev-plus-versioned-registry-mapping.md)（用 `deps.dev` v3 + 版本级注册表回退映射仓库并回避 npm 轻量头与滞后 Scorecard）。
