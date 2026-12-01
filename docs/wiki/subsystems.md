# Subsystems & Seams

记录 2026-11-25 确立并落地的 DepPulse MVP 模块划分与测试边界（参见 [deppulse-mvp.md](../specs/deppulse-mvp.md) 与 [CODING_STANDARDS.md](../../CODING_STANDARDS.md)）：

- **2026-11-25（自 `a8090c3` 起至 `4158faf`）**：`Manifest` 解析器（`src/deppulse/manifests.py`）负责无网络纯解析 `package.json`、`requirements.txt`、`pyproject.toml`（PEP 621 / Poetry）与 `go.mod`，输出去重后的规范 `PackageRef` 列表。
- **2026-11-25（自 `a8090c3` 起至 `4158faf`）**：纯评估与风险引擎（`src/deppulse/scoring.py`）与共享时间/改名合并工具（`src/deppulse/utils.py`）保留 RepoPulse 原 4 维健康分与 `null` vs `0` 逻辑，在给定冻结 `assessed_at` 下计算 `Bus Factor`（未采样保持 `None`）及 6 类 `Risk Flags`。
- **2026-11-25（自 `8208bf6` 起至 `4158faf`）**：包映射客户端与 GitHub 增强层（`src/deppulse/clients/mapping.py`、`src/deppulse/clients/github.py`）通过注入式 `httpx.AsyncClient` 访问 `deps.dev` v3（含 pinned 404 默认版本回退）、按需回退 npm 单版本 JSON / PyPI PEP 753 JSON 与 GitHub GraphQL/REST `301` 恢复，支持离线 `httpx.MockTransport` 测试。
- **2026-11-25（自 `e3a6331` 起至 `4158faf`）**：SQLite (`WAL`) 持久化缓存（`src/deppulse/storage.py`）区分 `package_mappings`（TTL 24h）、`repositories`（主键 `database_id`，记录 `previous_names` 追踪 `301` 转移，TTL 6h，兼容旧库 `NOT NULL` 迁移）与 `manifest_scans`。
- **2026-11-25（自 `e0fc65c` 起至 `10f0d70`）**：内置 41 组替代映射表（`src/deppulse/alternatives.py`）、编排服务（`src/deppulse/service.py`）、FastAPI 路由与单页控制台（`src/deppulse/app.py`、`src/deppulse/static/index.html`）、CLI 与 Action 示例（`src/deppulse/cli.py`、`.github/workflows/deppulse-check.example.yml`）完成落地。
