// Per-user desktop settings and the program/library folders.
// Program files are read-only as far as the library is concerned.
const { app } = require("electron");
const fs = require("fs");
const path = require("path");

function repoRoot() {
  return path.resolve(__dirname, "..", "..");
}

function programRoot() {
  // The repo while developing, resources/ in the packaged app.
  return app.isPackaged ? process.resourcesPath : repoRoot();
}

function backendDir() {
  return app.isPackaged ? path.join(process.resourcesPath, "backend") : repoRoot();
}

function backendScript() {
  return path.join(backendDir(), "app.py");
}

function pythonExe() {
  if (!app.isPackaged) return process.env.OTOME_PYTHON || "python";
  return path.join(process.resourcesPath, "python", "python.exe");
}

function seedDir() {
  return path.join(process.resourcesPath, "seed");
}

function installDir() {
  return path.dirname(app.getPath("exe"));
}

function defaultLibraryDir() {
  // Never inside the install folder: the NSIS uninstaller removes that folder recursively.
  // Documents is visible to the user, survives updates/uninstall and is easy to back up.
  return app.isPackaged ? path.join(app.getPath("documents"), "Otome CD Collection") : repoRoot();
}

function settingsFile() {
  return path.join(app.getPath("userData"), "settings.json");
}

let cached = null;

function load() {
  if (cached) return cached;
  try {
    cached = JSON.parse(fs.readFileSync(settingsFile(), "utf8"));
  } catch {
    cached = {};
  }
  if (!cached || typeof cached !== "object") cached = {};
  return cached;
}

function save(patch) {
  const data = Object.assign(load(), patch || {});
  Object.assign(cached, data);
  const file = settingsFile();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2), "utf8");
  fs.renameSync(tmp, file);
  return data;
}

module.exports = {
  repoRoot, programRoot, backendDir, backendScript, pythonExe, seedDir, installDir,
  defaultLibraryDir, settingsFile, load, save,
};
