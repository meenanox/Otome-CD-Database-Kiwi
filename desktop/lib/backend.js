// Starts and supervises the existing Python server. Electron owns the process; the server still
// owns the database, jobs, phone listeners and every API.
const { spawn } = require("child_process");
const { EventEmitter } = require("events");
const fs = require("fs");
const path = require("path");
const config = require("./config");

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

class Backend extends EventEmitter {
  constructor({ libraryRoot, readyFile, logFile, port }) {
    super();
    this.libraryRoot = libraryRoot;
    this.readyFile = readyFile;
    this.logFile = logFile;
    this.port = port;
    this.child = null;
    this.log = null;
    this.ready = null;
    this.stopping = false;
  }

  async start() {
    if (this.child) throw new Error("The library server is already running.");
    this.stopping = false;
    this.ready = null;
    fs.mkdirSync(path.dirname(this.readyFile), { recursive: true });
    fs.mkdirSync(path.dirname(this.logFile), { recursive: true });
    fs.rmSync(this.readyFile, { force: true });

    const python = config.pythonExe();
    const script = config.backendScript();
    const addon = path.join(this.libraryRoot, "data", "addons", "python");
    fs.mkdirSync(addon, { recursive: true });
    const env = Object.assign({}, process.env, {
      OTOME_SUPERVISED: "1",
      OTOME_LIBRARY_DIR: this.libraryRoot,
      OTOME_DATA_DIR: path.join(this.libraryRoot, "data"),
      OTOME_JSON_DIR: path.join(this.libraryRoot, "data", "JSONS"),
      OTOME_PYDEPS: addon,
      OTOME_PYTHON: python,
      PYTHONUTF8: "1",
      PYTHONIOENCODING: "utf-8",
      PYTHONUNBUFFERED: "1",
      PYTHONPATH: [addon, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
    });
    delete env.OTOME_RESTARTED;

    this.log = fs.createWriteStream(this.logFile, { flags: "a" });
    this.log.write(`\n[desktop] ${new Date().toISOString()} starting ${python} ${script}\n`);
    let tail = "";
    const args = [script, "--no-browser", "--ready-file", this.readyFile];
    if (this.port) args.push("--port", String(this.port));
    const child = spawn(python, args, {
      cwd: config.backendDir(), env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"],
    });
    this.child = child;
    const writeLog = (chunk) => {
      const text = chunk.toString();
      tail = (tail + text).slice(-6000);
      if (this.log) this.log.write(text);
    };
    child.stdout.on("data", writeLog);
    child.stderr.on("data", writeLog);
    let spawnError = null;
    child.on("error", (err) => { spawnError = err; });
    const exited = new Promise((resolve) => {
      child.once("exit", (code, signal) => resolve({ code, signal }));
    });
    child.on("exit", (code, signal) => {
      if (this.log) { this.log.end(`\n[desktop] server exited (${code}${signal ? `, ${signal}` : ""})\n`); this.log = null; }
      if (this.child === child) this.child = null;
      this.ready = null;
      this.emit("exit", { code, signal, stopping: this.stopping });
    });

    const deadline = Date.now() + 60000;
    try {
      while (Date.now() < deadline) {
        if (spawnError) throw new Error(`Could not start the bundled Python: ${spawnError.message}`);
        const ended = await Promise.race([exited, sleep(150).then(() => null)]);
        if (ended) {
          throw new Error(
            `The library server stopped before it was ready (exit ${ended.code}).\n${tail.trim().slice(-1500)}`);
        }
        if (fs.existsSync(this.readyFile)) {
          let ready = null;
          try { ready = JSON.parse(fs.readFileSync(this.readyFile, "utf8")); } catch { /* still being written */ }
          if (ready && ready.url) {
            try {
              const res = await fetch(ready.url, { signal: AbortSignal.timeout(1500) });
              if (res.ok) {
                this.ready = ready;
                return ready;
              }
            } catch { /* not accepting requests yet */ }
          }
        }
      }
      throw new Error(`The library server did not answer within 60 seconds.\n${tail.trim().slice(-1500)}`);
    } catch (err) {
      if (this.child === child) {
        this.stopping = true;
        try { child.kill(); } catch { /* ignore */ }
      }
      throw err;
    }
  }

  stop() {
    this.stopping = true;
    if (this.child) {
      try { this.child.kill(); } catch { /* already gone */ }
    }
  }

  async fetchJson(route, timeoutMs = 2500) {
    if (!this.ready || !this.ready.url) return null;
    try {
      const res = await fetch(new URL(route, this.ready.url), { signal: AbortSignal.timeout(timeoutMs) });
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }
}

module.exports = { Backend };
