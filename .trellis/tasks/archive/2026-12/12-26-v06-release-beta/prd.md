# v0.6 完整工程发行包 Beta

## Goal

交付一个可在干净项目中自助运行的 Trellis Beta 发行包：`init` 安装完整工程面，`update` 安全升级并可恢复，`diagnose` 能解释状态，`disable` 能关闭可选自动化，`rollback` 能恢复最近一次受管备份，`uninstall` 保留用户数据并移除受管内容。核心路径只声称已验证的宿主支持，并以两个临时项目和一个含旧数据的项目保存 L1/L2 验收证据。

## Background and confirmed facts

- 当前 CLI 已有平台 configurator、bundled templates、`.trellis/.template-hashes.json` 所有权清单、版本/发行版身份、迁移注册表、更新备份和受管卸载规划器。
- `update` 已保护 `workspace/`、`tasks/`、`spec/`、`.developer` 和 `.current-task`，并用 managed block 合并根级说明文件；这些边界必须继续成立。
- AgentMemory 的 JSONL 运行时仍是权威事实源；本版本可比较 SQLite/混合候选，但不能以候选实现替换 JSONL 或改变事件语义。
- `.trellis/scripts/agent_memory/` 与 CLI 模板中的同名 Python 文件必须保持同步。
- 工作区已有未提交的用户/迁移改动；本任务不重置、清理、stash、覆盖或提交这些改动。
- GitNexus 现有索引是旧快照，刷新因网络不可用失败；编辑前已尝试影响分析，结果不能视为新索引证据，改动范围将用调用点搜索和定向测试补充确认。

## In scope

1. 为受管生命周期增加持久化状态协议：版本、发行版、最后成功更新、备份目录、失败阶段和 disable 状态可诊断且可重试。
2. 让 update 在写入前生成可识别的备份，在失败时保留恢复信息；下一次运行先处理未完成状态，不覆盖用户自写文件或受保护数据。
3. 增加 `trellis diagnose`、`trellis disable` 和 `trellis rollback`，支持文本输出及诊断 JSON；disable 只关闭受管自动化，rollback 只恢复最近受管快照并拒绝覆盖用户修改。
4. 保持 `init`、`update`、`uninstall` 的所有权边界，明确不兼容发行版/迁移拒写，并保留卸载时的项目 specs、tasks、workspace、记忆和用户配置。
5. 增加旧 JSONL 数据可读性检查、schema 不兼容时的只读降级/独立备份策略说明，以及同事件流 JSONL/SQLite/混合候选的可重复基准脚本和规模边界记录。
6. 增加两个临时项目隔离、旧项目升级中断/失败/回滚/卸载保留数据、disable 后核心路径、bundled assets 与规范分层的验收夹具和文档。

## Out of scope

- 不实现 Herdr MCP adapter，也不把未验收的 Claude/Copilot/Antigravity 等宿主加入兼容声明。
- 不把 SQLite 或混合存储设为默认事实源，不迁移或删除现有 JSONL 事件。
- 不重写现有平台 configurator、任务/记忆语义或用户全局配置，不安装仓库外的规则或技能。
- 不进行 npm 发布、远端同步、Git 提交/推送、真实业务工程试用或新增真实宿主门槛。

## Requirements

### R1. 发行状态与所有权

- 受管状态文件只写入项目 `.trellis/`，采用版本化 JSON、原子替换并拒绝路径穿越；状态缺失或损坏时以可修复诊断报告，不删除用户文件。
- 所有自动写入仍由模板哈希清单和现有 managed block 规则决定；用户修改、删除、保护目录和用户全局配置保持原样。
- 发行版身份不匹配或 schema 不兼容时拒绝写入，输出恢复步骤；不得以旧快照覆盖新事件。

### R2. 可恢复更新

- update 在第一次受管写入前创建备份和 `in-progress` 状态；成功后原子写入 `completed` 状态并清理临时阶段文件。
- 任意阶段失败都留下可诊断状态和完整备份；重新运行可安全重试，已完成写入不会重复破坏用户内容。
- `--dry-run` 不写入状态、备份或项目文件；备份不包含 workspace/tasks/spec/backlog/记忆运行时和平台 worktrees。

### R3. 诊断、停用与回滚

