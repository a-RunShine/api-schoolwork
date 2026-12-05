# 应用程序编程接口开发 作业与 DepPulse 系统

- 姓名：何东波
- 学号：202430703090
- 班级：软件工程 2403 班
- 课程：应用程序编程接口开发
- 学期：2026-2027学年 第1学期

## DepPulse（依赖供应链健康度与风险评估系统）

在原有实验三单仓库原型 `RepoPulse` 基础上升级为完整服务端系统（`src/deppulse/`），面向「依赖清单体检」「2–4 候选包横向对比」「高频废弃库替代建议」与可选 CI 卡点：

- **包清单解析（`src/deppulse/manifests.py`）**：支持 `package.json`、`requirements.txt`、`pyproject.toml`（PEP 621 / Poetry）与 `go.mod`，零网络纯解析并去重。
- **包→仓库映射与去重（`src/deppulse/clients/mapping.py`）**：串联 `deps.dev` v3 `GetVersion` 与版本级 npm（`/{pkg}/{version}`，禁用会剥离 `repository` 的 `install-v1` 头）/ PyPI（PEP 753 `project_urls`）回退，按规范化仓库与 `database_id` 去重。
- **GitHub GraphQL v4 批量取数与 301 回退（`src/deppulse/clients/github.py`）**：按每批 12 个仓库用别名一次取回剔除 PR 的 `issues` 计数、近 4 周提交计数、`Bus Factor` 人类作者集中度，遇改名/转移自动回退 REST 探测 `301` 并记录 `previous_names`；无凭证时状态为 `unauthenticated`，配额耗尽时为 `rate_limited`，均由纯 `quota` module 的命名构造器统一产出（详见 ADR-0008）。
- **确定性评分与单一评估结果（`src/deppulse/scoring.py`、`src/deppulse/assessment.py`）**：完整保留 RepoPulse 4 维 0–100 模型与 `null` vs `0` 语义；纯 `assessment` module 统一产出 `AssessmentOutcome`，独立叠加 `archived`、`deprecated`、`yanked`、`bus_factor_1`、`ownership_transfer`、`stale_180d` 六类预警标签，并将非 GitHub 托管库区分为 `not_assessable / unsupported_host` 而非 `unmapped`。
- **服务端持久化与入口（`src/deppulse/storage.py`、`src/deppulse/app.py`、`src/deppulse/cli.py`）**：`FastAPI + SQLite (WAL)` 缓存与历史审计导出（JSON/Markdown），单页 Web 控制台位于 `GET /`，并提供 `deppulse` CLI 与 `.github/workflows/deppulse-check.example.yml`。
- **刷新策略（`src/deppulse/service.py`、`src/deppulse/app.py`）**：`use_cache` 是评估流水线的单一输入，同时作用于包映射与仓库快照两层。`use_cache=false` 表示先绕过缓存向上游取数；仓库取数失败时回退缓存快照，item 仍为 `assessed` 并标 `stale_cache` 降级，映射取不到则保持 `unmapped`。横向对比接口同样接受可选的 `use_cache` 查询参数（默认 `true`），默认 TTL 行为与仓库详情的 `refresh` 不变。详见 ADR-0007。

### 快速运行与测试

```bash
uv sync
export GITHUB_TOKEN=$(gh auth token)   # 可选；未设置时以 unauthenticated 模式运行，取不到数据才降级，令牌不进前端
uv run uvicorn deppulse.app:app --reload
```

打开 `http://127.0.0.1:8000` 使用控制台（`http://127.0.0.1:8000/docs` 为 OpenAPI 文档），或通过 CLI 扫描清单：

```bash
uv run deppulse path/to/package.json --api-url http://127.0.0.1:8000 --fail-on archived,deprecated,yanked,bus_factor_1
```

**离线：静态检查与单测**（全部通过 `httpx.MockTransport` 与临时 SQLite 运行，不访问外网）：

