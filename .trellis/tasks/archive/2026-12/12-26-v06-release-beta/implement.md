# v0.6 执行记录

## 实施范围

当前工作区位于 `v0.6-dev`，保留 v0.5 合并后的既有未提交改动，没有
reset、stash、清理、提交、推送或发布。v0.6 生命周期能力已经接入 CLI：

- `packages/cli/src/utils/release-state.ts` 提供版本化 release state、原子读写、
  `.trellis` 路径约束、备份 manifest、兼容性检查和恢复元数据。
- `packages/cli/src/commands/update.ts` 在受管写入前创建备份并记录
  `in_progress`，成功写入 `ready`，失败保留阶段、错误和可重试备份；dry-run
  不写状态、备份或项目文件，protected data 和用户所有权边界保持不变。
- `packages/cli/src/commands/diagnose.ts` 与
  `packages/cli/src/commands/lifecycle.ts` 新增 `diagnose [--json]`、
  `disable`、`enable` 和冲突安全 `rollback`。诊断读取
  `AGENT_MEMORY_STORE`、项目 `.codex/agent-memory.json` 和默认 `.agent-memory`
  位置，并校验 JSONL 事件 schema；disable 只关闭受管自动化，人工记忆入口仍可用。
- 项目 runtime 与 CLI bundled templates 保持同步；受管 hook 在 disable 状态下
  抑制自动输出，但不删除用户数据或全局配置。
- 旧 JSONL 可读、追加、重放；未来 event/storage schema 失败关闭，保留权威字节并
  建立独立备份和通用 JSON inventory，不把未知 schema 伪装成语义恢复。
- 新增同一事件流的 JSONL/SQLite/Hybrid 基准脚本、双项目隔离/旧数据升级验收夹具、
  生命周期局部 spec 和发行说明；JSONL 仍是默认权威事实源。

## 验证结果

- `update.integration.test.ts` 完整文件测试：`61/61` 通过；其中新增
  `[release-state] diagnoses a failed migration and safely retries with the original
  backup` 与 `[release-state] completes a pending transaction when the retry is
  otherwise a no-op` 均通过。此前只运行 `-t release-state` 的证据不再作为
  迁移失败覆盖的唯一依据。
- 生命周期、诊断、release-state 和 update 定向测试：`91/91` 通过；完整输出
  保存在 `.trellis/tasks/.local-artifacts/final-validation-20261226-VN6LXD/lifecycle-targeted.log`。
- CLI 全量 Vitest（沙箱外复跑）：`92` 个测试文件、`2,009` 项测试全部通过；
  原始日志保存在
  `.trellis/tasks/.local-artifacts/final-validation-20261226-VN6LXD/cli-tests-unsandboxed.log`。
  沙箱内的早期完整运行只出现 Python 子进程超时；同一套测试在沙箱外通过，
  不是断言失败。
- `pnpm build`、`packages/cli` lint 和 typecheck 通过；lint/typecheck 日志分别为
  `.trellis/tasks/.local-artifacts/final-validation-20261226-VN6LXD/cli-lint.log`
  与 `cli-typecheck.log`。
- Pi/Snow 回归复跑 `53/53` 通过；记录于 `sandbox-recheck.log`。
- 两个隔离生命周期 bundle 通过：
  - `isolated-cli-1798283166538119973-2`：当前 checkout 的隔离 TypeScript build。
  - `isolated-cli-1798283213494404352-20`：本地 packed candidate 解包并链接既有
    workspace dependencies。
  覆盖 init/diagnose/update、项目隔离、disable/enable 幂等、受控 hook 静默、
  rollback 冲突拒写、旧数据升级和 uninstall 数据保留。
  注入迁移失败、保留 `in_progress`/备份并由第二次 update 安全重试的行为由
  `update.integration.test.ts` 的两个 `[release-state]` 测试覆盖，不由隔离脚本
  代称。
- 旧 JSONL 两份 runtime bundle 通过：
  - `legacy-jsonl-1798283138139882598-2`：本地 `.trellis/scripts`。
  - `legacy-jsonl-1798283138144682761-2`：`templates/trellis/scripts`。
- 存储基准 bundle 为 `storage-1798283261402442954-2`，覆盖 `100`、`1,000`、
  `10,000` 个种子事件及 20 次追加。最新 10,000 事件结果为 JSONL
  `8.16/9.43 ms`、SQLite `1.11/2.02 ms`、Hybrid `9.55/12.97 ms`（追加
  p50/p95），首次恢复分别为 `353/321/683 ms`，全量重放分别为
  `407/322/690 ms`；最大合成规模约 10.8 MB。结果只作为本地基线，不是
  SLA、硬上限或默认后端迁移依据。

## GitNexus 与风险边界

- 已在当前 checkout 运行 `node .gitnexus/run.cjs analyze --index-only`：
  17,700 nodes、35,380 edges、490 clusters、744 flows。
- FTS 扩展不可用；分析器报告跨语言属性解析缺口、entry point/callee 丢弃以及
  budget/depth 截断。因此空、`UNKNOWN`、partial 或 truncated 结果不能作为
  “未使用”或 clean 证据。
- 预编辑 `update` 影响分析仍是 `CRITICAL` lower bound，并且名称候选有歧义；
  当前报告最高记录 104 impacted、50 direct，另有无法解析 receiver 的调用点。
  `detect-changes --scope all --repo .` 报告 33 files、30 symbols、669 affected
  processes、`CRITICAL`；其范围包含继承的工作区改动，也不覆盖新增 untracked
  文件的全部语义。最后一次复跑因当前环境没有全局 `gitnexus`，而 `pnpm dlx`
  无法解析 registry（`EAI_AGAIN`，并伴随 `spawnSync git EPERM`）未能刷新同一
  输出；此前成功输出已保留在
  `.trellis/tasks/.local-artifacts/final-validation-20261226-VN6LXD/gitnexus-detect-changes.json`，
  因此不把失败复跑或网络错误解释为 clean。

## 未验收范围

本轮证据是 Linux/POSIX 下的受控 L1/L2 synthetic subprocess 与本地 CLI 验收：
不等同于真实宿主派发、信任/加载、断电恢复、生产负载、跨平台行为、正式 npm
发布或 Herdr/MCP 支持。候选 tarball 不是已发布包，也没有证明独立离线依赖安装或
registry 可用性。任务保持 `in_progress`，现有工作区改动继续保留。
