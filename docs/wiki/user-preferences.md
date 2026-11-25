# User Preferences & Scope Decisions

- **2026-11-25**：用户在比较两个原型（DepPulse 依赖风险治理 vs DevFlow 工程效能）后，确认沿方向 A 将 `RepoPulse` 升级为 `DepPulse`（开源依赖供应链健康度与维护风险治理系统）。
- **2026-11-25**：用户明确要求去掉复杂多档位商业定价与计费锚点体系，只聚焦一个"有人愿意买单"的核心闭环，并强调保持工程体量轻量（"不要太重，毕竟只是一个作业"）。
- **2026-11-25**：在查看 `docs/research/2026-11-25-deppulse-feasibility.md` 关于完整 GitHub App 运维成本的对比后，用户将鉴权边界调整为：服务端环境变量托管 `GITHUB_TOKEN`（令牌不进入前端）+ 可选轻量 GitHub Action 调用示例，免去公网 Webhook 隧道与私钥签名。
- **2026-11-25**：用户确认首期主工作流为「依赖清单体检（`package.json` / `requirements.txt` / `go.mod`）+ 多库横向对比 + 替代库推荐台（内置 30–50 组高频映射表，未知包诚实提示并引导横向对比）」。
- **2026-11-25**：用户确认保留原有 RepoPulse 4 维 0–100 健康分公式与 `null`/`0` 语义不变，将 `Bus Factor = 1`、`deprecated`/`yanked`、`301` 所有权转移与长期停更作为独立 `Risk Flags` 叠加展示。
- **2026-11-25**：用户确认先整理 `.gitignore` 将课程基线固化为 `bea0a01`（tag `v0-coursework`），新工程使用根目录 `pyproject.toml` + `src/deppulse/` + `tests/`，运行栈采用 `uv` + `FastAPI` + `httpx` + `SQLite (WAL)` + 单页 Web 控制台。
