# AgentMemory v0.3 完整工程闭环与多 Agent 接力

## Goal

在 v0.2 任务短期记忆与恢复能力之上，交付一个可在本地受控验证的 v0.3 工程闭环：单 Agent 能从已确认的目标形成可执行任务、记录授权和验证证据并完成交付；随后两个受控执行器能在相似任务之间安全交接，保留准确的项目、worktree、任务、会话和 Agent 归属。

用户价值是中断、重启或换执行者后仍能依据 Trellis 权威产物和持久化证据继续工作，不把建议、观察或未完成验证误报为批准、通过或完成。

## Background and confirmed constraints

- `roadmap.md` 将 v0.3 定义为“工程闭环与多 Agent 接力”，退出证据是 R11 E1/E2、小型可丢弃仓、受控并发、乱序、重投、写入竞争、中断和重启补消费。
- v0.2 已提供 append-only 事件账本、六字段 `EventScope`、`Checkpoint`、幂等 receipt、Trellis task snapshot、语义重放、恢复视图和 `parent_agent_id`。
- 当前代码没有完整的本地 Agent 执行器或 handoff API；本任务先补本地、可替换、可故障注入的执行边界，不声称支持任何未完成宿主专项。
- Trellis 任务、`prd.md`、`design.md`、`implement.md`、测试输出和交付记录继续作为权威产物；AgentMemory 只保存带来源的观察、事实、候选和恢复证据。
- 不要求真实业务工程、真实 Codex 子 Agent、Herdr/MCP、跨平台 adapter、长期记忆晋升或验证复用；这些属于路线图后续范围。

## Requirements

### R1. 单 Agent 工程闭环

提供一个本地执行器边界，能够接受结构化的工程阶段输入，在同一项目/worktree/任务作用域内依次记录：

1. 目标与约束；
2. 计划、依赖和可并行项；
3. 用户批准及批准范围；
4. 实现观察和工作区变更；
5. 验证启动、终态和未知/缺口；
6. 规范审查、需求验收和交付结果。

执行器必须拒绝缺少批准或前置依赖的推进，并把未知验证保持为 `unknown`。

### R2. 任务接力与归属

提供显式 handoff、claim、acknowledge、complete 和 resume 记录。每条接力记录保留原始 Agent、父 Agent、接手 Agent、任务和来源事件；同一任务只能有一个有效领取者，冲突和归属不明保持待核实。

恢复时先核对当前 Trellis 任务和工作区，再消费同作用域的未消费记录。恢复不能把另一项目、worktree 或同名任务的内容带入当前上下文。

### R3. 可靠性与幂等

在受控执行器中验证乱序到达、重复投递、进程中断、重启补消费、两个执行器交错写入和同一任务的领取竞争。持久化写入必须幂等；重复事件不能制造第二次批准、完成或交付。

### R4. E1/E2 证据夹具

提供可丢弃小仓夹具和可重放脚本，覆盖 R11 E1 的个人支出 CLI 主路径与三种恢复变体，以及 E2 的“暂无支出记录”简单文案修改。夹具必须保留计划批准、实现、测试、规范审查、需求验收、交付和剩余风险证据。

### R5. 不越权推进

建议、观察、`done`、测试启动和子 Agent 状态不能单独变成用户批准、验证通过、任务完成或版本验收。缺少关键证据时输出可读缺口并停止推进。

## Acceptance Criteria

- [x] AC1：单 Agent 本地执行器能在临时小仓中记录并恢复 R1 的六类工程证据，输出与 Trellis 任务和工作区一致的下一步。
- [x] AC2：未批准计划、缺少依赖、测试只有启动没有终态、或工作区/计划发生变化时，状态保持待核实并阻止越权推进。
- [x] AC3：E1 主路径通过：从个人支出 CLI 需求生成 v1.0 目标、首个可交付任务和依赖/并行关系；在实现修改且验证未结束时中断后，仅输入“继续”可恢复并完成交付。
- [x] AC4：E1 三个变体通过：计划/输入变化触发重新核对并收窄范围；同名任务跨项目隔离；计划待审批时“继续”只恢复规划，不开始实现。
- [x] AC5：E2 通过：明确文案修改复用既有约定，不产生重复产品访谈、探索或复杂版本拆分，并保留必要验证和交付证据。
- [x] AC6：两个相似任务、两个临时 worktree、至少两个受控执行器交错写入并交换接手顺序，乱序、重投、写入竞争、中断和重启补消费均可重放；无串任务、假批准、误报通过或错误状态推进。
- [x] AC7：现有 v0.2 存储、恢复、模板同步和 CLI 回归保持通过；新增接口和故障语义有单元/集成测试及可读失败输出。
- [x] AC8：任务证据、测试命令和结果、规范审查、需求验收、风险与未完成项均落盘，可在本地复核；不宣称真实宿主、Herdr 或跨平台支持。

