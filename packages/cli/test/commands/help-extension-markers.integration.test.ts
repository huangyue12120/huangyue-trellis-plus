import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Command } from "commander";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { configureDistributionHelp } from "../../src/cli/help-provenance.js";

const CLI_BIN = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../bin/trellis.js",
);

const HELP_LEGEND =
  "[+] Added in this distribution   [~] Modified from upstream";

const COMMAND_CASES = [
  ["init", "[~]", "Initialize trellis in the current project"],
  [
    "update",
    "[~]",
    "Update trellis configuration and commands to latest version",
  ],
  [
    "diagnose",
    "[+]",
    "Inspect project, release, platform, template, and memory state",
  ],
  [
    "disable",
    "[+]",
    "Disable supported Trellis hooks and automatic update notices",
  ],
  [
    "enable",
    "[+]",
    "Enable supported Trellis hooks and automatic update notices",
  ],
  ["rollback", "[+]", "Restore the latest successful Trellis release backup"],
  ["upgrade", "", "Upgrade the global Trellis CLI package"],
  [
    "uninstall",
    "[~]",
    "Remove all trellis files (managed platform files + .trellis/) from this project",
  ],
  [
    "ablate",
    "",
    "Temporarily remove all project Trellis surfaces with an external recovery transaction",
  ],
  ["restore", "", "Restore the exact project state saved by `trellis ablate`"],
  [
    "mem",
    "",
    "Search/recall AI conversation history across Claude Code, Codex, OpenCode, Pi (run 'trellis mem help' for subcommands and flags)",
  ],
  [
    "workflow",
    "[~]",
    "List or switch the project's .trellis/workflow.md template (bundled native by default)",
  ],
  [
    "platforms",
    "",
    "Show which AI platforms are configured (active) in the current project",
  ],
  [
    "channel",
    "",
    "Multi-agent collaboration runtime — spawn / coordinate / interrupt worker agents through a shared event log",
  ],
] as const;

function runCli(cwd: string, args: string[], columns?: string) {
  return spawnSync(process.execPath, [CLI_BIN, ...args], {
    cwd,
    encoding: "utf-8",
    timeout: 30_000,
    env: {
      ...process.env,
      NO_COLOR: "1",
      FORCE_COLOR: undefined,
      COLUMNS: columns,
    },
  });
}

