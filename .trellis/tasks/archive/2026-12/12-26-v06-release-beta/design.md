# v0.6 技术设计

## 边界

生命周期命令继续复用现有 configurator、template hash、migration registry、managed removal 和 ablation transaction。新增状态层只负责受管生命周期元数据和恢复决策，不拥有用户任务、spec、workspace 或记忆事件。

## 状态协议

`.trellis/.release-state.json` 使用版本化对象：`schemaVersion`、`distribution`、`installedVersion`、`status`、`phase`、`backupPath`、`startedAt`、`completedAt`、`error`、`disabled`。通过临时文件加 rename 写入；读取失败返回诊断错误。状态路径必须在项目根内，备份路径只能是 `.trellis/.backup-*`。

状态迁移：`ready -> in_progress -> ready`；异常为 `in_progress` 且保留 `error` 和备份。再次 update 先验证备份和当前 manifest，再继续或恢复到安全点。版本/发行版/schema 不兼容在任何写入前拒绝。

## 更新事务

1. 校验 cwd、发行版、版本方向和状态 schema。
2. 计算模板与迁移计划，dry-run 到此结束。
3. 创建备份，写 `in_progress`。
4. 执行现有 migration 和 template writes；每次写入沿用 `writeFile`、managed block 和 hash 清单。
5. 写版本、manifest 与 release state；失败时保留备份和阶段信息。
6. 成功后写 `ready`，诊断能显示备份与最近操作。

恢复和 rollback 使用同一安全检查：路径白名单、文件 hash、用户修改冲突、原子复制；不触碰 protected data。disable 只写状态并通过现有平台配置的受管入口关闭自动化，enable 清除该标记后可再次 update。

## 记忆兼容与基准

AgentMemory JSONL reader 先判断事件版本；未知 schema 以只读记录返回兼容错误，旧 writer 不得将未知事件序列化回旧格式。候选 SQLite/混合实现必须把同一 JSONL 事件流作为输入，输出追加/恢复/重放/占用的机器可读结果，默认仍选择 JSONL。

## 验证布局

命令单元测试覆盖状态协议、路径安全、冲突、幂等；集成测试在临时目录运行 init/update/disable/enable/rollback/uninstall。证据目录保存两个隔离项目和一个旧数据项目的日志、状态 JSON、耗时和人工介入步骤。未验宿主独立列为 unknown。

## 风险控制

更新状态文件和新命令是低耦合新增入口；update 主流程是高影响区域，先做文本调用点确认和现有测试回归。任何无法证明安全的恢复动作默认拒绝并要求用户处理冲突。