```bash
uv run ruff check src tests
uv run pytest
```

**界面布局回归：**

```bash
node scripts/check_layout_stability.mjs --serve
```

需要本机 Chrome 与 Node 22。这条会自己起服务、用临时库，再访问真实上游取数（deps.dev / npm / PyPI），所以不是离线测试：网络不通时可能拿不到结果。它用无头 Chrome 把控制台走一遍，检查 16 个关键控件在空态、报错、加载、结果、筛选、历史回看与对比等状态下的坐标是否稳定。退出码 0 通过、1 坐标漂移、2 环境问题（没 Chrome、服务起不来等）。不加 `--serve` 时连接 `DP_URL`，默认 `http://127.0.0.1:8765/`。

### 工程与历史课程目录说明

- `src/deppulse/`、`tests/`、`pyproject.toml`、`CODING_STANDARDS.md`：DepPulse 工程代码、标准与单测。
- `docs/specs/deppulse-mvp.md`、`docs/adr/`、`docs/research/`、`docs/wiki/`、`GLOSSARY.md`：规格书、架构决策记录（ADR-0001..0007）、可行性调研、Wiki 与领域词汇表。
- `build/` 与 `提交/`：课程基线（Git tag `v0-coursework`）的三次实验抓包数据、报告生成源码与提交压缩包。

---

## 课程三次实验记录（基线回顾）

| 实验 | 要求 | 我做的 |
|---|---|---|
| 第一次 | 选取任意 API 发送请求，含 request 与 response，至少 5 个参数 | 用 GitHub 搜索接口，5 个查询参数，抓取真实请求与响应报文 |
| 第二次 | 同上，但要求包含 token | 同一套 API 加入访问令牌，做了无凭证 401 与有凭证 200 的对照，并实测配额差异 |
| 第三次 | 将选用的 API 融入一个完整的设计 | 设计 RepoPulse 仓库健康度评估系统，含架构、指标取舍、边界状态、接口与安全设计 |

选用的 API 是 **GitHub REST API v3**（`https://api.github.com`）。

三次实验是同一条线：先学会发一个请求并读懂它，再学会带着身份发请求，最后把一组请求组织成一个能回答问题的系统。

## 目录结构

```
.
├── README.md                 本文件
├── GLOSSARY.md               领域术语表（实验三产出）
├── docs/adr/                 架构决策记录（实验三产出）
├── data/                     真实抓取记录，报告中的每张插图都来自这里
├── src/                      抓取、插图渲染、原型与文档生成的源码
├── RepoPulse原型.html       实验三的可运行界面原型
├── shots/                    报告插图
└── 报告/                     三份实验报告的 docx 与 pdf
```

## 报告文件

每份报告都有两个封面版本，正文完全一致，按需选用：

- `第N次实验_何东波_202430703090.docx` / `.pdf` — 学校模板封面（华文行楷校名 + 标准信息栏）
- `第N次实验_何东波_202430703090_现代封面.docx` / `.pdf` — 现代风封面（黑体标题层级 + 英文副标题）

## 关于 HTML 原型

`RepoPulse原型.html` 是实验三的界面原型，**单文件、双击即可用**，不需要装任何东西。

- 优先实时调用 GitHub 公开接口（无需令牌，公开数据可读）
- 每次评估前先探一次 `/rate_limit`（该端点不计配额）：余量为 0 就直接走快照，不再白花 4 个核心配额
- 接口不可用时自动回退到内嵌的真实快照，页面上会标出"离线快照"、抓取时间和降级原因
- 页脚常驻一行配额状态（`匿名配额 N / 60，HH:MM 重置`），一眼能看出是限流还是别的问题
- **双模式**：顶部可切换「匿名模式」和「带令牌模式」，切换后配额栏会显示真实的
  `X-RateLimit-*` 数字（匿名 60/小时，带令牌 5000/小时），这是实验一与实验二的直接对照
