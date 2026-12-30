import fs from "node:fs";
import path from "node:path";
import { AI_TOOLS } from "../types/ai-tools.js";
import {
  getAllAgents,
  getAllHooks,
  getConfigTemplate,
  getHooksConfig,
} from "../templates/codex/index.js";
import { ensureDir, getWriteMode, setWriteMode } from "../utils/file-writer.js";
import { writeFileAtomic } from "../utils/atomic-write.js";
import {
  collectAgentMemoryTemplates,
  preserveAgentMemoryConfig,
  withoutAgentMemoryHooks,
} from "./agent-memory.js";
import {
  HERDR_MCP_CONFIG_MARKER,
  loadOptionalFeatures,
  type OptionalFeaturesSelection,
} from "../utils/optional-features.js";
import type { PlatformConfigureOptions } from "./shared.js";
import {
  resolvePlaceholders,
  resolveAllAsSkillsNeutral,
  resolveBundledSkills,
  collectSkillTemplates,
  collectSharedHooks,
  renderTemplateMap,
  writeTemplateMap,
} from "./shared.js";

/**
 * User-set `model` / `model_reasoning_effort` top-level keys on a generated
 * `trellis-*.toml` agent profile. Users configure sub-agent models by
 * editing these files directly (matches Codex's own docs) — there is no
 * `.trellis/config.yaml` indirection.
 */
export interface CodexAgentModelKeys {
  model?: string;
  model_reasoning_effort?: string;
}

/**
 * Extract user-set `model` / `model_reasoning_effort` top-level keys from an
 * existing `trellis-*.toml` agent profile. Only matches uncommented
 * `key = "value"` lines (the static template's `# model = "..."` hint lines
 * never match). Not a general TOML parser — these files are known-flat with
 * no `[section]` headers.
 */
export function extractCodexAgentModelKeys(
  existingContent: string,
): CodexAgentModelKeys {
  const result: CodexAgentModelKeys = {};
  let inMultilineString = false;
  for (const rawLine of existingContent.split(/\r?\n/)) {
    const trimmed = rawLine.trim();

    if (inMultilineString) {
      // Multi-line basic strings end with a line containing `"""`. Body text
      // (e.g. developer_instructions) may itself contain lines that look
      // like `model = "..."` — never extract from inside the string.
      if (trimmed.includes('"""')) inMultilineString = false;
      continue;
    }

    // Detect the start of a multi-line basic string: `key = """...` where
    // the string isn't also closed on the same line.
    if (/^[A-Za-z_][A-Za-z0-9_-]*\s*=\s*"""/.test(trimmed)) {
      const tripleQuoteCount = (trimmed.match(/"""/g) ?? []).length;
      if (tripleQuoteCount < 2) inMultilineString = true;
      continue;
    }

    const m = trimmed.match(
      /^(model|model_reasoning_effort)\s*=\s*"((?:[^"\\]|\\.)*)"\s*(?:#.*)?$/,
    );
    if (!m) continue;
    const key = m[1] as keyof CodexAgentModelKeys;
    result[key] = tomlUnescape(m[2] ?? "");
  }
  return result;
}

/** Escape a value for embedding in a double-quoted TOML string. */
function tomlEscape(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/"/g, '\\"');
}

