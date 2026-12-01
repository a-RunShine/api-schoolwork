# 前端设计系统

暖宣白 + 石墨深蓝：克制、理性、留白充足。本文是查表用的实现契约，取值来自 `src/deppulse/static/index.html` 的 `:root` 与 `@media (prefers-color-scheme: dark)`，那两处是实现真相，本文只做记录。

## 1. 浅色 token

| Token | 值 | 用途 |
| --- | --- | --- |
| `--surface-0` | `#F9F9F7` | 页面底色 |
| `--surface-1` | `#F1F0EA` | 次级分区 / 表头 / 底栏 |
| `--surface-2` | `#FFFFFF` | 卡片与表格面 |
| `--surface-3` | `#E5E3DA` | 悬停态 / 进度滑轨 |
| `--text-primary` | `#1C1B18` | 标题 / 关键数字 |
| `--text-body` | `#33312C` | 正文 |
| `--text-secondary` | `#524F47` | 次级文字 / 标签 |
| `--text-muted` | `#737066` | 说明 / 图标 |
| `--text-placeholder` | `#B0ACA0` | 空态占位数字 |
| `--border` | `#E5E3DA` | 卡片与分隔线 |
| `--border-strong` | `#D4D1C7` | 控件边框 / 悬停 |
| `--accent` | `#365573` | 主按钮 / 进度条 |
| `--accent-hover` | `#284159` | 主按钮悬停 |
| `--accent-link` | `#365573` | 链接 / 选中态 |
| `--bg-accent` | `#E3EAF2` | 选中底 / 浅色块 |
| `--border-accent` | `#C3D3E2` | 强调边框 † |
| `--on-accent` | `#FFFFFF` | 主色底上的文字 |
| `--success` | `#2F6F4E` | 状态点 / 语义填充 |
| `--text-success` | `#2A6446` | 成功文字 |
| `--bg-success` | `#E4F2EA` | 成功底 |
| `--border-success` | `#C8E2D5` | 成功边框 |
| `--warning` | `#A6681B` | 状态点 / 语义填充 |
| `--text-warning` | `#8F5A17` | 警告文字 |
| `--bg-warning` | `#F7EFE1` | 警告底 |
| `--border-warning` | `#E8D5B5` | 警告边框 |
| `--danger` | `#B83B3B` | 状态点 / 错误文字 |
| `--text-danger` | `#A33333` | 危险文字 |
| `--bg-danger` | `#F7E5E5` | 危险底 |
| `--border-danger` | `#E8C4C4` | 危险边框 |
| `--info` | `#355F8C` | 信息文字 † |
| `--bg-info` | `#E5EEF7` | 信息底 † |
| `--shadow-card` | `0 1px 3px rgba(28, 27, 24, 0.04)` | 卡片阴影 |
| `--ring` | `0 0 0 3px rgba(54, 85, 115, 0.14)` | 输入框 focus 外环 |

## 2. 深色 token

| Token | 值 | 用途 |
| --- | --- | --- |
| `--surface-0` | `#171614` | 页面底色 |
| `--surface-1` | `#1E1D1A` | 次级分区 / 表头 / 底栏 |
| `--surface-2` | `#24231F` | 卡片与表格面 |
| `--surface-3` | `#2E2C27` | 悬停态 / 进度滑轨 |
| `--text-primary` | `#F1F0EA` | 标题 / 关键数字 |
| `--text-body` | `#D8D5CC` | 正文 |
| `--text-secondary` | `#B5B1A6` | 次级文字 / 标签 |
| `--text-muted` | `#918D82` | 说明 / 图标 |
| `--text-placeholder` | `#66635A` | 空态占位数字 |
| `--border` | `#33312B` | 卡片与分隔线 |
| `--border-strong` | `#45423A` | 控件边框 / 悬停 |
| `--accent` | `#4A7094` | 主按钮 / 进度条 |
| `--accent-hover` | `#5B83AA` | 主按钮悬停 |
| `--accent-link` | `#7BA3C9` | 链接 / 选中态 |
| `--bg-accent` | `#212D3A` | 选中底 / 浅色块 |
| `--border-accent` | `#35485C` | 强调边框 † |
| `--on-accent` | `#FFFFFF` | 主色底上的文字 |
| `--success` | `#6BB88F` | 状态点 / 语义填充 |
| `--text-success` | `#6BB88F` | 成功文字 |
| `--bg-success` | `#1B2B22` | 成功底 |
| `--border-success` | `#2E4A3B` | 成功边框 |
| `--warning` | `#D9A452` | 状态点 / 语义填充 |
| `--text-warning` | `#D9A452` | 警告文字 |
| `--bg-warning` | `#2E2517` | 警告底 |
| `--border-warning` | `#4C3D25` | 警告边框 |
| `--danger` | `#DF7676` | 状态点 / 错误文字 |
| `--text-danger` | `#DF7676` | 危险文字 |
| `--bg-danger` | `#301D1D` | 危险底 |
| `--border-danger` | `#4E2C2C` | 危险边框 |
| `--info` | `#7BA3C9` | 信息文字 † |
| `--bg-info` | `#1E2A36` | 信息底 † |
| `--shadow-card` | `0 1px 3px rgba(0, 0, 0, 0.24)` | 卡片阴影 |
| `--ring` | `0 0 0 3px rgba(123, 163, 201, 0.22)` | 输入框 focus 外环 |

