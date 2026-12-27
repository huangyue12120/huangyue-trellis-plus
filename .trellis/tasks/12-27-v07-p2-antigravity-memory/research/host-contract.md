# agy Evidence Boundary — 2026-12-27

## Version / Modes

- 本机 binary `/home/yue/.local/bin/agy`：`1.6.4`，Linux。
- 本地 changelog 从 `1.6.3` 开始，捕获的网站 changelog 最高 `1.5.30`。二者均不能标为当前最新，也未为 Hook 契约建立 `1.6.4` 固定匹配。
- Context7 `/websites/antigravity_google_cli` 的版本查询明确返回 current docs、version match unknown。
- TUI、headless、ACP 分别验收；CLI 文档不是 Gemini CLI/IDE 契约。

## Official Sources

研究来源：`https://antigravity.google/docs/hooks/`、`/docs/changelog/`、`/docs/skills/`、`/docs/cli/headless/`、`/docs/cli/conversations/`、`/docs/cli/acp/`。这些是滚动文档；本轮不用其猜测 native Hook 兼容。

捕获文件：

| Local artifact | SHA256 |
| --- | --- |
| `/tmp/agentmemory-agy-hooks-20261227.html` | `f7bf5adbf4570e24ed95446d7fd30d08008cb5c33a6dcc9cc060c25c13d09661` |
| `/tmp/agentmemory-agy-changelog-20261227.html` | `51518cdccdbd922ac603b4023d17d194c39d567a64c9a63b37980316ce395d68` |

官方 stream input 为 `{"event":"user","message":{"content":"synthetic text"}}`；早期猜测的 string message 负例不构成正常路径验证。

本轮续接再次查看官方 skills 文档，其明确说明默认 `.agents/skills` 且仍兼容 `.agent/skills`。此处只用于说明保留原资产路径的依据，不把滚动文档升级为本机版本固定契约。

## Correctly Isolated Native Asset Probes

根目录 `/tmp/agentmemory-agy-probe-20261227/`。CWD 为其 `project`，HOME 为其 `home`；不读取/复制 HOME 中的凭据。每条 sentinel 只放在目标资产，不放在 prompt。命令形态：

```text
agy --no-server --print='/<asset-name>' --print-timeout 45s --output-format json
```

| Asset / prompt | Conversation | Returned sentinel | Exit |
| --- | --- | --- | --- |
| `.agents/skills/probe/SKILL.md` / `/probe` | `4999012f-8e9b-4476-8a97-42d3d719d373` | `AGY_CANONICAL_SKILL_7A19` | 0 |
| `.agent/skills/probe-legacy/SKILL.md` / `/probe-legacy` | `53854c79-27ec-4c65-b079-6ba6b937776b` | `AGY_LEGACY_SKILL_8B23` | 0 |
| `.agent/workflows/probe-workflow.md` / `/probe-workflow` | `a0344f9f-1a82-4a3a-aeb5-517fe2171cc6` | `AGY_WORKFLOW_9C37` | 0 |

原始 stdout：上述根目录的 `{canonical,legacy,workflow}-isolated.json`；对应 `.stderr` 均为空，JSON status `SUCCESS`。这仅证明该精确版本/OS/headless 的合成资产发现，不证明核心记忆命令、TUI、ACP、Hook、自动恢复或真实业务收益。

安全的 stdout/stderr 已复制到本任务 `research/evidence/native-assets-20261227/`；没有复制 native HOME 或凭据。stdout SHA256 分别为 `75750c457c1fdb4d22944abcf4aa031b850b88280aaba52a04091dfc6a1b4d5f`、`ca3b89a5cacfb6a6054fabf75d70a87370e1f20a813ce915dce3014a2552c69e`、`77d29550b9eba42fbaef5e39930e4387745479ccbbf64449b20ba4bc60170135`。

## Failed / Invalid Earlier Probes

- 早期使用 `--project` 却未改变 CWD，仍在开发仓库，不能作为隔离 native 验收。
- 5 秒 text/JSON 超时，exit 3。
- nonexistent resume 和 malformed stream input，exit 1。
- 一次 `--continue` 成功，但既非 empty 也未正确隔离，不能用于 claimed resume 结果。
- 失败保留，不将 setup exception 计入通过数。

## Candidate Decision

沿用已有 `.agent/workflows` / `.agent/skills`；新增显式记忆 skill。不迁移共享 `.agents/skills`，不安装 `.agents/hooks.json`。PreInvocation 不转成人类输入；未证实 injectSteps/Stop/compact/subagent/session-end/fork/rewind/kill 保持 unknown。用户显式 checkpoint/resume 是本轮唯一恢复入口，原生 `--continue` 不代替 source/destination scope。

## Native Explicit Context Consumption

`research/evidence/native-explicit-run1/` 保留一次正确隔离的 headless 合成探测。
实际 source CLI checkpoint 与 destination resume 分进程执行，随后将输出文件
显式交给新 native 会话；预置的下一步 sentinel 不在 prompt 中。Native 返回正确
任务/下一步以及 false 的验证通过/发布批准字段，exit 0、stderr 空。此为手工输入
的恢复上下文消费，不是 native Hook 或 conversationId 自动绑定。精确命令、
runtime/input hashes、oracle、响应和成本见本任务 `evidence.md` 及原始文件。