function normalized(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

describe("distribution help metadata", () => {
  it("does not change identifiers, descriptions, aliases, options, or dispatch", () => {
    const program = new Command().name("trellis");
    let receivedValue: string | undefined;
    const command = program
      .command("diagnose")
      .alias("inspect")
      .description("Inspect local state")
      .option("--format <value>", "Output format")
      .action((options: { format?: string }) => {
        receivedValue = options.format;
      });
    const originalOptions = [...command.options];
    configureDistributionHelp(program);

    expect(command.name()).toBe("diagnose");
    expect(command.description()).toBe("Inspect local state");
    expect(command.aliases()).toEqual(["inspect"]);
    expect(command.options).toEqual(originalOptions);
    expect(program.helpInformation()).toContain("[+] Inspect local state");
    program.parse(["inspect", "--format", "json"], { from: "user" });
    expect(receivedValue).toBe("json");
  });

  it("does not classify nested names that happen to match top-level commands", () => {
    const program = new Command().name("trellis");
    configureDistributionHelp(program);
    const parent = program.command("channel").description("Worker runtime");
    parent.command("init").description("Create channel state");

    expect(parent.helpInformation()).toContain("Create channel state");
    expect(parent.helpInformation()).not.toContain("[~]");
    expect(parent.helpInformation()).not.toContain("[+]");
    expect(parent.helpInformation()).not.toContain(HELP_LEGEND);
  });

  it("preserves existing help summary customization and handles narrow layout", () => {
    const program = new Command().name("trellis");
    program.configureHelp({ helpWidth: 44 });
    program
      .command("init")
      .description("Initialize project configuration")
      .summary("Initialize project settings without changing command metadata");
    configureDistributionHelp(program);

    const help = program.helpInformation();
    expect(normalized(help)).toContain(
      "[~] Initialize project settings without changing command metadata",
    );
    expect(help).not.toContain("Initialize project configuration");
    expect(program.commands[0]?.description()).toBe(
      "Initialize project configuration",
    );
  });
});

describe("trellis help extension markers", () => {
  let tmpDir: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-help-markers-"));
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it("renders identical root help routes with one ASCII legend", () => {
    const explicitHelp = runCli(tmpDir, ["help"]);
    const helpOption = runCli(tmpDir, ["--help"]);

    expect(explicitHelp.status).toBe(0);
    expect(helpOption.status).toBe(0);
    expect(explicitHelp.stderr).toBe("");
    expect(helpOption.stderr).toBe("");
    expect(explicitHelp.stdout).toBe(helpOption.stdout);
    expect(explicitHelp.stdout.split(HELP_LEGEND)).toHaveLength(2);
    expect(explicitHelp.stdout).not.toContain(String.fromCharCode(27));
    expect(explicitHelp.stdout).not.toMatch(/[\u3400-\u9fff]/u);
  });

  it.each(COMMAND_CASES)(
    "%s preserves its original description and audited marker",
    (commandName, marker, description) => {
      const result = runCli(tmpDir, ["help"]);
      expect(result.status).toBe(0);
      const commandLine = result.stdout
        .split("\n")
        .find((line) => new RegExp(`^  ${commandName}(?:\\s|\\[)`).test(line));
      expect(commandLine).toBeDefined();
      expect(normalized(result.stdout)).toContain(
        marker === "" ? description : `${marker} ${description}`,
      );
      if (marker === "") {
        expect(commandLine).not.toMatch(/\[[+~]\]/u);
      } else {
        expect(commandLine).toContain(marker);
      }
    },
  );

  it("preserves root command order and leaves generated help unclassified", () => {
    const result = runCli(tmpDir, ["--help"]);
    expect(result.status).toBe(0);
    const names = result.stdout
      .split("\n")
      .filter((line) => /^ {2}[a-z]/u.test(line))
      .map((line) => line.trim().split(/[ [<]/u)[0]);

    expect(names).toEqual([
      ...COMMAND_CASES.map(([commandName]) => commandName),
      "help",
    ]);
    const helpLine = result.stdout
      .split("\n")
      .find((line) => /^ {2}help(?:\s|\[)/u.test(line));
    expect(helpLine).not.toMatch(/\[[+~]\]/u);
  });

  it.each(["init", "update", "mem", "channel"])(
    "%s nested help keeps native descriptions and no root legend",
    (commandName) => {
      const result = runCli(tmpDir, [commandName, "--help"]);
      expect(result.status).toBe(0);
      expect(result.stdout).not.toContain(HELP_LEGEND);
      expect(result.stdout).not.toContain("[+]");
      expect(result.stdout).not.toContain("[~]");
    },
  );

  it("keeps narrow piped help legible without relying on colors", () => {
    const result = runCli(tmpDir, ["--help"], "44");
    expect(result.status).toBe(0);
    expect(result.stdout).toContain(HELP_LEGEND);
    expect(result.stdout).toMatch(/init[^\n]*\[~\]/u);
    expect(result.stdout).toMatch(/diagnose[^\n]*\[\+\]/u);
    expect(result.stdout).not.toContain(String.fromCharCode(27));
  });

  it("does not turn a display marker into a command identifier", () => {
    const result = runCli(tmpDir, ["[+]diagnose"]);
    expect(result.status).not.toBe(0);
    expect(result.stderr).toContain("unknown command");
    expect(fs.readdirSync(tmpDir)).toEqual([]);
  });

  it("keeps an ordinary unmarked command executable through the binary", () => {
    const result = runCli(tmpDir, ["platforms", "--json"]);
    expect(result.status).toBe(0);
    expect(JSON.parse(result.stdout)).toEqual({ platforms: [] });
    expect(fs.readdirSync(tmpDir)).toEqual([]);
  });
});
