import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const PROJECT_PATH = ".trellis/project.json";
const CONFIG_PATH = ".codex/agent-memory.json";
const HOOKS_PATH = ".codex/hooks.json";

type Document = Record<string, unknown>;

function document(value: unknown, label: string): Document {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`${label} must be a JSON object`);
  }
  return value as Document;
}

function readExisting(cwd: string, relativePath: string): string | null {
  const filePath = path.join(cwd, relativePath);
  try {
    return fs.readFileSync(filePath, "utf-8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
}

function identifier(value: unknown, label: string): string {
  if (typeof value !== "string" || value.trim().length === 0) {
    throw new Error(`${label} must be a non-empty explicit identity`);
  }
  return value;
}

function readIdentity(
  cwd: string,
  pendingProject?: string,
): {
  projectText: string | null;
  configText: string | null;
  projectId: string;
} {
  const projectText = readExisting(cwd, PROJECT_PATH) ?? pendingProject ?? null;
  const configText = readExisting(cwd, CONFIG_PATH);
  const project =
    projectText === null
      ? null
      : document(JSON.parse(projectText), PROJECT_PATH);
  const config =
    configText === null ? null : document(JSON.parse(configText), CONFIG_PATH);
  for (const [label, value] of [
    [PROJECT_PATH, project],
    [CONFIG_PATH, config],
  ] as const) {
    if (value !== null && value.schema_version !== 1) {
      throw new Error(`Unsupported ${label} schema; identity was preserved`);
    }
  }
  const projectId =
    project !== null
      ? identifier(project.project_id, PROJECT_PATH)
      : config !== null
        ? identifier(config.project_id, CONFIG_PATH)
        : randomUUID();
  if (config !== null) {
    if (identifier(config.project_id, CONFIG_PATH) !== projectId) {
      throw new Error(
        "AgentMemory project identity mismatch; refusing to reassign memory",
      );
    }
    identifier(config.worktree_id, CONFIG_PATH);
  }
  return { projectText, configText, projectId };
}

export function preserveProjectIdentity(
  cwd: string,
  files: Map<string, string>,
): void {
  const { projectText, projectId } = readIdentity(cwd);
  files.set(
    PROJECT_PATH,
    projectText ??
      JSON.stringify(
        {
          schema_version: 1,
          project_id: projectId,
        },
        null,
        2,
      ) + "\n",
  );
}

export function collectAgentMemoryTemplates(
  enabled = false,
): Map<string, string> {
  return new Map([
    [
      CONFIG_PATH,
      JSON.stringify(
        {
          schema_version: 1,
          enabled,
          project_id: "",
          worktree_id: "",
          store: ".agent-memory",
          max_chars: 6000,
          sessions: {},
        },
        null,
        2,
      ) + "\n",
    ],
  ]);
}

function hookGroups(value: unknown, label: string): Document[] {
  if (!Array.isArray(value)) throw new Error(`${label} must be an array`);
  return value.map((group) => {
    const parsed = document(group, label);
    if (!Array.isArray(parsed.hooks))
      throw new Error(`${label}.hooks must be an array`);
    for (const handler of parsed.hooks) {
      const entry = document(handler, label);
      if (entry.command !== undefined && typeof entry.command !== "string") {
        throw new Error(`${label} command must be a string`);
      }
    }
    return parsed;
  });
}

function mergeHooks(existing: string, desired: string): string {
  const current = document(JSON.parse(existing), HOOKS_PATH);
  const fresh = document(JSON.parse(desired), HOOKS_PATH);
  const currentHooks = document(current.hooks ?? {}, `${HOOKS_PATH}.hooks`);
  const desiredHooks = document(fresh.hooks, `${HOOKS_PATH}.hooks`);
  let changed = false;
  for (const [name, groups] of Object.entries(desiredHooks)) {
    const kept = hookGroups(currentHooks[name] ?? [], name);
    for (const candidate of hookGroups(groups, name)) {
      const handlers = (candidate.hooks as Document[]).filter(
        (handler) =>
          !kept.some(
            (group) =>
              group.matcher === candidate.matcher &&
              (group.hooks as Document[]).some((currentHandler) =>
                typeof handler.command === "string"
                  ? currentHandler.command === handler.command
                  : JSON.stringify(currentHandler) === JSON.stringify(handler),
              ),
          ),
      );
      if (handlers.length > 0) {
        kept.push({ ...candidate, hooks: handlers });
        changed = true;
      }
    }
    currentHooks[name] = kept;
  }
  current.hooks = currentHooks;
  return changed ? JSON.stringify(current, null, 2) + "\n" : existing;
}

export function withoutAgentMemoryHooks(content: string): string {
  const document = documentValue(JSON.parse(content), HOOKS_PATH);
  const hooks = documentValue(document.hooks ?? {}, `${HOOKS_PATH}.hooks`);
  for (const [event, groups] of Object.entries(hooks)) {
    if (!Array.isArray(groups)) continue;
    hooks[event] = groups
      .map((group) => {
        const parsed = documentValue(group, event);
        const handlers = Array.isArray(parsed.hooks) ? parsed.hooks : [];
        return {
          ...parsed,
          hooks: handlers.filter((handler) => {
            const entry = documentValue(handler, event);
            return (
              typeof entry.command !== "string" ||
              !entry.command.includes("agent-memory.py")
            );
          }),
        };
      })
      .filter((group) => Array.isArray(group.hooks) && group.hooks.length > 0);
  }
  document.hooks = hooks;
  return JSON.stringify(document, null, 2) + "\n";
}

function documentValue(value: unknown, label: string): Document {
  return document(value, label);
}

function selectedMemory(cwd: string): boolean | undefined {
  try {
    const value = document(
      JSON.parse(
        readExisting(cwd, ".trellis/optional-features.json") ?? "null",
      ),
      ".trellis/optional-features.json",
    );
    const memory = document(
      value.agent_memory,
      ".trellis/optional-features.json.agent_memory",
    );
    return typeof memory.enabled === "boolean" ? memory.enabled : undefined;
  } catch {
    return undefined;
  }
}

export function preserveAgentMemoryConfig(
  cwd: string,
  files: Map<string, string>,
  enabled?: boolean,
): void {
  const { configText, projectId } = readIdentity(cwd, files.get(PROJECT_PATH));
  files.set(
    CONFIG_PATH,
    configText ??
      JSON.stringify(
        {
          schema_version: 1,
          enabled: enabled ?? false,
          project_id: projectId,
          worktree_id: randomUUID(),
          store: ".agent-memory",
          max_chars: 6000,
          sessions: {},
        },
        null,
        2,
      ) + "\n",
  );
  const desired = document(
    JSON.parse(files.get(CONFIG_PATH) ?? "{}"),
    CONFIG_PATH,
  );
  if (typeof desired.enabled !== "boolean") {
    throw new Error(`${CONFIG_PATH}.enabled must be a boolean`);
  }
  const effectiveEnabled = enabled ?? selectedMemory(cwd) ?? desired.enabled;
  desired.enabled = effectiveEnabled;
  files.set(CONFIG_PATH, JSON.stringify(desired, null, 2) + "\n");
  const desiredHooks = files.get(HOOKS_PATH);
  if (!effectiveEnabled && desiredHooks !== undefined) {
    files.set(HOOKS_PATH, withoutAgentMemoryHooks(desiredHooks));
  }
  const existingHooks = readExisting(cwd, HOOKS_PATH);
  const currentDesiredHooks = files.get(HOOKS_PATH);
  if (existingHooks !== null && currentDesiredHooks !== undefined) {
    const mergedHooks = mergeHooks(existingHooks, currentDesiredHooks);
    files.set(
      HOOKS_PATH,
      effectiveEnabled ? mergedHooks : withoutAgentMemoryHooks(mergedHooks),
    );
  }
}
