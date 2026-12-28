# 实施计划 · 2026-12-28 已批准

本文件的 A–D 顺序已在规划交付后获用户新消息“批准”。后续按正常 task gate 进入实施；规划阶段的检查不是本次实施证据。`research/execution-record.md` 记录新证据、批次边界及局限；不提交、不推送、不发布。

历史交接：源模板及 reviewed 本地接线已实施，适用定向 D/F 检查已执行。完整 regression 曾在既有 statusline 夹具挂起后中断，全仓格式检查曾报告 17 项问题；当时不能称全套验证通过。该历史状态保留在 `research/execution-record.md` 和 `research/acceptance-results.md`，不代表当前收口结果。

续作收口：已在正确传递子进程 stdin EOF 的环境完成完整回归，修复共享模板跨平台冲突、DSH/Pi retry 契约和 Codex neutral 渲染问题，处理精确 17 项格式清单，并完成独立本地 `finish-work` reviewed delta。最终验证结果和剩余 H/U 边界见下文及 `research/acceptance-results.md`。

当前续作：用户已明确要求继续完成缺口。按第 9 节修复可复现阻塞、补跑完整检查，再统一更新验收结论；原失败、中断及其历史解释不覆盖。

## 1. 启动前门禁

- [x] 用户在看到本版完整方案后，另发明确批准实施的消息；2026-12-28 的“批准”满足门禁，原先同意建任务不计为实施授权。
- [x] 确认父任务/roadmap、当前分支/HEAD 和未提交改动；记录获准范围，将规划标记与实际获批工作保持一致。
- 条件门禁未触发：本轮没有新增 schema/内核/Hook 或改变批准范围；若后续新证据导致方案实质改变，须更新 PRD/design/implement 并重新审阅，不能沿用旧批准。
- [x] 按正常 task gate 启动，读取 trellis-before-dev 和实际 package/layer spec；manifest 只包含真实规范/研究路径。
- [x] 已确认 source/渲染产物/现用资产所有权；本地合并的受保护目录写入另获许可，未把实施批准当作沙箱豁免。
- [x] 已按 GitNexus graph-first 做目标影响分析；Markdown/私有任务目标 UNKNOWN 后补实际消费者文字证据，不称 LOW。未修改生产 runtime 函数；测试文件同为 UNKNOWN，独立复核报告补记编辑前检查、文字补证及 transcript 来源，没有冒充独立日志或提交前检查。

## 2. 批次 A：授权、归档与源/本地资产

主要范围：

- `packages/cli/src/templates/common/skills/break-loop.md`
- `packages/cli/src/templates/common/skills/update-spec.md`
- `packages/cli/src/templates/common/commands/finish-work.md`
- `packages/cli/src/templates/trellis/workflow.md`
- 经审阅的平台产物和本地对应资产；不包含已存在的两项 settings 修改。

执行清单：

- [x] RG01 已改为候选→审阅→获准实施；删除无条件模板复制/commit 链。
- [x] RG02 已区分 complete/partial/paused/blocked/planning，复用既有 descendant/partial 机制，未重写状态 guard。
- [x] RG03 已按实际配置/执行结果描述记录、归档、提交；保留实际 `--no-commit`。
- [x] RG04 已用实际 collector/renderer 核对 rendered semantics，再 reviewed merge 31 个本地文件；未增加重复平台入口。
- [x] 已保留 source 基线、local before/after、reviewed patch、哈希及 applied receipt；用户块与自定义内容无损，未做广泛 update。

验证重点：T09–T12、T18；失败则停在 A，不继续叠加新接线。

## 3. 批次 B：复用内核，不重造能力

主要范围：既有 start/continue、brainstorm、before-dev、check、break-loop/update-spec 的共有源及必要 references。内核默认不改；确有缺陷时独立解释并做 impact。

