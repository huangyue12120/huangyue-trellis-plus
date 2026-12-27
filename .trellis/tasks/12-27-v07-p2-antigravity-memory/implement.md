# Antigravity P2 — Implementation Plan

## Ordered Checklist

- [x] 核对最终目标/roadmap、分支/既有改动，确认显式 MVP 和无再次询问授权。
- [x] 重建并查询 GitNexus，完成 collector upstream impact；核实官方与 native asset evidence。
- [x] 收敛 PRD、设计、执行计划与 curated JSONL；Hook unknown 明确延期。
- [x] 激活任务；按 workflow 派发 trellis-implement，主会话维护研究/roadmap/spec，不重叠写文件。
- [x] 实现独立运行时、CLI、字节一致模板和显式 skill/collector。
- [x] 完成正/负例、失败注入、跨进程与跨宿主 fixture/configurator 验证。
- [x] 运行相关回归、lint、typecheck、build、最低 Python 语法和 twin parity。
- [x] 独立 trellis-check 审查；修复本任务问题并复验。
- [x] 完整 graph change analysis、支持矩阵/证据/spec/roadmap 更新。
- [x] 汇报本地 candidate 结果及未实现的完整 Hook P2 退出项；不提交、不推送、不发布、不归档。

## Validation Plan

1. 先运行新 Python fixture 的 source/template 两侧，独立 evidence 目录；每次重跑保留 exit/result。
2. Fixture 覆盖六字段身份、source 三轴、idempotency/conflict、坏配置/revision、live task、symlink/traversal；所有拒绝在 MemoryStore 创建前断言。
3. 不同进程执行 checkpoint/resume；cross-host source 保留 foreign provenance、task memory 和 task authority；外 scope 不泄漏。
4. 缺 checkpoint、极小预算仍有 machine gaps；无 fake approval/verification/acceptance/promotion。
5. 安装/绑定保留未知配置和非本 adapter 资产；os.replace 失败保留原文且清理 tmp。
6. Vitest actual configurator init/update 内容、幂等与无默认启用。随后跑现有核心/Claude/Copilot/template/configurator 相关回归。
7. `pnpm --filter @huangyue12120/huangyue-trellis-plus lint`、`typecheck`、`lint:py`、`build`；语法使用 Python 3.9（如不可用则明确记录替代范围）和 source/template parity。
8. 仅在有界、隔离合成工作区进行可选 native 上下文消费，不访问用户任务/凭据。不声称 native Hook 自动恢复。
9. `detect-changes --scope all` 必须非 partial/truncated；有失败时保留原始报告，补证而非将零解释为无影响。

## 已记录结果

- Source/template Python fixtures each cover seven scenarios and eight fresh
  CLI subprocess records on Python `3.9.25` and `3.14.0`.
- Focused Antigravity Vitest passed `4/4`; CLI lint, TypeScript typecheck and
  build passed; `lint:py` reported `0 errors, 68 warnings`.
- Source/template `antigravity.py` and `antigravity_cli.py` are byte-identical;
  hashes and the four fixture reports are recorded in `evidence.md`.
- The isolated `platforms.integration.test.ts` rerun remains a separately
  classified `3/3` failure (spawned CLI status `0` with empty stdout); it was
  not repaired or counted as Antigravity evidence.
- GitNexus final change analysis reported `5 files, 1 symbol, 0 affected
  processes, risk: low`; untracked runtime/assets remain outside the graph.

## Boundary / Review

This task delivers only the bounded local explicit candidate: tested asset
discovery, an independent adapter, explicit checkpoint/resume and explicit
same-task source handoff. Version-matched native Hook loading/delivery/output,
PreInvocation/Stop, conversation identity, compact, child-Agent, session-end,
fork/rewind, cancellation, forced kill, TUI, ACP and other operating systems
remain `not_verified`. The task remains `in_progress`; do not commit, push,
publish or archive it.

## Ownership / Rollback

实现子 Agent 拥有 runtime twins、Antigravity assets/collector 和 dedicated tests；主会话拥有本任务 artifacts、spec、roadmap、native probes/evidence。双方不覆盖继承的 `.claude/settings.json` 及 template counterpart。遇到必须改核心或扩大 scope 先回报。所有测试写临时目录，任何 install 都不针对开发工作区。无提交/外部发布动作。
