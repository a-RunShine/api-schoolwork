# DepPulse 导航
Python 3.12 + `FastAPI` + `httpx` + SQLite(WAL)；源码 `src/deppulse/`，测试 `tests/`（`uv run pytest -q`），单页控制台 `src/deppulse/static/index.html`。

- `GLOSSARY.md` — 领域术语（Package / Repository / Unmapped / Not Assessable / 健康分 / 风险标签）；写代码或改文案前读，先对齐词再动手。
- `CODING_STANDARDS.md` — 编码约束与 ADR 边界；改代码前读，按它定分层、命名与异常处理。
- `docs/adr/` — 5 份架构决策，含硬性禁止事项（不得计算 star 增速、不得把 `open_issues_count` 当纯 issue 数、不得用 `full_name` 作缓存键、不得把 deps.dev 的 `scorecard` 当主判据）；动数据获取与评分逻辑前逐条读。
- `docs/DESIGN.md` — 前端设计系统（配色 token、动效、布局稳定性契约）；改 `index.html` 或任何界面时读。
- `docs/wiki/user-preferences.md` — 用户已确认的产品边界；决定要不要做某功能前读。
- `docs/specs/deppulse-mvp.md` — MVP 规格；判断功能是否在范围内前读。
- `docs/CHANGELOG-guardrails.md` — 2026-12 工程守卫建设（CI、设计系统文档、测试重构）的完整记录；追溯某项守卫为何存在时读。

本机已登录 GitHub 账号 `a-RunShine`，要真实上游数据时用 `gh auth token` 取令牌启动服务；令牌不得写入任何文件、不得提交。凭证边界见 `docs/SECURITY.md`。
