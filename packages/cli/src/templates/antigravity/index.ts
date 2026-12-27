import { createTemplateReader } from "../template-utils.js";

const { readTemplate } = createTemplateReader(import.meta.url);

export const getMemorySkill = (): string =>
  readTemplate("skills/trellis-antigravity-memory/SKILL.md");
