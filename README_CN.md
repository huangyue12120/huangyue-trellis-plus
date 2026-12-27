# huangyue trellis plus

## 本地项目接续入口

当前目录是 Trellis Plus 的唯一开发工作区，产品代码与 Git 历史采用公开
`huangyue-trellis-plus` fork。原项目目录与记忆身份保持不变。

后续任务先读取[最终产品目标](.trellis/tasks/12-11-final-vision-redesign/prd.md)、
[体系设计](.trellis/tasks/12-11-final-vision-redesign/design.md)、
[路线图](roadmap.md)和[迁移任务](.trellis/tasks/archive/2026-12/12-12-unify-workspace-migration/prd.md)。
其中的未完成目标和历史证据继续有效，迁移完成不代表产品或发行验收完成。
旧私有历史、原型文件及恢复材料保存在本地排除目录
`.workspace-migration/2026-12-12/`；记忆、研究与日志在公开前仍须单独审查。

基于 Trellis 的完整工程发行版，在 `trellis init` 阶段准备工程流程和项目记忆，
保留 `trellis`、`tl` 命令。上游为 Trellis `0.6.17`，
固定提交 `f089cb3286071199e84118dee86b6d76aab032f1`。
衍生发行代码采用 **AGPL-3.0-only**，保留上游署名与第三方许可。

[English](README.md) · [完整对应源码与构建输入](SOURCE.md) · [来源声明](NOTICE)

## 当前状态

`0.1.1` 是尚未发布的 fork 基线。此前 `0.1.0` 原型只提供
`agent-memory` 命令，不包含完整 `trellis init`。

当前源码已接入 Codex 初始化模板、本地事件账本、显式任务归属、检查点与有限长度
恢复上下文。生成 Hook 配置仍不等于真实宿主已启用、审批或成功送达事件。
Matt skills 的自动流程集成、任务语义整理和项目长期记忆晋升沿各自里程碑验收。
v0.7 源码已加入可选 Herdr MCP adapter，本地 L1/L2 契约与子进程夹具通过；
native transport 仍为实验，真实 Herdr L3 未验证，不代表新增 npm 发行。

## 安装与初始化

以下命令仅适用于完成发行门禁并实际发布后的版本：

```sh
npm install -g @huangyue12120/huangyue-trellis-plus@0.1.1
trellis --version
cd your-project
trellis init --codex -u your-name
```

无需先安装官方 Trellis 再补装记忆插件。两种发行版使用相同的命令名，
切换时请用 `which trellis`（POSIX）或 `where trellis`（Windows）核对来源。

初始化会准备 Trellis 工作流、任务、规范和 Codex 辅助能力，以及：

- `.trellis/scripts/agent_memory/`：项目内记忆运行时。
- `.trellis/project.json`：项目和 worktree 身份。
- `.codex/agent-memory.json`：记忆配置。
- `.codex/hooks/agent-memory.py`：项目相对路径的 Hook 入口。
- `.codex/hooks.json`：Trellis 与记忆处理器。

随后仍需按 Codex 宿主要求启用 Hooks、信任项目、审阅/批准 Hook 并重开会话。
初始记忆支持目标为 Codex + Linux/POSIX；其他平台及 Python 最低版本需单独实测。
完整开发与发行说明见 [English README](README.md)。

## 发行生命周期与恢复

项目内发行状态保存在 `.trellis/.release-state.json`。可用以下命令检查或
控制受管发行版：

```sh
trellis diagnose --json
trellis disable
trellis enable
trellis rollback
```

`diagnose` 报告 CLI/项目版本、发行版身份、更新阶段、备份健康度、模板清单、
平台、受保护路径和 JSONL 记忆可读性。`update --dry-run` 始终只预览不写入；
真实更新会在受管写入前创建 `.trellis/.backup-*` 快照。更新失败会保留
`in_progress` 状态和备份，供安全重试或显式回滚。

`disable` 只抑制受支持的 Trellis 自动 Hook 和启动时更新提示，不会关闭宿主
Hook 系统、用户自定义 Hook 或手动 `trellis mem` 命令。`enable` 恢复项目内
开关；已加载配置的宿主会话需要重新启动。

`rollback` 优先使用 `--backup` 指定的备份，其次使用状态引用或最近完成的备份。
它会先校验路径和文件指纹，发现用户修改时拒绝覆盖，并保留任务、规范、工作区、
项目身份、记忆和用户配置。冲突会列出待处理路径，不会进行部分恢复。

## 模板来源