- 内置 5 个示例仓库，覆盖正常 / 已归档 / 无 issue / 个人小仓四种形态
- 也支持直接用 `?repo=owner/name` 打开指定仓库

带令牌模式填入你的令牌后，配额栏会显示「已认证」与 5000/小时；令牌填错则显示
「令牌无效 / Bad credentials」，并说明当前实际按匿名配额计算。

有一点需要说明：原型里没有、也不会出现访问令牌。这不是省略，而是设计本身的要求——
正式版本中令牌由服务端代理注入，浏览器侧永远拿不到（见报告 9.1 节）。

**关于 403**：匿名调用 GitHub 的配额是 60 次/小时，按出口 IP 计。用尽后核心接口一律返回
`403`，响应体是 `API rate limit exceeded for <你的出口 IP>`——这不是权限问题，也不是仓库
不存在。页面的配额行会给出重置时间。另外搜索接口走的是另一套配额（10 次/分钟），
所以限流时常见"核心接口 403、搜索接口 200"，两条同时 403 才该怀疑权限。

## 常见报错

**`Bad credentials`** — 令牌变量是空的。curl 实际发出的是 `Authorization: Bearer `（后面什么都没有），
GitHub 认为凭证格式不对。

```bash
echo "[$GITHUB_TOKEN]"          # 输出 [] 就是没设置
export GITHUB_TOKEN=$(gh auth token)
```

**`Requires authentication`** — 请求里压根没有 Authorization 头。两者都是 401，但原因不同：
前者是"凭证是坏的"，后者是"没给凭证"。

## 关于数据真实性

报告里的请求报文与响应报文不是手写的，而是用 Python 的 `socket` 与 `ssl` 模块直接和 `api.github.com:443`
建立 TLS 连接，把实际收发的字节流记录下来，再渲染成插图。想自己复核可以跑：

```bash
cd src
python3 capture.py      # 重新抓取，写入 data/
python3 shots.py        # 把抓到的报文渲染成插图
python3 diagrams.py     # 渲染实验三的架构图
python3 fetch_demo.py   # 重新抓原型的演示数据
python3 proto.py        # 重新生成 RepoPulse原型.html
python3 proto_shots.py  # 重拍报告里的原型插图（要求配额可用，否则会拒绝）
```

抓取需要本机已登录 `gh` CLI（作为访问令牌来源）。所有数据都带抓取时间戳，见 `data/*.json` 的 `sent_at` 字段。

## 关于令牌

**交付物中不含任何真实令牌。**

报告与截图中的令牌统一显示为 `gho_************************iDdR`，只保留前缀与末 4 位，
符合作业中"若包含关键信息，只需保留最后 4 位"的要求。

`src/capture.py` 通过 `gh auth token` 在运行时读取令牌，不写盘；生成的 JSON 里已经过脱敏处理。

## 复现环境

- macOS 26（Apple Silicon）
- Python 3.12（`python-docx`、`Pillow`）
- curl 8.7.1、jq 1.7
- Google Chrome 155（用于把 HTML 渲染成 PDF 与插图）

## 一点说明

实验三里有三处结论与最初的设想相反，都是在真实数据上试出来之后改的，已经写成 ADR：

1. `open_issues_count` 统计的是 issue **加上**合并请求。`public-apis/public-apis` 该字段为 2509，
   实际 open issue 只有 63 个（其余 2446 个是 PR）。按字面理解会把一个 issue 关闭率 93.6% 的健康仓库判成重病。
2. star 的**增速**做不出来。`stargazers` 接口在带 `Accept: application/vnd.github.star+json` 时，
   小仓库返回 200，但 `microsoft/vscode`、`torvalds/linux` 一律 404。所以社区热度只做存量快照。
3. `updated_at` 不等于"代码更新"，它会被 star、改描述等元数据操作刷新。新鲜度必须基于 `pushed_at`。

这三条决定了实验三里健康分模型的形态，详见 `docs/adr/`。
