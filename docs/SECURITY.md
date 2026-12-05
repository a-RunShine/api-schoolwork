# 凭证与安全边界

DepPulse 服务端与浏览器之间的凭证边界，一句话：**令牌只活在服务端进程里，浏览器永远拿不到。**

## GitHub 令牌

- 服务端从环境变量 `GITHUB_TOKEN` 读取（也可用启动参数传入，见 `src/deppulse/app.py`）。
- 浏览器只能拿到 `GET /api/quota` 返回的元数据：`token_configured` 布尔值，加上配额数字、`mode`、`degraded_reason`，没有任何令牌内容。
- 页面上的 "GITHUB_TOKEN 只存于服务端" 字样就是这个约定的说明。

## 无令牌时

- 配额状态是 `mode: unauthenticated`，`degraded` 为 `false`：没带凭证是一种身份状态，本身不是降级，也不带 `degraded_reason`（见 ADR-0008）。
- 扫描照常可用，但会跳过 GitHub 取数；取不到数据时健康分为空（`null`，界面显示 `—`），原因记在对应条目的降级信息里（`upstream_unavailable`）。这与 "健康分低" 是两回事。若缓存里已有新鲜快照，扫描可直接完成且 `scan.degraded` 为 `false`。
- 只有令牌被拒或上游不可用才是 `mode: degraded`，配额耗尽才是 `mode: rate_limited`；这两者才带 `degraded_reason`。

## 令牌不得做的事

- 不得写入任何文件（含 `.env`、数据库、日志、测试夹具）。
- 不得提交进仓库，不得出现在文档、CI 配置或截图里。
- 不得进日志：异常信息、请求头、错误堆栈都不得打印令牌。

## 本机怎么取令牌

```bash
export GITHUB_TOKEN=$(gh auth token)   # 见 AGENTS.md
```

令牌只进当前 shell 的环境变量，不落盘。