- [x] 已增加 configured-store/六字段绑定下的有界 intent 读取及歧义校准契约；不配置 store、不猜确认，不接入新 Hook。
- [x] 已将 AC/user path/check/artifact/cleanup 映射接入 before-dev/check/finish 及规划 references，优先已有 harness。
- [x] 新 D 检查实际 source/render/link，并用删除必需条款/破坏链接作负控制；既有内核以 fresh F 验证缺覆盖、陈旧、中断等状态，生成未执行规则有 D 证据；未把常量自证算成行为验收。
- [x] correction 候选、来源和精确审阅目标已接入 break-loop/update-spec；审阅/实施/验证/晋升独立。
- [x] 六字段/项目/worktree 隔离内核 F 已重跑；未配置/读取失败/绑定不匹配降级有 source/local D 证据，不宣称新的助手或宿主 fallback F/H 已测。

验证重点：T01–T08、T14；分别保存规则静态证据和 CLI 执行证据。

## 4. 批次 C：方法与规则收敛

- [x] 已在现有 grill references 内吸收 reframe/sharpen；无同义 skill、固定轮数问卷。
- [x] 简短表达已限于用户偏好，保留风险/未知/授权/证据状态；不添加配置开关。
- [x] RG05 已按实际 package/layer 与 legacy 布局导航；RG06 遵项目策略，不强装 GitNexus；已删除 generic guide 的第二组冲突旧清单。
- [x] RG07 已 reviewed merge 一个短 managed 入口；剥离该块后 `CLAUDE.md` 原全文字节相同，宿主加载 H 未测。
- [x] RG08 长方法归 focused references，独立入口保留必要授权/隐私/未知防护。
- [x] `research/rule-authority-map.md` 已整理 RG01–RG10 所有权和 disposition；现有 harness 的结构/渲染/断链负控制与人工语义审阅分开，不新增规则引擎。

验证重点：T03、T13、T15–T17、T20。语义审阅结论和确定性断言分开记录。

## 5. 批次 D：隔离、关闭与回滚

- [x] 既有内核 fresh F 覆盖两项目/worktree/scope 隔离；新 M2 update→rollback/conflict F 覆盖受管入口及用户/私有/memory 哨兵，live reviewed merge 另存 D 证据。
- [x] 逐项 off/all-off 替代与核心不变边界已写并经 D 源/渲染检查；没有 runtime preference flags，助手偏好遵循 F/H 未运行，不将 D 称为动态关闭测试。
- [x] 已在隔离项目合并验证本批 managed update 的精确 preimage 回退/新增文件移除，以及后续用户编辑冲突拒写；全文件 63/63 通过。未逐批穷举所有 manual/local guide/root 编辑的事务回退，也未 live rollback；本地保留精确回退点，此限制见 T19。
- [x] `research/acceptance-results.md` 已逐项汇总 T01–T20 的 D/F 通过片段、partial 和 not-run 理由，保留完整回归中断与格式问题。
- [x] H 缺口留既有 v0.7 宿主任务，不借静态配置认领真实加载；T21 延后到 v0.9。
- [x] 已回到 AC6–AC9 映射并区分实现、规则、合成、宿主与收益；不声称全产品或 full suite 完成。

## 6. 验证入口与实际执行

以下是批准方案沿用的现有入口，**命令出现在计划里不等于已运行或通过**。实际执行、精确命令与日志归 `research/acceptance-results.md` 及独立复核报告；已先定向后扩大。

```sh
pnpm -C packages/cli test test/regression.test.ts test/configurators/platforms.test.ts test/configurators/codex.test.ts
pnpm -C packages/cli test test/commands/init.integration.test.ts test/commands/update.integration.test.ts test/commands/lifecycle.test.ts
pnpm -C packages/cli test test/scripts/agent-memory-verification.integration.test.ts test/scripts/agent-memory-project.integration.test.ts
```

两个 agent-memory integration wrapper 已分别覆盖 source/template 运行入口；需要新增的接线断言放入现有测试体系，不能把旧通过结果直接算成新增场景通过。

在定向验证完成并准备最终交付时，按修改范围执行现有广泛检查：

```sh
pnpm lint
pnpm typecheck
pnpm build
pnpm test
```

历史 checkpoint 仅取得 root lint/typecheck/build 及定向结果，未取得 full-workspace `pnpm test` 通过结果；该结论已由续作收口覆盖。最终完整 `pnpm test` 为 Core `21 files / 399 passed / 1 skipped`、CLI `97 files / 2185 passed`；Codex/DSH/Pi 聚焦渲染为 `3 files / 70 passed`，既有 M2 定向组、update 整文件和生命周期结果仍分别保留。

