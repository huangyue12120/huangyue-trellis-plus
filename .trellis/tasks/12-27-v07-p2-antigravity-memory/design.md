# Antigravity explicit-memory candidate — Design

## Change Boundary

行为差距：已有 Antigravity 提示资产，但没有独立的、显式归属的记忆恢复入口。该能力应落在 adapter/CLI 与现有资产 collector，而非猜测 native Hook 或修改核心存储。

| Files | Responsibility |
| --- | --- |
| `.trellis/scripts/agent_memory/antigravity.py`, `antigravity_cli.py` | 独立配置、绑定、诊断、manifest、checkpoint/resume |
| `packages/cli/src/templates/trellis/scripts/agent_memory/antigravity*.py` | 对应运行时逐字节 twin |
| `packages/cli/src/templates/antigravity/` | 显式记忆 skill 与 template reader |
| `packages/cli/src/configurators/antigravity.ts` | 唯一 init/update collector 添加 skill |
| `packages/cli/test/scripts/agent-memory-antigravity.py` 及对应 Vitest/configurator tests | 正/负例、子进程、隔离、资产与失败注入 |
| `roadmap.md`, host-adapter spec/index, 本任务 artifacts | 维护支持边界与证据 |

不改核心 schema、其他宿主协议、平台 registry/hasHooks。非必要不做公共抽取或重构。

## Architecture / Data Flow

`explicit CLI → validate root/config/binding/live task → MemoryStore → CodexTrellisAdapter task checkpoint/recovery → bounded JSON`

`CodexTrellisAdapter` 在此仅复用已有 Trellis task projection/checkpoint/recovery 机械逻辑，不使用其 native Hook 编码，不把显式命令称为 Codex 事件。

### Config / Install

- `.trellis/agent-memory-antigravity.json`，独立 schema / adapter version，`mode=explicit`，启用状态、绝对 worktree root、项目/worktree 身份、contained store path、恢复预算及 session bindings。
- 安装参数明确提供 project/worktree ID。不能从分支、当前任务、最后会话猜测归属。
- 保留未知字段；替换复用 `install._replace` 的备份/原子性模式。只管理该文件，不写 wrapper、Hook、trust 或用户级配置。
- 非法路径和 managed symlink 均拒绝。存储须在 worktree 内；配置错误不能先创建存储。
- 预算为有上限的正整数；bool 不是合法 integer。

### Binding / Authority

- `bind --session-id ID --scope JSON --task-path PATH [--source-scope JSON]`。
- scope 六字段齐全；scope.session_id 与显式 session ID 一致；project/worktree 与配置一致。
- `binding_revision=1`，正整数。相同 payload 重试不变；任何归属/任务路径/source 变化冲突。
- 任务必须是 `.trellis/tasks/<direct-child>`，不是 archive、当前任务指针或任意目录；验证 regular `task.json` / `prd.md`、任务 ID 和存活状态。每个消费绑定的命令重新验证，不相信持久化绑定的旧验证。
- source scope 与 destination 的 project/worktree/task 三轴相同，source session/agent/run 完整保留。允许 foreign adapter 的明确 checkpoint；不自动选择 latest。

### Checkpoint / Resume

- checkpoint 只调用现有 task checkpoint synchronization，不合成工具成功或用户原话。
- resume 对明确 source（无 source 时即 destination）调用核心 `recovery_view()`；保留其 task-memory 和原始 adapter/event 来源。独立列出 source/destination 以免上下文被误解为 destination 的新事实。
- rendered context 按预算截断；gaps 等机器字段不因截断丢失。需声明显式恢复、非 native 投递；compact/subagent/session-end/自动 capture unknown。
- 缺检查点不创建虚假的通过/批准或“已恢复”声明；返回 gap 和必要的现存 task 权威资料。

### Manifest / Assets

manifest 使用核心 `PlatformManifest`，只用 `verified/configured/unknown`；没有 Hook event。手动配置与 native host 支持独立，不能把本机 `1.6.4` 硬编码成通用验证范围。

资产仍在已探测的 `.agent/workflows` / `.agent/skills`。新 skill 由 `createTemplateReader(import.meta.url)` 读取，按既有占位符 helper 渲染 `{{PYTHON_CMD}}`。collector 同时服务 init/update，禁止仅补一条旁路。

## Pre-edit Impact

本 checkout 已完成实际 GitNexus 重建（18,026 nodes / 36,336 edges / 749 flows）。`collectAntigravityTemplates` upstream impact 为 LOW；直接调用者是 `fromTemplates.configure`，已知九条 configure/template-collection 流。全局 process 枚举截断不代表遗漏流程不存在。FTS extension 404，不影响已成功的 graph traversal。

新增独立模块不需预编辑旧 symbol；若扩大现有函数修改边界，先追加 graph impact。最终执行完整 `detect-changes --scope all`；partial/truncated 不算 clean。

## Compatibility / Rollback

无安装配置时现有用户行为不变。启用为显式 opt-in；无需升级共享存储格式。保留既有 Claude/Copilot/Codex 配置与开发工作区更改。回滚删除或禁用该 adapter 配置即可停止显式 adapter，不删除私有账本；恢复旧配置可使用原子备份。不得通过本任务安装/测试改用户全局 agy 文件。

## Evidence Limits

本机 `agy 1.6.4` Linux headless 的三个独立 sentinel 资产探测通过；固定版本 Hook schema 未建立。官方滚动文档、synthetic native probes、本地 L1/L2、native 上下文消费各自列证。原生会话 continue、TUI、ACP、compact/fork/rewind/强杀保持 unknown。见 `research/host-contract.md`。
