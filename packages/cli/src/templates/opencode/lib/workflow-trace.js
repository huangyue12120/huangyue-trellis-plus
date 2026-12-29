import fs from "node:fs"
import path from "node:path"
import { homedir } from "node:os"
import { createHash, randomUUID } from "node:crypto"
import { Buffer } from "node:buffer"
import process from "node:process"

const OWNER = "agent-memory-workflow-trace"
const MAX_BYTES = 1024 * 1024
const MAX_RUNS = 20
const COMPONENTS = new Set(["task", "hook", "skill", "tool", "agent", "compact", "memory", "checkpoint", "recovery", "release"])
const STATUSES = new Set(["started", "passed", "failed", "skipped", "not_triggered", "not_delivered", "unknown"])
const SOURCES = new Set(["observed", "synthetic", "host_unavailable"])
const REASONS = new Set(["observed", "completed", "nonzero_exit", "exception", "timeout", "host_unavailable", "missing_terminal", "disabled", "deferred", "unknown"])
const OPERATIONS = new Set(["opencode.debug", "skill.invoke", "tool.invoke", "agent.invoke", "compact.pre", "compact.post", "host.boundary", "trace.run", "unknown"])

function identifier(value) {
  if (typeof value !== "string" || !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value)) throw new Error("Invalid trace identifier")
  return value
}

function safePath(value) {
  const absolute = path.resolve(value.startsWith("~/") ? path.join(homedir(), value.slice(2)) : value)
  let current = absolute
  while (true) {
    try {
      if (fs.lstatSync(current).isSymbolicLink()) throw new Error("Trace symlinks are not allowed")
    } catch (error) {
      if (error.code !== "ENOENT") throw error
    }
    const parent = path.dirname(current)
    if (parent === current) break
    current = parent
  }
  return absolute
}

function worktree() {
  let current = fs.realpathSync(process.cwd())
  while (true) {
    if (fs.existsSync(path.join(current, ".git")) || fs.existsSync(path.join(current, ".trellis"))) return current
    const parent = path.dirname(current)
    if (parent === current) return fs.realpathSync(process.cwd())
    current = parent
  }
}

function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical)
  if (value && typeof value === "object") return Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])]))
  if (typeof value === "bigint") return String(value)
  return value
}

function hash(value) {
  return createHash("sha256").update(JSON.stringify(canonical(value))).digest("hex")
}

function traceState() {
  const mode = process.env.AGENT_MEMORY_TRACE
  const store = process.env.AGENT_MEMORY_TRACE_STORE
  if (!store || mode === "0" || (mode !== undefined && mode !== "1")) return null
  const root = worktree()
  const base = safePath(path.join(safePath(store), "workflow-traces"))
  const relative = path.relative(root, base)
  if (relative === "" || (!relative.startsWith(`..${path.sep}`) && relative !== ".." && !path.isAbsolute(relative))) return null
  const filename = safePath(path.join(base, "config.json"))
  let config = { schema_version: 1, owner: OWNER, enabled: false }
  if (fs.existsSync(filename)) {
    if (!fs.statSync(filename).isFile() || fs.statSync(filename).nlink !== 1 || fs.statSync(filename).size > 4096) return null
    config = JSON.parse(fs.readFileSync(filename, "utf8"))
    if (!config || typeof config !== "object" || config.schema_version !== 1 || config.owner !== OWNER || typeof config.enabled !== "boolean") return null
    if (Object.keys(config).some(key => !["schema_version", "owner", "enabled", "run_id"].includes(key))) return null
    if (config.run_id !== undefined && config.run_id !== null) identifier(config.run_id)
  }
  if (mode !== "1" && !config.enabled) return null
  return { base, root, run: identifier(process.env.AGENT_MEMORY_TRACE_RUN_ID || config.run_id) }
}

