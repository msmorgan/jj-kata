import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pluginRoot = path.resolve(__dirname, "../..");
const skillsDir = path.join(pluginRoot, "skills");
const sessionStartHook = path.join(pluginRoot, "hooks", "session_start.py");

function extractAndStripFrontmatter(content) {
  const match = content.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/);
  if (!match) return { frontmatter: {}, content };

  const frontmatterStr = match[1];
  const body = match[2];
  const frontmatter = {};
  let lastKey = null;

  for (const rawLine of frontmatterStr.split("\n")) {
    const line = rawLine.replace(/\r$/, "");
    const colonIdx = line.indexOf(":");
    if (colonIdx > 0 && !/^\s/.test(line)) {
      const key = line.slice(0, colonIdx).trim();
      const value = line.slice(colonIdx + 1).trim();
      frontmatter[key] = /^(>[+-]?|\|[+-]?)$/.test(value) ? "" : value;
      lastKey = key;
    } else if (lastKey !== null && line.trim() !== "") {
      frontmatter[lastKey] = `${frontmatter[lastKey]} ${line.trim()}`.trim();
    }
  }

  for (const key of Object.keys(frontmatter)) {
    frontmatter[key] = frontmatter[key].replace(/^(["'])([\s\S]*)\1$/, "$2");
  }

  return { frontmatter, content: body };
}

function loadSkills() {
  const skills = [];
  if (!fs.existsSync(skillsDir)) return skills;
  for (const entry of fs.readdirSync(skillsDir, { withFileTypes: true })) {
    if (!entry.isDirectory() || entry.name.startsWith(".")) continue;
    const skillPath = path.join(skillsDir, entry.name, "SKILL.md");
    if (!fs.existsSync(skillPath)) continue;
    const { frontmatter, content } = extractAndStripFrontmatter(
      fs.readFileSync(skillPath, "utf8"),
    );
    skills.push({
      id: entry.name,
      name: frontmatter.name || entry.name,
      ...(frontmatter.description ? { description: frontmatter.description } : {}),
      path: skillPath,
      content,
    });
  }
  return skills;
}

function runOrientation(cwd) {
  try {
    const res = spawnSync("python3", [sessionStartHook], {
      cwd,
      input: JSON.stringify({ hook_event_name: "SessionStart", cwd }),
      encoding: "utf8",
      timeout: 10_000,
    });
    return res.status === 0 && typeof res.stdout === "string" ? res.stdout.trim() : "";
  } catch {
    return "";
  }
}

export const JjKataPlugin = async ({ directory }) => {
  const cwd = directory || process.cwd();
  const orientedSessions = new Map();

  return {
    config: async (config) => {
      if (Array.isArray(config.skills)) return;
      config.skills = config.skills || {};
      config.skills.paths = config.skills.paths || [];
      if (!config.skills.paths.includes(skillsDir)) {
        config.skills.paths.push(skillsDir);
      }
    },
    "experimental.chat.system.transform": async (input, output) => {
      const sessionID = input?.sessionID || "opencode";
      if (!orientedSessions.has(sessionID)) {
        orientedSessions.set(sessionID, runOrientation(cwd));
      }
      const orientation = orientedSessions.get(sessionID);
      if (orientation) {
        output.system.push(orientation);
      }
    },
  };
};

async function setup(ctx) {
  if (
    !ctx ||
    !ctx.skill ||
    typeof ctx.skill.transform !== "function" ||
    !ctx.session ||
    typeof ctx.session.hook !== "function"
  ) {
    return;
  }

  const defaultCwd = ctx.location?.directory || process.cwd();
  const orientedSessions = new Map();

  try {
    const skills = loadSkills();
    await ctx.skill.transform((draft) => {
      for (const skill of skills) {
        try {
          draft.add(skill);
        } catch (err) {
          console.error(`[jj-kata] skill "${skill.id}" rejected by host:`, err);
        }
      }
    });
  } catch (err) {
    console.error("[jj-kata] skill registration failed:", err);
  }

  try {
    await ctx.session.hook("context", (event) => {
      try {
        const sessionID = event.sessionID || "opencode";
        if (!orientedSessions.has(sessionID)) {
          orientedSessions.set(sessionID, runOrientation(defaultCwd));
        }
        const orientation = orientedSessions.get(sessionID);
        if (orientation) {
          event.system.push({ type: "text", text: orientation });
        }
      } catch (err) {
        console.error("[jj-kata] context hook failed:", err);
      }
    });
  } catch (err) {
    console.error("[jj-kata] session hook registration failed:", err);
  }
}

export default {
  id: "jj-kata",
  server: JjKataPlugin,
  setup,
};