默认初始化和 `trellis workflow --list` 使用包内模板，内置工作流为 `native`。
第三方 spec 和工作流必须显式提供来源：

```sh
trellis init --codex --registry gh:your-org/your-templates --template your-spec
trellis init --codex --workflow-source gh:your-org/your-templates --workflow your-workflow
trellis workflow --marketplace gh:your-org/your-templates --list
trellis workflow --marketplace gh:your-org/your-templates --template your-workflow
```

显式选择的 spec registry 会保存到 `.trellis/config.yaml`，供后续更新使用。
远端工作流保存为用户管理的本地副本。使用前请审阅模板来源及其许可。
本 fork 不包含上游 Marketplace 子模块，也不会隐式访问该模板来源。
保留的固定 `docs-site` 子模块属于上游文档，其示例可能描述上游默认行为；
本发行包的行为以本 README 和 CLI 帮助为准。

## 可选 Herdr MCP adapter

H1 提供八个可发现工具：`spawn_agent`、`list_active_agents`、
`send_to_agent`、`get_agent_status`、`get_agent_result`、`checkpoint_task`、
`record_agent_memory` 和 `resume_task`，不会自动注册到宿主。
已测的 Linux/POSIX 本地路径可由 MCP 客户端在项目根目录启动：

```sh
PYTHONPATH=.trellis/scripts python3 -m agent_memory.herdr_mcp \
  --store /absolute/path/to/local-store \
  --scope /absolute/path/to/scope.json \
  --transport disabled
```

scope JSON 文件必须包含 `project_id`、`worktree_id`、`task_id`、
`session_id`、`agent_id`、`run_id`；每次工具调用重复该精确授权作用域。
修改操作另需 `idempotency_key`，冲突重投拒绝，中断后的不确定修改须先核对再重试。
存储与证据保留在项目本地，不应直接公开。

服务使用 MCP `2025-06-18`，stdin/stdout 为逐行 JSON-RPC，诊断仅写 stderr。
默认 `disabled` 不连接 Herdr，仍可本地 checkpoint、记录记忆与恢复。
`fake` 仅为确定性的 L1/L2 测试，并不真正唤起 Agent。
`native` 必须显式指定绝对 `--socket`，校验固定 Herdr `0.9.5` 的版本与 schema，
且只标记 `native-experimental`；真实 Herdr L3、跨平台及生产任务均未验证。

Herdr `done` 仅为观察，不授予验证通过、任务验收、用户批准或记忆晋升。
本地账本、checkpoint 和 recovery 仍为权威，停用 adapter 不会删除这些数据。

## 完整产品目标

自然语言构想 → 澄清真实需求 → 规格 → 版本与任务拆分 → 已授权实施 →
验证 → 审查 → 交付 → 中断后继续。小修改保留短流程。

短期记忆跟随任务，保存问题、答案、约束、建议、执行与验证事实、阻塞和下一步。
长期记忆跟随项目，保存经过审阅批准的跨任务决策、架构选择、约定和重要思考。
普通“继续”、任务完成或 Agent 建议均不构成新的授权或自动晋升。

| 来源 | 参考与扩展方向 |
| --- | --- |
| Trellis | 生命周期、任务权威、规范、平台接入和实施/检查流程 |
| Matt Pocock skills | 全库逐项筛选与适配澄清、规格、任务、TDD、探索、原型、架构和审查方法 |
| claude-mem | Hooks、采集、存储与恢复技术架构 |
| write-notes-like-deepseek | 必选的 DSH docs 记忆格式：问题、决定、真实备选、后果与证据 |
| Herdr | 可选 MCP/plugin 编排层，提供唤起、消息、状态、结果与记忆回流 |

无 Herdr 时，Codex/Trellis、本地账本和显式恢复支撑核心流程。
有 Herdr 时，主 Agent 通过稳定工具接口编排其他 Agent，无需反复读原始文档。
Herdr 的 `done` 不能证明业务测试通过。H1 的源码与模板本地证据不代表真实宿主、
正式发行或其他候选技能已经通过验收。

## 升级、卸载与源码交付

使用 `trellis update --dry-run` 和 `trellis uninstall --dry-run` 审阅计划。
fork 的卸载策略保留任务、规范、工作日志、身份与记忆数据。

每次正式发行均须供应匹配的完整源码、固定子模块源码、lockfile、离线构建输入、
实际发布的 CLI/core tarball、发行清单和 SHA-256 校验文件。
发布过程只上传已验证的 tarball，不重新打包。详见 [SOURCE.md](SOURCE.md)。