function runs(base) {
  return fs.readdirSync(base).filter(name => {
    const filename = safePath(path.join(base, name))
    if (name === "config.json" && fs.statSync(filename).isFile()) return false
    if (name === ".write-lock" && fs.statSync(filename).isDirectory()) return false
    identifier(name)
    if (!fs.statSync(filename).isDirectory()) throw new Error("Unowned trace entry")
    for (const child of fs.readdirSync(filename)) {
      const entry = fs.statSync(safePath(path.join(filename, child)))
      if (child !== "events.jsonl" || !entry.isFile() || entry.nlink !== 1) throw new Error("Unowned or busy trace directory")
    }
    return true
  })
}

export function emitWorkflowTrace(options = {}) {
  let lock
  let locked = false
  try {
    const state = traceState()
    if (!state) return false
    fs.mkdirSync(state.base, { recursive: true, mode: 0o700 })
    lock = safePath(path.join(state.base, ".write-lock"))
    fs.mkdirSync(lock, { mode: 0o700 })
    locked = true
    const directory = safePath(path.join(state.base, state.run))
    if (!fs.existsSync(directory) && runs(state.base).length >= MAX_RUNS) return false
    if (!fs.existsSync(directory)) fs.mkdirSync(directory, { mode: 0o700 })
    const filename = safePath(path.join(directory, "events.jsonl"))
    const size = fs.existsSync(filename) ? fs.statSync(filename).size : 0
    if (size >= MAX_BYTES || (fs.existsSync(filename) && (!fs.statSync(filename).isFile() || fs.statSync(filename).nlink !== 1))) return false
    const parent = Object.hasOwn(options, "parent_event_id") ? options.parent_event_id : process.env.AGENT_MEMORY_TRACE_PARENT_ID
    const scope = {
      project: process.env.AGENT_MEMORY_TRACE_PROJECT_ID || state.root,
      worktree: process.env.AGENT_MEMORY_TRACE_WORKTREE_ID || state.root,
      task: process.env.AGENT_MEMORY_TRACE_TASK_ID || "unknown",
      session: process.env.AGENT_MEMORY_TRACE_SESSION_ID || process.env.CODEX_THREAD_ID || process.env.CLAUDE_CODE_SESSION_ID || "unknown",
      ...options.scope,
    }
    const record = {
      schema_version: 1, run_id: state.run, event_id: identifier(options.event_id || randomUUID()),
      parent_event_id: parent ? identifier(parent) : null,
      timestamp: new Date().toISOString(),
      sequence: size ? fs.readFileSync(filename, "utf8").split("\n").length : 1,
      component: COMPONENTS.has(options.component) ? options.component : "hook",
      operation: OPERATIONS.has(options.operation) ? options.operation : "unknown",
      event_kind: options.event_kind === "span" ? "span" : "observation",
      status: STATUSES.has(options.status) ? options.status : "unknown",
      duration_ms: Number.isFinite(options.duration_ms) ? Math.round(Math.max(0, Math.min(options.duration_ms, 86400000)) * 1000) / 1000 : 0,
      attempt: Number.isSafeInteger(options.attempt) ? Math.max(1, Math.min(options.attempt, 100)) : 1,
      scope_hashes: Object.fromEntries(["project", "worktree", "task", "session"].map(key => [key, hash(scope[key])])),
      input_hash: options.input_value == null ? null : hash(options.input_value),
      output_hash: options.output_value == null ? null : hash(options.output_value),
      reason_code: REASONS.has(options.reason_code) ? options.reason_code : "unknown",
      source: SOURCES.has(options.source) ? options.source : "host_unavailable",
      artifact_refs: [], redaction: "body_free",
    }
    const encoded = Buffer.from(JSON.stringify(record) + "\n")
    if (encoded.length > 4096 || size + encoded.length > MAX_BYTES) return false
    const descriptor = fs.openSync(filename, fs.constants.O_WRONLY | fs.constants.O_APPEND | fs.constants.O_CREAT | (fs.constants.O_NOFOLLOW || 0) | (fs.constants.O_NONBLOCK || 0), 0o600)
    try {
      fs.writeFileSync(descriptor, encoded)
    } finally {
      fs.closeSync(descriptor)
    }
    return true
  } catch {
    return false
  } finally {
    if (locked) {
      try {
        fs.rmdirSync(lock)
      } catch (error) {
        void error
      }
    }
  }
}