- `diagnose` 报告版本、发行版、平台、状态、备份、manifest 健康、受保护目录和记忆运行时可读性；`--json` 输出稳定字段。
- `disable` 以可逆状态关闭受管 hooks/自动化入口，不删除用户数据；重复执行幂等，恢复由 `enable` 或明确 update 入口完成。
- `rollback` 默认选择最近一次成功备份，验证 manifest/路径/用户修改后再恢复；冲突时拒绝写入并列出冲突路径。

### R4. 记忆兼容与候选比较

- 现有 JSONL 事件仍可读、追加和重放；未知新 schema 由旧代码只读或使用独立备份副本，不能回写旧快照。
- 基准使用同一事件流、同一机器和明确规模，记录追加、首次恢复、全量重放延迟及占用；保留 JSONL 并公布 JSONL 的适用边界。

### R5. 验收与文档

- 两个新临时项目使用同一发行包初始化，规则、任务、记忆和用户配置互不串扰。
- 含合成旧数据的项目覆盖升级、中断、迁移失败、回滚、卸载和数据保留；记录首次成功恢复耗时与维护者介入步骤。
- 根 `AGENTS.md`/`CLAUDE.md`、workflow、局部 spec、按需 skills 和脚本检查的职责、来源、触发和维护位置可审阅；关闭沟通增强或重型验证后核心路径仍通过。

## Acceptance criteria

- [x] 干净项目执行 `init` → `diagnose` → `update --dry-run` → `update`，bundled skills、平台 hooks、记忆运行时和所有权清单完整且可解释。证据：`isolated-cli-1798283166538119973-2/result.json` 与 `isolated-cli-1798283213494404352-20/result.json`。
- [x] 用户修改根级 managed block、平台配置和 protected data 后执行 update，用户内容保留；不兼容发行版/schema 拒绝写入。证据：`update.integration.test.ts` 的 `#4b/#4c/#4d/#14c`、四个 `[release-state] refuses incompatible ...` 用例及 `isolated-cli-1798283213494404352-20/result.json`。
- [x] 注入 update 中断和迁移失败，第二次 update 可诊断并安全重试；成功/失败状态和备份均可读取。证据：`update.integration.test.ts` 的 `[release-state] diagnoses a failed migration and safely retries with the original backup`、`[release-state] completes a pending transaction when the retry is otherwise a no-op`，完整文件运行 `61/61` 通过。
- [x] `disable`、`enable`、`rollback`、`uninstall --dry-run/--yes` 的数据保留、冲突拒写和幂等行为有自动化证据。证据：`lifecycle.test.ts`、`lifecycle-hooks.integration.test.ts`，以及两个 `isolated-cli-* /result.json` bundle。
- [x] 两项目隔离和旧 JSONL 数据兼容通过；旧代码无法读取新 schema 时只读或独立备份路径通过。证据：两个隔离 bundle、`legacy-jsonl-1798283138139882598-2/result.json`、`legacy-jsonl-1798283138144682761-2/result.json`。
- [x] JSONL/候选存储基准与规模边界落在任务证据目录；未测宿主和 Herdr 保持 unknown/experimental 文案。证据：`storage-1798283261402442954-2/result.json` 与 `research/evidence-summary.md`。
- [x] 定向 CLI 测试、类型检查、构建和完整 CLI 测试通过；变更前后的 GitNexus 风险限制与剩余未知项记录在实现文档。证据：`final-validation-20261226-VN6LXD/cli-tests-unsandboxed.log`、`cli-lint.log`、`cli-typecheck.log`、`implement.md`。

## Key decisions

- JSONL 继续作为权威事件流；候选存储只用于同流比较和未来评估。
- 事务状态与备份位于项目 `.trellis/`，用户数据目录排除在快照之外；冲突默认拒写。
- disable 是可逆的受管开关，不等于 uninstall；rollback 是受保护快照恢复，不是任意文件覆盖。
- Beta 支持矩阵只包含本仓库已有且通过核心验收的 CLI 路径。

## Risks and deferred items

- GitNexus 索引刷新受网络限制，需在可用时重新分析并在提交前运行 `detect-changes --scope all`。
- 真实宿主 hook 行为、SQLite 性能和长期试用收益延后至对应专项，不作为 Beta 自动兼容声明。
- 当前工作区的既有未提交内容不属于本任务，验收需使用独立临时项目避免污染。
