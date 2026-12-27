# v0.7 P2 Antigravity CLI memory candidate

## Goal

承接最终目标及 `roadmap.md` 的 P2 初期承诺，让 Antigravity 用户在已有 workflows/skills 基础上，显式绑定六字段作用域、生成任务检查点并跨进程或跨宿主恢复；独立记录资产发现、运行时契约与原生宿主证据，不以文档存在冒充自动 Hook 支持。

## Background

- 工作分支为现有 `v0.7-dev`，基线 `d5d85e5f`。用户于 2026-12-27 明确授权创建任务、规划和开始实施，无需再次询问；不包含提交、推送、标签或发布授权。
- 保留本轮开始前的 Claude settings 改动和其他任务/研究目录，不混入本任务的实现或证据。
- 本机 `agy 1.6.4`，Linux。隔离 headless 合成探测分别确认 `.agents/skills`、现有 `.agent/skills` 及 `.agent/workflows` 的发现；不证明 TUI、ACP、Hook 加载或自动恢复。
- 官方滚动文档的 Hooks 内容未建立与 `1.6.4` 一致的版本固定契约。因此本轮交付独立显式 adapter，Hook 候选仍延期，不能把 P2 全部退出条件标为通过。
- 既有存储、任务投影、检查点和恢复由核心提供；不能另起一套账本或改变 Codex/Claude/Copilot 行为。

## Requirements

### R1 — 独立、显式、可诊断

新增 `agent_memory.antigravity_cli`，仅提供 `install/bind/doctor/manifest/checkpoint/resume`。配置必须显式 opt-in 且只写项目内 `.trellis/agent-memory-antigravity.json`；不安装 Hooks、不改 trust、全局目录、原生会话或其他 adapter 配置。manifest 将手动能力、未验证宿主能力与恢复缺口分开，默认不声称任何版本的 native Hook 已验证。

### R2 — 精确归属与活任务权威

每次运行要求明确绝对 worktree root；会话绑定要求完整的 `project_id/worktree_id/task_id/session_id/agent_id/run_id`、正整数绑定版本、项目内 `.trellis/tasks/` 下直接子任务及真实 `task.json`/`prd.md`。配置、任务和存储不得经 symlink 或路径穿越逃离 worktree。非法、陈旧、任务 ID 不符或冲突绑定必须在打开/写入 MemoryStore 前失败。同一绑定重试幂等；改变 scope、任务路径或 source scope 不得悄然覆盖。

### R3 — 显式恢复及跨宿主来源

`checkpoint` 复用核心 task checkpoint；`resume` 返回有界的 JSON 恢复上下文、source/destination scope 和 machine-readable gaps。不选择 latest/current task/checkpoint。可显式指定完整 source scope 进行交接，但 project/worktree/task 必须相同；保留来源 session/agent/run、adapter/event provenance 和核心 task-memory 投影。缺失检查点、未覆盖 compact/子 Agent/session-end/自动投递等如实报告，不伪造 prompt、批准、验证、验收或长期晋升。

### R4 — 可发现且不侵占共享资产

保留现有 `.agent/workflows`、`.agent/skills`，通过唯一 Antigravity collector 增加独立显式记忆 skill。初始化/更新不得自动安装或启用记忆配置/Hook，也不迁移到共享 `.agents/skills`。skill 使用解释器占位符渲染，描述显式 scope、checkpoint/resume 和来源边界；原生 `agy --continue` 不代替记忆归属。

### R5 — 兼容、回滚和证据

源码/分发模板 Python 字节一致、Python 3.9+、stdlib only。安装/绑定保留未知字段，原子替换带备份；注入替换失败不得损坏旧配置或遗留临时文件。使用独立临时工作区测试，不在开发工作区启用 adapter。证据保留命令、失败、环境、模式和版本，不接触或复制本机凭据。

## Acceptance Criteria

- [ ] AC1 (R1/R5)：source/template 两侧 CLI 契约夹具通过；install/bind 幂等、未知字段及其他宿主资产保留，替换失败旧文件保持完整。
- [ ] AC2 (R2)：六个身份轴、source 三个共享轴、陈旧/冲突/缺字段/布尔 revision/符号链接/路径逃逸/任务 ID 不符负例失败，且 MemoryStore 不变。
- [ ] AC3 (R3)：不同进程 checkpoint/resume 成功；同任务跨宿主交接保留核心任务内容及外宿主 provenance，不混入外 scope；缺检查点和小预算下 gaps 仍可见。
- [ ] AC4 (R4)：真实 configurator 的 init/update collection 包含新 skill 且字节正确、幂等；workflow/skill 自写资产、其他 adapter/trust/Hook 配置不受影响；不默认生成 opt-in 配置。
- [ ] AC5 (R5)：相关旧 adapter/核心、模板/configurator 回归、lint、TS/Python typecheck、build、最低 Python 语法与 twin parity 通过；失败和局限单列。
- [ ] AC6 (R1/R5)：独立审查与完整 graph change analysis 完成；官方/版本/模式/证据矩阵和 roadmap/spec 更新。不把 synthetic native 资产发现或显式上下文消费上升为完整 Hook/TUI/ACP L3 验收。

## Out of Scope

自动捕获、`.agents/hooks.json`、PreInvocation/Stop 响应编码、injectSteps、fork/rewind/强杀的自动恢复保证、平台注册重分类、共享 schema 修改、真实业务收益、TUI/ACP 支持、提交/推送/发布及任务归档。

## Planning Status

需求与边界已收敛，无阻断产品问题；无法版本固定的 Hook 契约延期且不改变本轮显式 MVP。复杂规划产物与 JSONL 在激活前完成。用户的本轮明确预授权取代通常的再次确认流程。
