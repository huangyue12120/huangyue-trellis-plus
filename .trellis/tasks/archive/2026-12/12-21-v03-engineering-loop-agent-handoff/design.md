# v0.3 工程闭环与 Agent 接力设计

## Design boundary

首个实现切片放在 `.trellis/scripts/agent_memory/` 的本地 Python 运行时，并通过 `python -m agent_memory` 提供可脚本化入口。它复用 v0.2 的 `MemoryStore`、`EventScope`、`EventEnvelope`、`Checkpoint`、`CodexTrellisAdapter` 和恢复视图；不重写存储协议，也不把 AgentMemory 变成 Trellis 状态的第二权威。

预计变更集中在：

- `contracts.py`：工程阶段、接力和证据的结构化契约；
- `executor.py`：本地受控执行器、状态转移、批准/依赖/作用域校验；
- `adapters.py` 与 `__main__.py`：持久化入口、恢复和 CLI；
- `packages/cli/src/templates/trellis/scripts/agent_memory/`：模板镜像；
- `packages/cli/test/scripts/` 与相关集成测试：E1/E2 和故障矩阵。

如果代码检查发现已有模块能承载某个职责，将优先扩展现有模块而不是引入平行抽象。

## Core model

### Scope and authority

每个执行记录绑定一个完整 `EventScope`：

`project_id + worktree_id + task_id + session_id + agent_id + run_id`

`parent_agent_id` 仅表示接力关系，不覆盖当前 `agent_id`。所有读取都要求精确项目、worktree、task 作用域；无法唯一匹配时返回 `unknown` 和定位缺口。

Trellis 文档仍是计划、批准和任务状态的权威来源。执行器只能引用它们并追加观察。批准记录必须显式带来源、批准范围和时间；“继续”、`done`、测试启动或恢复视图不构成批准。

### State machine

工程执行状态采用保守单向转移：

`planned → approved → claimed → implementing → verifying → reviewed → accepted → delivered`

允许 `blocked`、`unknown` 和 `interrupted` 作为可恢复旁路。以下转移需要证据：

- `planned → approved`：明确批准记录；
- `approved → claimed`：唯一领取且依赖满足；
- `implementing → verifying`：有实现观察/工作区证据；
- `verifying → reviewed`：测试终态和规范审查；
- `reviewed → accepted`：需求验收；
- `accepted → delivered`：交付结果和剩余风险。

任何跳跃、重复完成、逆向覆盖或缺少证据的请求都返回结构化错误，不写成功状态。

### Handoff protocol

接力使用 append-only 记录：

- `handoff.offer`：当前 Agent 给出任务、完成到哪里、缺什么和可执行范围；
- `handoff.claim`：候选 Agent 以 compare-and-set 方式领取；
- `handoff.ack`：领取者确认已读取来源和当前权威文件；
- `handoff.progress`：实现/验证观察；
- `handoff.interrupt`：中断原因、已持久化游标和未完成项；
- `handoff.resume`：新会话核对后消费未完成记录；
- `handoff.complete`：只在满足交付证据时结束。

每条记录有稳定的 `idempotency_key`。重复投递返回原 receipt；同一任务的第二个有效 claim 返回冲突而不覆盖前者。写入竞争使用已有原子追加和 checkpoint 单调游标，恢复消费按事件序列而不是到达顺序。

### Evidence

执行器把观察映射到现有事件 `kind`，payload 中使用受版本约束的 `evidence_type`：

`requirement`, `plan`, `approval`, `implementation`, `verification_started`, `verification_result`, `spec_review`, `acceptance`, `delivery`, `handoff`, `gap`

验证结果只接受 `passed`、`failed`、`unknown`；只有 `passed` 且有命令、范围和终态的记录能满足验证门槛。`unknown`、中断或过期文档进入缺口集合。

恢复输出包含：

- 当前状态和有效领取者；
- 已确认约束和批准范围；
- 最近实现/验证/审查/交付证据；
- 未消费 handoff 记录；
- 缺口、冲突和第一个允许动作。

## E1/E2 harness

测试夹具建立两个独立临时项目和 worktree，使用受控 Python worker 写入事件。worker 支持：

- 延迟写入、重复提交、随机乱序；
- 在验证启动后退出；
- 重启后从 checkpoint 继续；
- 竞争 claim；
- 交换两个任务的接手顺序。

E1 夹具生成最小个人支出 CLI，验证新增、列表、月份汇总和 CSV 导出计划；中断点固定在“B 已修改工作区、验证刚启动”。E2 夹具只修改空账本提示并执行项目已有的针对性测试。

夹具输出 JSON 证据包，包含命令、环境、事件/语义游标、任务状态、workspace diff 摘要、测试终态和缺口。证据包只用于本地验收，不进入产品长期记忆。

## Compatibility and rollback

- 现有 v0.2 CLI 命令和事件 schema 保持兼容；新增字段有默认值，旧事件仍能恢复。
- 模板运行时与源运行时必须通过 `scripts/runtime-build.mjs` 同步检查。
- 新执行器仅在显式 `executor`/`handoff` 命令或测试夹具中启用，Hook 默认行为不变。
- 若接力协议发现归属或状态问题，回滚点是删除新增派生证据与新 CLI 入口；原始 v0.2 事件、checkpoint 和恢复视图不修改。
- 任何无法证明的状态都保留 `unknown`，不通过“修复脚本”改写成成功。
