import { AI_TOOLS } from "../types/ai-tools.js";
import { getMemorySkill } from "../templates/antigravity/index.js";
import { collectBothTemplates, resolvePlaceholders } from "./shared.js";

/**
 * The Antigravity file set — written at init and diffed by `trellis update`.
 * - workflows/ — start + finish-work as slash commands
 * - skills/trellis-{name}/SKILL.md — auto-triggered skills from `common/skills/`
 */
export function collectAntigravityTemplates(): Map<string, string> {
  const files = collectBothTemplates(
    AI_TOOLS.antigravity.templateContext,
    (n) => `.agent/workflows/${n}.md`,
    ".agent/skills",
  );
  files.set(
    ".agent/skills/trellis-antigravity-memory/SKILL.md",
    resolvePlaceholders(getMemorySkill(), AI_TOOLS.antigravity.templateContext),
  );
  return files;
}
