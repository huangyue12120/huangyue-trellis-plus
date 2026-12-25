# v0.3 实施计划

## Ordered checklist

1. **准备与边界**
   - 激活本 Trellis 任务并读取 backend、CLI、unit-test 规范。
   - 刷新 GitNexus；对将修改的类/函数执行 upstream impact，记录 `UNKNOWN` 或高风险结果。
   - 记录当前 v0.2 回归基线和模板同步基线。

2. **契约与状态机**
   - 检查现有 `contracts.py`、`store.py`、`adapters.py` 的可复用入口。
   - 增加工程证据、handoff 和状态转移的最小契约。
   - 为批准、领取、验证终态、作用域冲突和重复投递定义稳定错误/receipt。

3. **本地执行器**
   - 实现显式的阶段推进、依赖检查、批准检查和单任务 claim。
   - 将每次成功/拒绝动作落入现有事件账本，并生成可恢复 checkpoint。
   - 提供最小 CLI：创建/记录阶段证据、handoff、resume、状态查看。

4. **恢复与接力**
   - 实现按精确作用域读取未消费记录、乱序重排和重启补消费。
   - 处理 claim 竞争、子 Agent 中断、重复 handoff 和跨项目隔离。
   - 在恢复视图中显示批准范围、验证缺口、冲突和第一个允许动作。

5. **模板镜像与测试**
   - 同步 `.trellis/scripts/agent_memory/` 到 `packages/cli/src/templates/trellis/scripts/agent_memory/`。
   - 增加 L1 契约/状态测试、L2 临时仓集成测试、故障注入和 E1/E2 harness。
   - 使用 `scripts/runtime-build.mjs` 检查源运行时和模板运行时一致。

6. **验收与文档**
   - 运行 v0.2 回归、定向 Python/TypeScript 测试、lint/typecheck 和 E1/E2。
   - 对变更运行 `detect-changes --scope all`，确认没有未审查的高风险图变化。
   - 保存本任务 research/acceptance 证据，更新必要的 `.trellis/spec/` 规则和路线图状态。

## Validation commands

```bash
python3 ./.trellis/scripts/task.py validate .trellis/tasks/12-21-v03-engineering-loop-agent-handoff
node .gitnexus/run.cjs analyze --index-only
python3 -m pytest packages/cli/test/scripts -q
npm --prefix packages/cli test -- --runInBand
node scripts/runtime-build.test.mjs
node .gitnexus/run.cjs detect-changes --scope all --repo .
```

按实际项目脚本调整测试命令；不要用全量命令掩盖定向失败。GitNexus runner 或网络不可用时记录阻塞和替代检查，不能把未执行写成通过。

## Risk and rollback points

- **高风险：** `store.py`、`adapters.py`、`runtime.py` 和模板镜像会影响现有恢复路径。先做 impact，再小步提交并保留 v0.2 回归。
- **状态错误：** 状态机错误可能误报批准/完成。所有转移都用负例测试，缺证据保持 `unknown`。
- **作用域泄漏：** E1/E2 harness 必须使用不同 project/worktree/task，并断言无跨域事件。
- **模板漂移：** 每次运行 runtime-build 检查；失败时先修同步，不扩大功能范围。
- **Git 操作：** 分支合并、删除和远端清理独立于产品实现；任何冲突先保存原工作区 stash，确认合并结果后再恢复。
