import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import inquirer from "inquirer";
import { execSync } from "node:child_process";
import { init } from "../../src/commands/init.js";

const transcript = vi.hoisted(() => ({
  events: [] as string[],
}));

vi.mock("figlet", () => ({
  default: { textSync: vi.fn(() => "TRELLIS-PROMPT-ORDER") },
}));

vi.mock("inquirer", () => ({
  default: { prompt: vi.fn() },
}));

vi.mock("node:readline", () => ({
  default: {
    createInterface: vi.fn(() => ({
      question: (message: string, answer: (value: string) => void) => {
        transcript.events.push(message);
        answer("alice");
      },
      close: vi.fn(),
    })),
  },
}));

vi.mock("node:child_process", () => ({
  execSync: vi.fn(),
}));

vi.mock("giget", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  return {
    downloadTemplate: vi.fn(
      async (_source: string, options: { dir: string }) => {
        fs.mkdirSync(options.dir, { recursive: true });
        fs.writeFileSync(path.join(options.dir, "index.md"), "# Remote spec\n");
      },
    ),
  };
});

describe("init native and extension prompt order", () => {
  let projectRoot: string;
  let stdinTtyDescriptor: PropertyDescriptor | undefined;

  beforeEach(() => {
    projectRoot = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-init-order-"));
    stdinTtyDescriptor = Object.getOwnPropertyDescriptor(
      process.stdin,
      "isTTY",
    );
    Object.defineProperty(process.stdin, "isTTY", {
      configurable: true,
      value: true,
    });
    transcript.events.length = 0;
    vi.spyOn(process, "cwd").mockReturnValue(projectRoot);
    vi.spyOn(console, "log").mockImplementation((...values: unknown[]) => {
      transcript.events.push(values.map(String).join(" "));
    });
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.mocked(execSync).mockImplementation(((command: string) =>
      command.endsWith("--version")
        ? "Python 3.11.12"
        : "") as typeof execSync);
    vi.mocked(inquirer.prompt).mockReset();
    vi.mocked(inquirer.prompt).mockImplementation(((questions: unknown) => {
      const question = (questions as { name: string; message: string }[])[0];
      transcript.events.push(question.message);
      if (question.name === "tools")
        return Promise.resolve({ tools: ["claude", "codex"] });
      if (question.name === "withStatusline")
        return Promise.resolve({ withStatusline: false });
      if (question.name === "answer") return Promise.resolve({ answer: false });
      throw new Error(`Unexpected prompt: ${question.message}`);
    }) as typeof inquirer.prompt);
  });

  afterEach(() => {
    if (stdinTtyDescriptor) {
      Object.defineProperty(process.stdin, "isTTY", stdinTtyDescriptor);
    } else {
      Reflect.deleteProperty(process.stdin, "isTTY");
    }
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    fs.rmSync(projectRoot, { recursive: true, force: true });
  });

  function expectOrdered(messages: string[]): void {
    let previousIndex = -1;
    for (const message of messages) {
      const index = transcript.events.findIndex((event) =>
        event.includes(message),
      );
      expect(index, message).toBeGreaterThan(previousIndex);
      previousIndex = index;
    }
  }

  function readSelection(): unknown {
    return JSON.parse(
      fs.readFileSync(
        path.join(projectRoot, ".trellis/optional-features.json"),
        "utf-8",
      ),
    );
  }

  it("preserves the banner, readline identity and native questions before memory consent", async () => {
    await init({});

    expectOrdered([
      "TRELLIS-PROMPT-ORDER",
      "Trellis supports team collaboration",
      "Your name: ",
      "Select AI tools to configure:",
      "Install Trellis statusLine",
      "Enable AgentMemory",
      "Creating workflow structure",
    ]);
    expect(
      transcript.events.some((event) => event.includes("experimental Herdr")),
    ).toBe(false);
    expect(readSelection()).toMatchObject({
      agent_memory: { enabled: false },
      herdr_mcp: { enabled: false },
    });
    expect(
      fs.readFileSync(path.join(projectRoot, ".codex/config.toml"), "utf-8"),
    ).not.toContain("[mcp_servers.trellis_herdr]");
  });

  it("asks Herdr once after memory consent and configures the selected features", async () => {
    vi.mocked(inquirer.prompt).mockImplementation(((questions: unknown) => {
      const question = (questions as { name: string; message: string }[])[0];
      transcript.events.push(question.message);
      if (question.name === "tools")
        return Promise.resolve({ tools: ["codex"] });
      return Promise.resolve({ answer: true });
    }) as typeof inquirer.prompt);

    await init({});

    expectOrdered([
      "TRELLIS-PROMPT-ORDER",
      "Your name: ",
      "Select AI tools",
      "Enable AgentMemory",
      "experimental Herdr",
      "Creating workflow structure",
    ]);
    expect(
      transcript.events.filter((event) => event.includes("experimental Herdr")),
    ).toHaveLength(1);
    expect(readSelection()).toMatchObject({
      agent_memory: { enabled: true },
      herdr_mcp: { enabled: true },
    });
    expect(
      fs.readFileSync(path.join(projectRoot, ".codex/config.toml"), "utf-8"),
    ).toContain("[mcp_servers.trellis_herdr]");
  });

  it.each([{ yes: true }, { tty: false }])(
    "keeps optional features default-off without interactive consent: %j",
    async ({ yes, tty }) => {
      if (tty === false)
        Object.defineProperty(process.stdin, "isTTY", { value: false });

      await init({ yes, user: "alice", codex: true });

      expect(inquirer.prompt).not.toHaveBeenCalled();
      expect(readSelection()).toMatchObject({
        agent_memory: { enabled: false },
        herdr_mcp: { enabled: false },
      });
    },
  );

  it("exits on an empty native tool selection without extension prompts or writes", async () => {
    vi.mocked(inquirer.prompt).mockImplementation(((questions: unknown) => {
      const question = (questions as { message: string }[])[0];
      transcript.events.push(question.message);
      return Promise.resolve({ tools: [] });
    }) as typeof inquirer.prompt);

    await init({});

    expect(
      transcript.events.some((event) => event.includes("Enable AgentMemory")),
    ).toBe(false);
    expect(fs.readdirSync(projectRoot)).toEqual([]);
  });

  it("retains fresh-project consent after monorepo templates create .trellis", async () => {
    fs.writeFileSync(
      path.join(projectRoot, "pnpm-workspace.yaml"),
      "packages:\n  - 'packages/*'\n",
    );
    for (const name of ["core", "ui"]) {
      const packageRoot = path.join(projectRoot, "packages", name);
      fs.mkdirSync(packageRoot, { recursive: true });
      fs.writeFileSync(
        path.join(packageRoot, "package.json"),
        JSON.stringify({ name }),
      );
    }
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        text: () =>
          Promise.resolve(
            JSON.stringify({
              version: 1,
              templates: [
                { id: "example", type: "spec", name: "Example", path: "spec" },
              ],
            }),
          ),
      }),
    );
    vi.mocked(inquirer.prompt).mockImplementation(((questions: unknown) => {
      const question = (questions as { name: string; message: string }[])[0];
      transcript.events.push(question.message);
      if (question.name === "useMonorepo")
        return Promise.resolve({ useMonorepo: true });
      if (question.name === "specSource")
        return Promise.resolve({ specSource: "remote" });
      if (question.name === "templateId")
        return Promise.resolve({ templateId: "example" });
      if (question.name === "action")
        return Promise.resolve({ action: "skip" });
      if (question.name === "answer") {
        expect(
          fs.existsSync(path.join(projectRoot, ".trellis/spec/core/index.md")),
        ).toBe(true);
        return Promise.resolve({ answer: false });
      }
      throw new Error(`Unexpected prompt: ${question.message}`);
    }) as typeof inquirer.prompt);

    await init({ codex: true, registry: "gitlab:local/registry/marketplace" });

    expectOrdered([
      "Your name: ",
      "Enable monorepo mode?",
      "Select template for core:",
      "Select template for ui:",
      "Enable AgentMemory",
      "Creating workflow structure",
    ]);
    expect(
      transcript.events.filter((event) => event.includes("Enable AgentMemory")),
    ).toHaveLength(1);
  });

  it("preserves existing consent without new questions on forced full reinit", async () => {
    await init({ yes: true, codex: true, user: "alice", memory: true });
    transcript.events.length = 0;
    vi.mocked(inquirer.prompt).mockClear();

    await init({ force: true, codex: true, user: "alice" });

    expect(inquirer.prompt).not.toHaveBeenCalled();
    expect(readSelection()).toMatchObject({ agent_memory: { enabled: true } });
  });

  it("keeps the reinit menu and native platform prompts ahead of explicit extension consent", async () => {
    await init({ yes: true, codex: true, user: "alice" });
    transcript.events.length = 0;
    vi.mocked(inquirer.prompt).mockImplementation(((questions: unknown) => {
      const question = (questions as { name: string; message: string }[])[0];
      transcript.events.push(question.message);
      if (question.name === "action")
        return Promise.resolve({ action: "add-platform" });
      if (question.name === "tools")
        return Promise.resolve({ tools: ["claude"] });
      if (question.name === "withStatusline")
        return Promise.resolve({ withStatusline: false });
      if (question.name === "answer") return Promise.resolve({ answer: false });
      throw new Error(`Unexpected prompt: ${question.message}`);
    }) as typeof inquirer.prompt);

    await init({ memory: true });

    expectOrdered([
      "TRELLIS-PROMPT-ORDER",
      "Trellis is already initialized",
      "Select platforms to add:",
      "Install Trellis statusLine",
      "experimental Herdr",
    ]);
    expect(
      transcript.events.filter((event) => event.includes("experimental Herdr")),
    ).toHaveLength(1);
  });

  it("keeps reinit developer input ahead of explicit extension consent", async () => {
    await init({ yes: true, codex: true, user: "alice" });
    transcript.events.length = 0;
    vi.mocked(inquirer.prompt).mockImplementation(((questions: unknown) => {
      const question = (questions as { name: string; message: string }[])[0];
      transcript.events.push(question.message);
      if (question.name === "action")
        return Promise.resolve({ action: "add-developer" });
      if (question.name === "answer") return Promise.resolve({ answer: false });
      throw new Error(`Unexpected prompt: ${question.message}`);
    }) as typeof inquirer.prompt);

    await init({ memory: true });

    expectOrdered([
      "TRELLIS-PROMPT-ORDER",
      "Trellis is already initialized",
      "Your name: ",
      "experimental Herdr",
    ]);
  });

  it("honors explicit feature flags without inserting extra questions", async () => {
    await init({ memory: true, herdrMcp: true });

    expectOrdered([
      "TRELLIS-PROMPT-ORDER",
      "Your name: ",
      "Select AI tools to configure:",
      "Install Trellis statusLine",
      "Creating workflow structure",
    ]);
    expect(
      transcript.events.some((event) => event.includes("Enable AgentMemory")),
    ).toBe(false);
    expect(
      transcript.events.some((event) => event.includes("experimental Herdr")),
    ).toBe(false);
    expect(readSelection()).toMatchObject({
      agent_memory: { enabled: true },
      herdr_mcp: { enabled: true },
    });
  });
});
