import fs from "node:fs";
import path from "node:path";
import { writeFileAtomic } from "./atomic-write.js";

export const OPTIONAL_FEATURES_PATH = ".trellis/optional-features.json";
export const HERDR_MCP_CONFIG_MARKER = "# Trellis Herdr MCP (managed)";

export interface OptionalFeaturesSelection {
  agentMemory: boolean;
  herdrMcp: boolean;
}

export interface OptionalFeatureOptions {
  memory?: boolean;
  noMemory?: boolean;
  herdrMcp?: boolean;
  noHerdrMcp?: boolean;
  yes?: boolean;
}

export type OptionalFeaturesPrompt = (
  question: string,
  defaultValue: boolean,
) => Promise<boolean>;

type JsonObject = Record<string, unknown>;

function parseObject(value: unknown, label: string): JsonObject {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`${label} must be a JSON object`);
  }
  return value as JsonObject;
}

function readJson(filePath: string): JsonObject | null {
  try {
    return parseObject(
      JSON.parse(fs.readFileSync(filePath, "utf-8")),
      filePath,
    );
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    if (error instanceof SyntaxError) {
      throw new Error(`Invalid JSON in ${filePath}; refusing to replace it`);
    }
    throw error;
  }
}

function featureValue(
  document: JsonObject,
  key: string,
  label: string,
): boolean {
  const value = parseObject(document[key], `${label}.${key}`);
  if (typeof value.enabled !== "boolean") {
    throw new Error(`${label}.${key}.enabled must be a boolean`);
  }
  return value.enabled;
}

function validateSelection(
  document: JsonObject,
  label: string,
): OptionalFeaturesSelection {
  if (document.schema_version !== 1) {
    throw new Error(`Unsupported ${label} schema; refusing to replace it`);
  }
  const agentMemory = featureValue(document, "agent_memory", label);
  const herdrMcp = featureValue(document, "herdr_mcp", label);
  if (herdrMcp && !agentMemory) {
    throw new Error(`${label} enables Herdr MCP while AgentMemory is disabled`);
  }
  return { agentMemory, herdrMcp };
}

function selectionDocument(
  existing: JsonObject | null,
  selection: OptionalFeaturesSelection,
): JsonObject {
  const document: JsonObject = existing
    ? { ...existing }
    : { schema_version: 1 };
  document.schema_version = 1;
  const memory =
    document.agent_memory === undefined
      ? {}
      : parseObject(document.agent_memory, "agent_memory");
  const herdr =
    document.herdr_mcp === undefined
      ? {}
      : parseObject(document.herdr_mcp, "herdr_mcp");
  document.agent_memory = { ...memory, enabled: selection.agentMemory };
  document.herdr_mcp = { ...herdr, enabled: selection.herdrMcp };
  return document;
}

function readLegacySelection(cwd: string): OptionalFeaturesSelection {
  let agentMemory = false;
  const configPath = path.join(cwd, ".codex/agent-memory.json");
  const config = readJson(configPath);
  if (config && typeof config.enabled === "boolean")
    agentMemory = config.enabled;

  let herdrMcp = false;
  try {
    const codexConfig = fs.readFileSync(
      path.join(cwd, ".codex/config.toml"),
      "utf-8",
    );
    herdrMcp = codexConfig.includes(HERDR_MCP_CONFIG_MARKER);
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  return { agentMemory, herdrMcp: herdrMcp && agentMemory };
}

function explicitValue(
  positive: boolean | undefined,
  negative: boolean | undefined,
  label: string,
): boolean | undefined {
  if (positive === true && negative === true) {
    throw new Error(`Use only one of --${label} and --no-${label}`);
  }
  if (positive === true) return true;
  if (negative === true) return false;
  return undefined;
}

export function loadOptionalFeatures(cwd: string): OptionalFeaturesSelection {
  const filePath = path.join(cwd, OPTIONAL_FEATURES_PATH);
  const document = readJson(filePath);
  if (document === null) return readLegacySelection(cwd);
  return validateSelection(document, filePath);
}

export function saveOptionalFeatures(
  cwd: string,
  selection: OptionalFeaturesSelection,
): void {
  if (selection.herdrMcp && !selection.agentMemory) {
    throw new Error("Herdr MCP requires AgentMemory to be enabled");
  }
  const filePath = path.join(cwd, OPTIONAL_FEATURES_PATH);
  const existing = readJson(filePath);
  if (existing !== null) validateSelection(existing, filePath);
  const document = selectionDocument(existing, selection);
  const validated = validateSelection(document, filePath);
  if (
    validated.agentMemory !== selection.agentMemory ||
    validated.herdrMcp !== selection.herdrMcp
  ) {
    throw new Error("Optional feature selection failed validation");
  }
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  writeFileAtomic(filePath, `${JSON.stringify(document, null, 2)}\n`);
}

export async function resolveOptionalFeatures(
  cwd: string,
  options: OptionalFeatureOptions,
  prompt?: OptionalFeaturesPrompt,
): Promise<OptionalFeaturesSelection> {
  const filePath = path.join(cwd, OPTIONAL_FEATURES_PATH);
  const existingDocument = readJson(filePath);
  const existing = existingDocument
    ? validateSelection(existingDocument, filePath)
    : readLegacySelection(cwd);
  const isExistingProject = fs.existsSync(path.join(cwd, ".trellis"));
  const interactive = !options.yes && process.stdin.isTTY === true;
  const memoryOverride =
    options.noMemory === true
      ? explicitValue(options.memory, true, "memory")
      : (options.memory ?? undefined);
  const herdrOverride =
    options.noHerdrMcp === true
      ? explicitValue(options.herdrMcp, true, "herdr-mcp")
      : (options.herdrMcp ?? undefined);

  let agentMemory =
    memoryOverride ?? (isExistingProject ? existing.agentMemory : false);
  let herdrMcp =
    herdrOverride ?? (isExistingProject ? existing.herdrMcp : false);

  if (memoryOverride === undefined && !isExistingProject && interactive) {
    if (!prompt)
      throw new Error("Interactive optional feature prompt is unavailable");
    agentMemory = await prompt("Enable AgentMemory for this project?", false);
  }
  if (
    herdrOverride === undefined &&
    agentMemory &&
    (!isExistingProject || memoryOverride !== undefined) &&
    interactive
  ) {
    if (!prompt)
      throw new Error("Interactive optional feature prompt is unavailable");
    herdrMcp = await prompt(
      "Enable the experimental Herdr MCP integration?",
      false,
    );
  }
  if (!agentMemory && herdrOverride === true) {
    throw new Error(
      "--herdr-mcp requires AgentMemory; enable memory or remove --herdr-mcp",
    );
  }
  if (!agentMemory) herdrMcp = false;

  return { agentMemory, herdrMcp };
}