深色块内另有一条 `.card`、`.table-wrap`、`.cmp-scroll`、`.detail.card` 的 `box-shadow: none`，所以 `--shadow-card` 在深色下不生效，卡片一律无阴影。带 † 的令牌目前只有定义、尚未被引用。

## 3. 硬约束（本轮定稿，不许随手改）

- **中性色**：禁止纯黑（`rgb(0, 0, 0)`）；禁止冷灰（蓝灰）充当中性色，中性色一律走暖调。
- **渐变与阴影**：禁止渐变，禁止厚重阴影。浅色卡片阴影只能用 `0 1px 3px rgba(28, 27, 24, 0.04)`；深色卡片一律无阴影，靠明度差和细边框分层。
- **圆角**：只用 6px–12px 两档：控件 `6px`（`--radius`）、卡片 `10px`（`--radius-card`）；分段筛选容器 `8px` 落在同一区间。胶囊按钮的 `999px` 与圆点的 `50%` 属形状语义，不在此限。
- **边框**：浅色卡片 `1px solid #E5E3DA`，深色卡片 `1px solid #33312B`。不要用 `0.5px` 半像素边框。
- **输入框 focus**：边框变主色 + 外环。浅色 `0 0 0 3px rgba(54, 85, 115, 0.14)`，深色 `0 0 0 3px rgba(123, 163, 201, 0.22)`，两者即 `--ring`。

## 4. 色彩配比

约 75% 暖白与白留白，20% 暖灰文字与分区，深蓝点缀控制在 5% 以内。大面积深蓝背景禁止。

- 75%：`--surface-0/1/2` 承担页面、分区与卡片底色。
- 20%：`--text-body`、`--text-secondary`、`--text-muted`、`--border` 等暖灰层级。
- 5%：`--accent` 只出现在主按钮、链接、选中态和进度条上。

## 5. 动效

| 变量 | 值 | 用途 |
| --- | --- | --- |
| `--dur-fast` | `0.14s` | 悬停、边框与颜色过渡 |
| `--dur-base` | `0.22s` | 状态切换、列表淡入 |
| `--dur-slow` | `0.34s` | 详情面板、对比结果入场 |

- 统一缓动 `cubic-bezier(0.22, 0.61, 0.36, 1)`（`--ease-out`）。
- 位移上限 4px：入场只从 `translateY(4px)` 起步，不缩放整个区块，不做弹跳。
- 必须处理 `prefers-reduced-motion`：在 reduce 下把动画与过渡时长压到 `0.01ms`、迭代次数锁 1。

## 6. 布局稳定性契约

- 工具栏（`#toolbar`）从首屏就挂载，不随「有无数据」增删。空状态时筛选与导出按钮置灰，不要隐藏。
- 报错走顶部状态区（`#health`），5 秒自动恢复，不进输入卡内部，否则会撑高卡片、推挤下方内容。
- 底部配额栏（`#statusbar`）固定在视口底部，不随内容高度移动。
- 汇总数字空态显示占位符 `—`，不显示 `0`——`0` 会被读成「扫过了，结果都是 0」。
- 任何新控件都要能被 `scripts/check_layout_stability.mjs` 覆盖，容差 `0px`。

## 7. 怎么验证

```sh
node scripts/check_layout_stability.mjs   # 可用 DP_URL 覆盖默认的 http://127.0.0.1:8765/
```

- 受测控件：脚本 `TARGETS` 里的 16 个，含 `#toolbar`、`#kpis`、`.filters`、`.table-wrap`、`#statusbar`，统一用 `getBoundingClientRect()` 取 x/y。
- 状态：每个视口跑 10 个——empty、error、loading、loaded、selected、filter-risk、history-load、cmp-empty、cmp-loading、cmp-done。
- 视口：桌面 1440×900 与移动 390×844。
- 断言：同一控件在所有状态下的 x/y 极差为 `0`（`TOLERANCE = 0`），任何漂移即 `FAIL` 并以非零码退出。
- 新增控件要同步加进脚本的 `TARGETS`，否则契约覆盖不到它。