## Acceptance checkpoint · 2026-12-25

本地[验收补齐子任务](../12-25-v03-acceptance-completion/prd.md)已保留真实受控进程重启及原始证据，但后续[独立复核](../12-25-v03-acceptance-completion/research/final-independent-review-2026-12-25.md)在 source/template 均复现 IND-01–IND-04（0/4）：无效依赖/验证/审查证据可推进，以及新进程 resume 同键重试失败。此前全部通过结论撤回，受影响 AC 重新打开，v0.3 本地验收尚未通过；以下计数只保留对应注册场景结果，不抵消四项阻塞。任务保持 `in_progress`，需修复、重跑并独立复核，不扩展为真实宿主或项目最终验收。

- source/template 安全回归各 28/28，executor SHA-256 均为 `419159563c01694cd018f1ab4a550dde551bd2f534895c8116f1c3bf03180487`。
- source/template E1/E2 各 17/17，覆盖真实 workspace 修改、`SIGKILL`、fresh-process resume、输入变化阻断、三种 E1 变体和 E2 文案修改。
- source/template controlled handoff 各 74/74，覆盖同步 claim race、forward/reverse 接手、乱序/重投、依赖 retry、跨 project/worktree 隔离、真实 `SIGKILL`、fresh-process restart，以及重复 approval/complete/delivery 不追加。
- 原始 bundle 保留在 `.local-artifacts/v03-acceptance/security-final-20261225-3/`、`e2e-final-20261225-2/`、`handoff-final-20261225-2/`、`closeout-20261225.NCWFS8/` 和 `closeout-escalated-20261225.bhIykf/`。`final-evidence-20261225/` 统一提供 README、聚合 manifest、复验脚本和 fresh safety 命令/环境/退出码/源码快照，1328 个封存文件均校验通过；不声称旧 safety/quality 目录原本自带 README/manifest。
- focused Vitest 23/23、build、lint、typecheck、Python compile/typecheck 和 runtime parity 通过；最新完整 `env LC_ALL=C LANG=C pnpm test` 在沙箱外 exit 0，core 399 passed/1 skipped、CLI 1967/1967 passed。原中文 locale 4 failures 和沙箱 `EPERM` 仍作为历史环境观察保留，不定性为产品缺陷，不覆盖最新成功记录。无关既有格式问题另列于[验收报告](../12-25-v03-acceptance-completion/research/acceptance-2026-12-25.md)。
- GitNexus 已在本 checkout 全量重建；最终原始 JSON 为 18 tracked files/26 symbols/7 flows、risk **HIGH**，无 `partial`/`truncated`。FTS 不可用、流程/动态分派盲区及 untracked additions 不在 git-diff listing 内的限制均如实记录；不得以 class-level LOW impact 或当前通过测试消除 HIGH 警告。

## Renewed local acceptance checkpoint · 2026-12-25

The later safety repair and fresh evidence review resolved IND-01–IND-04 in both runtimes. Registered independent probes pass 4/4, security 42/42, E1/E2 17/17, and handoff 74/74 per runtime. Build, focused and full tests, parity, compile, Python types/lint, lint, and typecheck pass; `format-check` remains a separately classified unrelated baseline failure. The renewed specification review and requirement acceptance accept AC1–AC8 only for Linux/POSIX local synthetic controlled L1/L2 execution. See the additive report `../12-25-v03-acceptance-completion/research/renewed-independent-review-2026-12-25.md` and evidence `.local-artifacts/v03-acceptance/ind-closeout-20261225/` plus `.local-artifacts/v03-acceptance/final-evidence-20261225/`.

The historical failed checkpoint above and all raw failed observations remain unchanged. GitNexus remains HIGH with FTS, dynamic-dispatch/process-boundary, and untracked-file visibility limitations; tests do not waive that warning. Both task records remain `in_progress`. This local acceptance does not promote real-host, Herdr/MCP, cross-platform, installation/release, production, or final-project support.

本 checkpoint 只记录结构化、受控本地执行的阶段证据，当前独立审查不接受验收。不得据此宣称真实 Codex host、Herdr/MCP、跨平台、安装/发布或生产收益支持；未提交、推送、归档或发布。

## Out of scope

- 真实 Codex 子 Agent 或任何外部编排服务的支持声明。
- Herdr/MCP adapter、跨宿主平台 adapter、云端同步和长期记忆晋升。
- v0.4 验证指纹复用、v0.5 治理、v0.6 发行 Beta 以及真实业务项目收益结论。
- 自动提交、推送、创建 PR 或发布 npm；这些动作仍按用户单独授权。

## Open questions

无阻塞性产品问题。技术实现允许在本地 Python 运行时中选择最小的执行器协议和 JSONL 证据格式，只要满足上述作用域、状态和可靠性约束，并保持与现有 `EventEnvelope`/`Checkpoint` 兼容。
