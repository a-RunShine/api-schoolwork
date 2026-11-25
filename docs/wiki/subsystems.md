# Subsystems & Seams

记录 2026-11-25 确立的 DepPulse MVP 模块划分与测试边界（详情参见规格书与 `CODING_STANDARDS.md`）：

- **2026-11-25**：`Manifest` 解析器（`src/deppulse/manifests.py`）负责无网络纯解析 `package.json`、`requirements.txt`、`pyproject.toml`（PEP 621 / Poetry 基础依赖）与 `go.mod`，输出去重后的规范 `PackageRef` 列表。
- **2026-11-25**：纯评估与风险引擎（`src/deppulse/scoring.py`）保留 RepoPulse 原 4 维健康分与 `null` vs `0` 逻辑，并在给定冻结 `assessed_at` 下计算 `Bus Factor`（剔除 bot 后近 100 次提交窗口内单一作者占比）及 `Risk Flags`。
- **2026-11-25**：包映射客户端与注册表适配层（`src/deppulse/clients/`）通过可注入 `httpx.AsyncClient` 访问 `deps.dev` v3、npm 单版本 JSON、PyPI JSON 与 GitHub GraphQL/REST，支持离线 `httpx.MockTransport` 全链路测试。
- **2026-11-25**：SQLite (`WAL`) 持久化缓存（`src/deppulse/storage.py`）区分 `package_mappings`（TTL 24h）、`repositories`（主键 `database_id`，记录 `previous_names` 追踪 `301` 转移，TTL 6h）与 `manifest_scans`。
- **2026-11-25**：内置替代映射表（`src/deppulse/alternatives.py`）提供高频废弃/老旧包替代候选；API 层与单页控制台（`src/deppulse/app.py` + `src/deppulse/static/`）承载清单体检、多库横向对比与配额透明度展示。