若需要格式检查，沿已有配置使用 `pnpm -C packages/cli format:check`；其范围仅 `src/`，不能据此声称任务研究 Markdown 已被 formatter 检查。不为本任务新增 formatter。

历史格式检查曾报告 17 个源文件问题；续作仅处理该精确清单，并保留语义等价证据。最终 `pnpm -C packages/cli format:check` 为 exit 0；没有扩大到无关测试文件或改动受保护 settings。

任务文档检查入口（实施后已再次通过）：

```sh
python3 .trellis/scripts/task.py validate .trellis/tasks/12-28-m2-supplement-absorption-plan
git diff --check
```

提交须另有授权；如获准提交，先运行并检查完整结果：

```sh
node .gitnexus/run.cjs detect-changes --scope all --repo .
```

`partial: true`、`truncated: true` 或 unresolved 不能记作 clean；不得因为没有调用结果就放行。推送/发布继续分别受授权约束。

## 7. 回滚与停止

- 每批开始保存受管文件/用户块、配置、任务状态和本批 diff 的本地基线；证据不公开。
- 模板修改按本批最小反向 patch 回退；本地生成资产优先已有 ownership/backup rollback，先核对未发生后续用户编辑。
- 有冲突即停止并人工合并，不用 `git reset`、`git clean` 或全文件覆盖。
- 只撤本批接线/模板，不清空 ledger、不回滚已经验收的旧内核、不删私有研究及日志。
- 若控制用例未约束 checker、scope 可能串读、授权不明确或公开范围未知，停止受影响路径，先报告而不是继续扩大。

## 8. 后续承接

v0.7 宿主适配留在现有任务；v0.9 做有预算的收益/成本评价；v1.0 做精确许可/公开范围和长期维护收口。不因本计划新增版本、重开 M2/M3-C 或默认安装第三方整套流程。

## 9. 续作补缺 · 2026-12-28

用户的新请求授权收口前轮未完成的本地验证，不授权提交、推送、发布、生产 Hook/内核扩展或全局配置变更。

- [x] 已在正确传递 stdin EOF 的执行环境复现并记录 statusline 挂起；确认它是历史执行环境阻塞而非生产 Hook 缺陷，并修复共享模板冲突、DSH/Pi retry 契约和 Codex neutral 渲染，不改断言或超时迁就测试。
- [x] 仅处理前次日志中精确 17 项 `src/` 格式问题，保留图影响记录及 JSON/JS/TS 语义等价证据；两项受保护 settings、其他用户改动及测试文件不归该格式批次所有。
- [x] 修复后完成独立复核，并顺序执行完整 workspace `pnpm test`、根 lint/typecheck/build 与 CLI 源格式检查；实际日志和终态已保存。
- [x] 已核对真实宿主与收益验证的现有任务归属、可用环境和必要授权；H（真实宿主加载/行为）未运行，U（实际收益/成本）仍属后续里程碑，未将静态/合成证据冒充为两者。
- [x] 已复查 31 项 reviewed local after-image、独立 `finish-work` delta、两个 settings 哈希、HEAD/空暂存、内核路径及任务文档；不自动归档、提交或推送。

### 9.1 缺口根因与当前边界

缺口来自验证链被环境级挂起截断：前轮在 statusline 子进程无法收到 stdin EOF 时停止，后续只跑了定向检查，所以跨平台共享模板冲突、DSH/Pi retry 契约、Codex neutral 嵌套反引号和 17 项格式问题没有进入同一轮的最终门禁。续作没有修改 Hook、删除断言或增加超时，而是在正确执行环境完成整套回归并逐项修复。当前确定性代码/模板验证已全绿；H 与 U 仍按既有 v0.7/v0.9 任务边界保留为未运行项。

本次私有任务文档编辑前，GitNexus 明确绑定本 checkout 和 `3c83ef4` 索引；两份目标均返回 `UNKNOWN` / target not found。已补查实际 implement/check manifest 的引用消费者，仅修改任务权威文档；此结果不当作 LOW 或零影响。原始输出保存在 `research/evidence/gap-closure/main-graph-repos-final.log`、`main-prd-impact.log` 和 `main-implement-impact.log`。
