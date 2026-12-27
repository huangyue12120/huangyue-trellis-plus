import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  collectPlatformTemplates,
  configurePlatform,
} from "../../src/configurators/index.js";
import { setWriteMode } from "../../src/utils/file-writer.js";

const MEMORY_SKILL_PATH = ".agent/skills/trellis-antigravity-memory/SKILL.md";

describe("Antigravity explicit-memory skill collection", () => {
  let root: string;

  beforeEach(() => {
    root = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-antigravity-"));
    setWriteMode("force");
  });

  afterEach(() => {
    setWriteMode("ask");
    fs.rmSync(root, { recursive: true, force: true });
  });

  it("ships the explicit skill through init and update collection without enabling config or hooks", async () => {
    const userWorkflow = path.join(root, ".agent/workflows/custom.md");
    const userSkill = path.join(root, ".agent/skills/custom/SKILL.md");
    fs.mkdirSync(path.dirname(userWorkflow), { recursive: true });
    fs.mkdirSync(path.dirname(userSkill), { recursive: true });
    fs.writeFileSync(userWorkflow, "# User workflow\n");
    fs.writeFileSync(userSkill, "# User skill\n");

    const collected = collectPlatformTemplates("antigravity");
    const expected = collected?.get(MEMORY_SKILL_PATH);
    expect(expected).toBeDefined();
    expect(expected).not.toContain("{{PYTHON_CMD}}");
    expect(expected).toContain("agent_memory.antigravity_cli");

    await configurePlatform("antigravity", root);
    const writtenPath = path.join(root, ...MEMORY_SKILL_PATH.split("/"));
    expect(fs.readFileSync(writtenPath, "utf-8")).toBe(expected);
    expect(fs.readFileSync(userWorkflow, "utf-8")).toBe("# User workflow\n");
    expect(fs.readFileSync(userSkill, "utf-8")).toBe("# User skill\n");
    expect(fs.existsSync(path.join(root, ".trellis/agent-memory-antigravity.json"))).toBe(false);
    expect(fs.existsSync(path.join(root, ".agents/hooks.json"))).toBe(false);

    await configurePlatform("antigravity", root);
    expect(fs.readFileSync(writtenPath, "utf-8")).toBe(expected);
    expect(collectPlatformTemplates("antigravity")?.get(MEMORY_SKILL_PATH)).toBe(expected);
  });
});
