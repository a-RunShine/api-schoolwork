# 工程守卫建设记录

2026-12-01。这份记录对应一次纯粹的基础设施改进：不改产品功能，只补仓库缺的守卫和文档。

## 为什么要做

在给 DepPulse 做界面打磨的过程中，暴露出三个问题：

1. **仓库没有任何自动检查。** `ruff` 和 `pytest` 只写在 README 里，靠人记得跑。`.github/workflows/` 下唯一的文件是 `deppulse-check.example.yml`——那是被检查对象的使用示例，不是 CI。结果是 `tests/test_repo_api.py` 里一条依赖真实时钟的测试挂了几天没人发现。

2. **`AGENTS.md` 是错的。** 仓库根目录那份是 72 行「Imagine — Visual Creation Suite」绘图工具说明，来自课程基线误提交。全文搜 `fastapi`、`pytest`、`ruff`、`deppulse`、`python` 命中 0 次。每个进入仓库的 agent 都要白读 6.7 KB 无关内容，还会被误导以为这是设计类项目。

3. **前端文案测试把界面冻死了。** `test_web_and_cli.py` 有 41 处 `assert "..." in html`，直接断言 HTML 源码出现某个中文字符串。改设计系统时被迫改了 6 个测试。

## 做了什么

### CI 接入

新增 `.github/workflows/ci.yml`，两个 job：

- `checks`：`uv run ruff check src tests` + `uv run pytest -q`
- `layout-stability`：种子库 → 起服务 → 无头 Chrome 跑坐标检查

关键设计：Chrome 不存在时 **job 失败**而不是跳过。早期版本用 `if: needs.checks.outputs.chrome == 'true'` 跳过，但 GitHub 上 skipped 也计入成功，分支保护看到的是绿色——恰好是注释想避免的那种假绿。

### 布局稳定性脚本

`scripts/check_layout_stability.mjs` 从「连固定端口、需手动起服务」改成自包含：

```sh
node scripts/check_layout_stability.mjs --serve
```

- `--serve`：自己 spawn uvicorn，用系统分配的空闲端口，轮询 `/api/health` 就绪
- `--seed-db`：只生成带固定 5 条历史的数据库然后退出（CI 用）
- `--db`：指定数据库
- 退出码：0 通过 / 1 坐标漂移 / 2 环境问题

**一个实测发现**：历史扫描面板的高度取决于记录条数。用本机真实数据库跑会因历史数据多少而在 5 个控件上报 35px 漂移——这不是布局不稳定，是测试数据不稳定。所以 `--serve` 默认用临时库并预置固定记录。

### AGENTS.md 重写

72 行 → 12 行。内容只剩项目定位、6 条导航指针、1 条凭证说明。每条指针都写明「文件是什么 + 什么时候读」。

删掉的内容里没有一个字属于 DepPulse。

### 设计系统文档

新增 `docs/DESIGN.md`，140 行 7 章：浅色 token、深色 token、硬约束、色彩配比、动效、布局稳定性契约、验证方法。

所有色值从 `index.html` 实际取值抄录，不是重新设计。核对结果：53 个色值，53 命中，0 差异。

### 测试强度重构

把锁措辞的断言换成结构契约断言，但**不是简单删除**：

- 保留：接口路径、凭证泄漏检测、`node --check`、示例格式名、预设包名
- 替换：Tab/面板的文案 → `id="tab-scan"` 等结构 id
- 强化：`itemScore` 的分支顺序断言（`unsupported < unmapped`）

**第一次改错了**：把术语断言也删了，导致界面改成全英文 CI 仍是绿的。代码评审用 A/B 变异实测发现了这个问题。修法是补两个测试：`test_index_uses_glossary_terminology`（12 个界面必现的规范术语）和 `test_index_keeps_chinese_ui_language`（中文字符数下限）。

### 凭证说明

新增 `docs/SECURITY.md`，写清服务端从 `GITHUB_TOKEN` 读取、前端只拿 `token_configured` 布尔、无令牌时的降级表现、令牌不得落盘。

## 验证结果

```
本地：  ruff All checks passed
        pytest 223 passed
        node --check OK
        --serve 实测 PASS

GitHub Actions（真实 runner）：
        ✓ Lint and test      14s
          Ruff:  All checks passed!
          Pytest: 223 passed in 2.80s
        ✓ Layout stability   32s
          Chrome: Google Chrome 158.0.8127.36
          PASS: 受测控件在所有状态下坐标一致（容差 0px）
```

## 代码评审发现的两个阻断

独立评审用变异测试和 CDP 实测，抓到两个我漏掉的问题：

**1. 深色卡片阴影：文档与实现相反**

DESIGN.md 写「深色卡片一律无阴影」，实测是有的：

```
dark: .card → rgba(0, 0, 0, 0.24) 0px 1px 3px
```

原因：`index.html:93` 的 `box-shadow: none` 和 `.card` 自己的规则同优先级，但后者写在 :194，后写的赢。:93 从未生效。

修法：在深色 token 里把 `--shadow-card` 定义成 `none`，删掉那条死规则。不用 `!important`，级联自然干净。修复后实测 `dark: .card → none`。

**2. 测试强度下降**

评审对同一份变异 HTML 分别跑 master 与当前分支的测试：

| 变异 | master | 当前 |
|---|---|---|
| 「清单体检」→「Scan」 | FAIL | 23 passed |
| 「个包」→ packages | FAIL | 23 passed |
| 「维护集中度」→ concentration | FAIL | 23 passed |

这就是上面「第一次改错了」的发现。

## 改动统计

```
11 files changed, 1092 insertions(+), 183 deletions(-)

.github/workflows/ci.yml            105 +
AGENTS.md                            80 -（净减 68）
README.md                            10 +-
docs/DESIGN.md                      140 +
docs/SECURITY.md                     28 +
pyproject.toml                        1 +
scripts/check_layout_stability.mjs  606 ++++
src/deppulse/static/index.html       22 +-
tests/test_ci_workflow.py            82 +
tests/test_web_and_cli.py           199 +-
uv.lock                               2 +
```

## 怎么做出来的

用 Orca 派了 5 个 dsh worker：4 个并行做原始任务，1 个只读做代码评审，评审后再派 1 个修复 worker。

四个任务的触碰文件互不重叠（`AGENTS.md` / `.github/`+`scripts/`+`README.md` / `docs/DESIGN.md` / `tests/test_web_and_cli.py`），所以能真正并行。

一个修复 worker 中途被上游网关 400 打断，但改动全落在工作区，由主 agent 接手验证并提交。

## 遗留

- CI 里有 Node 20 deprecation 警告（`actions/checkout@v4` 等），不影响功能，可升到 `@v5`
- `build/` 目录里有 17 个课程截图（约 2 MB），是已跟踪的历史产物，未清理
