import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  configureCodex,
  preserveHerdrMcpConfig,
} from "../../src/configurators/codex.js";
import { setWriteMode } from "../../src/utils/file-writer.js";

describe("Codex optional feature configuration", () => {
  let root: string;

  beforeEach(() => {
    root = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-codex-features-"));
    fs.mkdirSync(path.join(root, ".codex"));
    setWriteMode("force");
  });

  afterEach(() => {
    setWriteMode("ask");
    fs.rmSync(root, { recursive: true, force: true });
  });

  it.each([false, true])(
    "applies the desired template while preserving user MCP servers with Herdr %s",
    (enabled) => {
      const configPath = path.join(root, ".codex/config.toml");
      const userServer =
        '[mcp_servers.custom]\ncommand = "custom-mcp"\n\n[mcp_servers.custom.env]\nMODE = "local"\n';
      fs.writeFileSync(configPath, `old_template = true\n\n${userServer}`);
      const files = new Map([[".codex/config.toml", "new_template = true\n"]]);

      preserveHerdrMcpConfig(root, files, enabled);
      const updated = files.get(".codex/config.toml") ?? "";
      expect(updated).toContain("new_template = true");
      expect(updated).not.toContain("old_template");
      expect(updated).toContain(userServer.trimEnd());
      expect(updated.includes("[mcp_servers.trellis_herdr]")).toBe(enabled);
      if (enabled) {
        expect(updated).toContain(
          `"--project-root", ${JSON.stringify(path.resolve(root))}`,
        );
        expect(updated).toContain(
          `PYTHONPATH = ${JSON.stringify(path.join(path.resolve(root), ".trellis/scripts"))}`,
        );
        expect(updated).not.toContain('"--project-root", "."');
      }

      fs.writeFileSync(configPath, updated);
      preserveHerdrMcpConfig(root, files, enabled);
      expect(files.get(".codex/config.toml")).toBe(updated);
    },
  );

  it.each([
    "[mcp_servers.trellis_herdr]",
    '[mcp_servers."trellis_herdr"]',
    "['mcp_servers'.'trellis_herdr']",
  ])("rejects an unowned server table %s without writes", async (header) => {
    const configPath = path.join(root, ".codex/config.toml");
    const original = `${header}\ncommand = "user-owned-server"\n`;
    fs.writeFileSync(configPath, original);

    await expect(
      configureCodex(root, {
        agentMemoryEnabled: true,
        herdrMcpEnabled: true,
      }),
    ).rejects.toThrow(/unmanaged.*trellis_herdr|trellis_herdr.*unmanaged/i);
    expect(fs.readFileSync(configPath, "utf-8")).toBe(original);
    expect(fs.readdirSync(path.join(root, ".codex"))).toEqual(["config.toml"]);
  });
});
