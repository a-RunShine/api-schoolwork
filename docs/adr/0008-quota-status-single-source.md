# 配额状态单一来源：凭证身份与数据降级分开表达

Status: accepted

同一个「没有令牌」条件原先有两种表示：仓库详情里是 `unauthenticated`，清单扫描里却被构造成 `degraded` 并带 `degraded_reason`。`QuotaStatus` 又在 GitHub adapter、service 与 app 三处各自直接构造，`degraded`、`rate_limited` 两个布尔值可以单独被改写成与 `mode` 不一致的组合；消费者只能靠 `degraded || rate_limited` 猜测当前到底是什么状态，测试也分别锁住了互相矛盾的期望。

我们决定新增一个纯 `quota` module，由五个命名构造器产出唯一的 `QuotaStatus`：`authenticated`、`unauthenticated`、`invalid_credential`、`rate_limited`、`unavailable`。模块不做任何 I/O，只把调用方已经拿到的遥测（`limit`、`remaining`、`reset_at`、`buckets`）装进同一个形状。GitHub adapter、service 与 app 不再直接构造 `QuotaStatus`。`QuotaStatus` 的字段名与类型全部保持不变，构造点只是从散落的多处收敛到这一处。

四种模式的状态规则写进模型校验器，互相矛盾的组合在构造时直接报错，而不是留成静默的数据问题：

- `unauthenticated`：`token_configured=false`、`degraded=false`、`rate_limited=false`，不带原因。
- `authenticated`：`token_configured=true`、`degraded=false`、`rate_limited=false`，不带原因。
- `degraded`：`token_configured=true`、`degraded=true`、`rate_limited=false`，原因必填。
- `rate_limited`：`token_configured=true`、`degraded=true`、`rate_limited=true`，原因必填。

`limit`、`remaining`、`reset_at` 仍然可选，且不与模式做交叉约束。这样「凭证身份」和「数据是否降级」是两个独立判断：没令牌只是 `unauthenticated`，本身不是降级；令牌被拒或上游不可用才是 `degraded`；配额耗尽才是 `rate_limited`（同时 `degraded=true`，因为此时数据确实可能不可用）。

缺令牌导致取不到数据时，原因不再塞进配额对象。`unauthenticated` 不携带 `degraded_reason`；service 在把缺失快照转成条目降级时，根据 `mode == "unauthenticated"` 补上缺令牌说明，并记为该条目的 `upstream_unavailable` 降级。扫描级 `degraded` 的规则不变：任意条目 outcome 为 `degraded` 或携带 `degradation`，或者 `quota.degraded` 为真。`unauthenticated` 本身不增加扫描级降级，因此「没令牌 + 新鲜缓存」会是 `quota.mode=unauthenticated` 且 `scan.degraded=false`。

前端只读 `mode`、`quota.degraded` 与 `scan.degraded`：配额指示器读 `quota.degraded`（已经包含配额耗尽）与模式标签，扫描摘要读 `scan.degraded`，条目详情读 outcome。CLI 与 Markdown 导出保留现有配额字段和原始模式。这次没有字段改名、没有新增状态、没有数据迁移；旧扫描记录若与新校验器不兼容，仍按 ADR-0006 的既有行为视为不可读取，不删除、不迁移。

代价是 `QuotaStatus` 的直接构造会变严格：任何新调用点必须选择一个命名构造器，想临时拼一个矛盾组合会在构造时失败。这是有意的——它把「某种组合是否合法」的判断固定在模型层，而不是散落在各处的调用点。