/** Reverse of {@link tomlEscape} for values captured from an existing file. */
function tomlUnescape(value: string): string {
  return value.replace(/\\"/g, '"').replace(/\\\\/g, "\\");
}

/**
 * Re-insert preserved `model` / `model_reasoning_effort` keys right after
 * `sandbox_mode = "..."` in a freshly rendered `trellis-*.toml` agent
 * profile. Unset keys omit the corresponding line entirely (Codex falls
 * back through spawn value -> `[agents]` default -> parent). The fresh
 * template content never contains these keys itself (only commented
 * hints), so no de-dup pass is needed before inserting.
 */
export function applyCodexAgentModelKeys(
  freshContent: string,
  preserved: CodexAgentModelKeys,
): string {
  const lines: string[] = [];
  if (preserved.model) {
    lines.push(`model = "${tomlEscape(preserved.model)}"`);
  }
  if (preserved.model_reasoning_effort) {
    lines.push(
      `model_reasoning_effort = "${tomlEscape(preserved.model_reasoning_effort)}"`,
    );
  }
  if (lines.length === 0) {
    return freshContent;
  }

  return freshContent.replace(
    /^(sandbox_mode\s*=\s*".*"\n)/m,
    (matched) => `${matched}${lines.join("\n")}\n`,
  );
}

function isCodexAgentTomlPath(filePath: string): boolean {
  return (
    filePath.startsWith(".codex/agents/trellis-") && filePath.endsWith(".toml")
  );
}

/**
 * Preserve any user-set `model` / `model_reasoning_effort` keys from the
 * on-disk `.codex/agents/trellis-*.toml` files (at `cwd`) into every
 * matching entry of `files` (the freshly rendered desired content). Mutates
 * `files` in place. Must run before hash comparison / write so that a
 * project whose only local edit is these two keys is not flagged as a
 * modified-file conflict.
 */
export function preserveCodexAgentModelKeys(
  cwd: string,
  files: Map<string, string>,
): void {
  for (const [filePath, freshContent] of files) {
    if (!isCodexAgentTomlPath(filePath)) continue;
    let existingContent = "";
    try {
      existingContent = fs.readFileSync(path.join(cwd, filePath), "utf-8");
    } catch {
      continue;
    }
    const preserved = extractCodexAgentModelKeys(existingContent);
    files.set(filePath, applyCodexAgentModelKeys(freshContent, preserved));
  }
}

/**
 * The Codex file set — written at init and diffed by `trellis update`.
 * - .agents/skills/ — shared skills from common source, rendered with the
 *   neutral placeholder resolver so the auto-triggered skill templates from
 *   `common/skills/` are byte-identical regardless of which platform writes
 *   them (Gemini CLI 0.40+ and Pi target `.agents/skills/` too, and
 *   last-writer-wins is only safe when both writers produce identical output).
 * - .codex/agents/ — custom agent profiles. Native Codex SubagentStart hooks
 *   push role-specific context; each profile also carries a marker-gated pull
 *   fallback for untrusted or unavailable hooks, so no unconditional prelude.
 * - .codex/hooks/, hooks.json — hooks.json registers UserPromptSubmit for the
 *   main session; SubagentStart is registered for role-specific shared context.
 * - .codex/config.toml — platform config.
 */
const HERDR_MCP_CONFIG_END = "# End Trellis Herdr MCP (managed)";

function herdrMcpConfigBlock(cwd: string): string {
  const projectRoot = path.resolve(cwd);
  return [
    HERDR_MCP_CONFIG_MARKER,
    "[mcp_servers.trellis_herdr]",
    'command = "python3"',
    `args = ["-m", "agent_memory.herdr_mcp", "--project-root", ${JSON.stringify(projectRoot)}]`,
    `env = { PYTHONPATH = ${JSON.stringify(path.join(projectRoot, ".trellis/scripts"))} }`,
    HERDR_MCP_CONFIG_END,
  ].join("\n");
}

interface HerdrManagedContent {
  content: string;
  count: number;
}

function stripHerdrMcpManagedBlocks(content: string): HerdrManagedContent {
  const output: string[] = [];
  let active = false;
  let count = 0;
  for (const line of content.split(/\r?\n/)) {
    const marker = line.trim();
    if (marker === HERDR_MCP_CONFIG_MARKER) {
      if (active) {
        throw new Error(
          "Nested Trellis Herdr MCP managed markers are ambiguous",
        );
      }
      active = true;
      count += 1;
      continue;
    }
    if (marker === HERDR_MCP_CONFIG_END) {
      if (!active) {
        throw new Error("Unmatched Trellis Herdr MCP managed end marker");
      }
      active = false;
      continue;
    }
    if (!active) output.push(line);
  }
  if (active) {
    throw new Error("Unmatched Trellis Herdr MCP managed start marker");
  }
  return { content: output.join("\n"), count };
}

function mcpServerTables(content: string): Map<string, string> {
  const headers = [
    ...content.matchAll(/^[ \t]*\[([^\]\r\n]+)\][ \t]*(?:#[^\r\n]*)?$/gm),
  ];
  const tables = new Map<string, string>();
  for (const [index, header] of headers.entries()) {
    const name = (header[1] ?? "")
      .split(/\s*\.\s*/)
      .map((segment) => segment.trim().replace(/^(['"])(.*)\1$/, "$2"))
      .join(".");
    if (!name.startsWith("mcp_servers.")) continue;
    tables.set(
      name,
      content.slice(header.index, headers[index + 1]?.index).trimEnd(),
    );
  }
  return tables;
}

export function preserveHerdrMcpConfig(
  cwd: string,
  files: Map<string, string>,
  enabled: boolean,
): void {
  const relativePath = ".codex/config.toml";
  const desired = files.get(relativePath);
  if (desired === undefined) return;
  const configPath = path.join(cwd, relativePath);
  let existing = "";
  try {
    existing = fs.readFileSync(configPath, "utf-8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  const canonical = herdrMcpConfigBlock(cwd);
  // Validate both the generated and on-disk content. The generated content can
  // already contain the canonical block when enabling; it must not become a
  // second managed block during normalization.
  const desiredContent = stripHerdrMcpManagedBlocks(desired).content;
  const existingContent = stripHerdrMcpManagedBlocks(existing).content;
  const desiredTables = mcpServerTables(desiredContent);
  const existingTables = mcpServerTables(existingContent);
  if (
    enabled &&
    [...desiredTables.keys(), ...existingTables.keys()].some(
      (name) =>
        name === "mcp_servers.trellis_herdr" ||
        name.startsWith("mcp_servers.trellis_herdr."),
    )
  ) {
    throw new Error(
      "Unmanaged mcp_servers.trellis_herdr configuration conflicts with Trellis Herdr MCP; rename or remove that server before enabling the integration.",
    );
  }
  const preservedTables = [...existingTables]
    .filter(([name]) => !desiredTables.has(name))
    .map(([, content]) => content);
  const base = [desiredContent.trimEnd(), ...preservedTables]
    .filter(Boolean)
    .join("\n\n")
    .replace(/\n{3,}/g, "\n\n");
  if (enabled) {
    files.set(relativePath, `${base ? `${base}\n\n` : ""}${canonical}\n`);
  } else {
    files.set(relativePath, base ? `${base}\n` : "");
  }
}

export async function configureCodexOptionalFeatures(
  cwd: string,
  selection: OptionalFeaturesSelection,
): Promise<void> {
  const templates = renderTemplateMap(
    collectCodexTemplates(selection.agentMemory, selection.herdrMcp, cwd),
  );
  const paths = [
    ".codex/agent-memory.json",
    ".codex/hooks.json",
    ".codex/config.toml",
  ];
  const files = new Map(
    [...templates].filter(([name]) => paths.includes(name)),
  );
  const configPath = path.join(cwd, ".codex/config.toml");
  if (fs.existsSync(configPath)) {
    files.set(".codex/config.toml", fs.readFileSync(configPath, "utf-8"));
  }
  preserveAgentMemoryConfig(cwd, files, selection.agentMemory);
  preserveHerdrMcpConfig(cwd, files, selection.herdrMcp);
  const previousWriteMode = getWriteMode();
  setWriteMode("force");
  try {
    await writeTemplateMap(cwd, files);
  } finally {
    setWriteMode(previousWriteMode);
  }
}

export function collectCodexTemplates(
  agentMemoryEnabled?: boolean,
  herdrMcpEnabled?: boolean,
  cwd = process.cwd(),
): Map<string, string> {
  const saved =
    agentMemoryEnabled === undefined || herdrMcpEnabled === undefined
      ? loadOptionalFeatures(cwd)
      : undefined;
  const memoryEnabled = agentMemoryEnabled ?? saved?.agentMemory ?? false;
  const herdrEnabled = herdrMcpEnabled ?? saved?.herdrMcp ?? false;
  const files = new Map<string, string>();
  const ctx = AI_TOOLS.codex.templateContext;

  for (const [filePath, content] of collectSkillTemplates(
    ".agents/skills",
    resolveAllAsSkillsNeutral(ctx),
    resolveBundledSkills(ctx),
  )) {
    files.set(filePath, content);
  }
  for (const agent of getAllAgents()) {
    files.set(`.codex/agents/${agent.name}.toml`, agent.content);
  }
  for (const hook of getAllHooks()) {
    files.set(`.codex/hooks/${hook.name}`, hook.content);
  }
  // Shared hooks (inject-workflow-state.py + native SubagentStart context).
  for (const [k, v] of collectSharedHooks(".codex/hooks", "codex")) {
    files.set(k, v);
  }
  let hooksConfig = resolvePlaceholders(getHooksConfig());
  if (!memoryEnabled) {
    hooksConfig = withoutAgentMemoryHooks(hooksConfig);
  }
  files.set(".codex/hooks.json", hooksConfig);
  for (const [filePath, content] of collectAgentMemoryTemplates(
    memoryEnabled,
  )) {
    files.set(filePath, content);
  }
  const config = getConfigTemplate();
  files.set(`.codex/${config.targetPath}`, config.content);
  if (herdrEnabled) {
    files.set(
      ".codex/config.toml",
      `${config.content.trimEnd()}\n\n${herdrMcpConfigBlock(cwd)}\n`,
    );
  }

  return files;
}

/**
 * Configure Codex by writing `collectCodexTemplates`, plus the one piece of
 * behavior a `Map<path, content>` cannot carry.
 */
export async function configureCodex(
  cwd: string,
  options: PlatformConfigureOptions = {},
): Promise<void> {
  // Build map → post-process map → write. Rendered up front so the preserved
  // user keys are grafted onto exactly the bytes `trellis update` compares
  // against — update.ts runs preserveCodexAgentModelKeys over its already
  // rendered map too, and the two must agree. writeTemplateMap re-renders,
  // which is a no-op (replacePythonCommandLiterals is idempotent).
  const saved = loadOptionalFeatures(cwd);
  const agentMemoryEnabled = options.agentMemoryEnabled ?? saved.agentMemory;
  const herdrMcpEnabled =
    (options.herdrMcpEnabled ?? saved.herdrMcp) && agentMemoryEnabled;
  const files = renderTemplateMap(
    collectCodexTemplates(agentMemoryEnabled, herdrMcpEnabled, cwd),
  );
  preserveCodexAgentModelKeys(cwd, files);
  preserveAgentMemoryConfig(cwd, files, agentMemoryEnabled);
  preserveHerdrMcpConfig(cwd, files, herdrMcpEnabled);
  if (getWriteMode() === "append") {
    for (const filePath of [".codex/agent-memory.json", ".codex/hooks.json"]) {
      if (fs.existsSync(path.join(cwd, filePath))) files.delete(filePath);
    }
  }
  await writeTemplateMap(cwd, files);
  const ignorePath = path.join(cwd, ".gitignore");
  const previousIgnore = fs.existsSync(ignorePath)
    ? fs.readFileSync(ignorePath, "utf-8")
    : "";
  const ignoreLines = previousIgnore.split(/\r?\n/);
  const missingLines = ["/.agent-memory/", "/.codex/agent-memory.json"].filter(
    (entry) => !ignoreLines.includes(entry),
  );
  if (missingLines.length > 0) {
    writeFileAtomic(
      ignorePath,
      previousIgnore +
        (previousIgnore.length > 0 && !previousIgnore.endsWith("\n")
          ? "\n"
          : "") +
        missingLines.join("\n") +
        "\n",
    );
  }

  // RESIDUAL — not expressible as a path→content pair: a directory with no
  // files in it. Trellis ships no Codex-specific skills (the workflow skills
  // all land in .agents/skills/, which Codex reads too), but users need the
  // conventional place for their own, and manifest-prune.ts treats
  // `.codex/skills/<custom>/` as user-owned data the manifest must not claim.
  ensureDir(path.join(cwd, ".codex", "skills"));

  // NOTE: Codex hooks require `features.hooks = true` in the user's
  // ~/.codex/config.toml (Codex 0.129+). The legacy `features.codex_hooks = true`
  // still works on 0.129+ but emits a deprecation warning; pre-0.129 only
  // accepts `codex_hooks`. Without this flag the hooks.json is ignored and
  // inject-workflow-state.py will never fire. Codex 0.129+ also gates each
  // installed hook behind a one-time `/hooks` review — until the user approves
  // it the workflow breadcrumb won't auto-inject (the trellis-bootstrap
  // fallback in inject-workflow-state.py covers this case). Documented in
  // spec/cli/backend/platform-integration.md.
  if (!process.env.VITEST && !process.env.TRELLIS_QUIET) {
    process.stderr.write(
      "⚠️  Codex hooks require `features.hooks = true` in your " +
        "~/.codex/config.toml (Codex 0.129+; older versions: `codex_hooks = true`). " +
        "On Codex 0.129+ also run `/hooks` once to approve the Trellis " +
        "hooks. Without these the Trellis workflow breadcrumb and native " +
        "sub-agent context won't auto-inject (agents retain a pull fallback). " +
        "See Trellis docs for details.\n",
    );
  }
}
