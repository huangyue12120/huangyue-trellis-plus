import type { Command } from "commander";

const COMMAND_MARKERS = new Map([
  ["diagnose", "[+]"],
  ["disable", "[+]"],
  ["enable", "[+]"],
  ["rollback", "[+]"],
  ["init", "[~]"],
  ["update", "[~]"],
  ["uninstall", "[~]"],
  ["workflow", "[~]"],
]);

const HELP_LEGEND =
  "[+] Added in this distribution   [~] Modified from upstream";

export function configureDistributionHelp(program: Command): void {
  const originalHelp = program.createHelp();
  program.configureHelp({
    subcommandDescription(command: Command): string {
      const description = originalHelp.subcommandDescription(command);
      const marker =
        command.parent === program
          ? COMMAND_MARKERS.get(command.name())
          : undefined;
      return marker === undefined ? description : `${marker} ${description}`;
    },
  });
  program.addHelpText("after", `\n${HELP_LEGEND}`);
}
