// Otome CD Collection desktop shell.
// Electron owns the window, title bar, downloads and lifecycle. All app behaviour stays in the
// existing Python server, which is started as a child process on loopback.
const {
  app, BaseWindow, BrowserWindow, WebContentsView, Menu, dialog, shell, ipcMain, session, screen, Notification,
} = require("electron");
const fs = require("fs");
const path = require("path");
const { autoUpdater } = require("electron-updater");
const config = require("./lib/config");
const { Backend } = require("./lib/backend");
const theme = require("./lib/theme");

const APP_NAME = "Otome CD Collection";
const TITLE_HEIGHT = 34;
const ICON = path.join(__dirname, "assets", "rabbit.ico");
const PARTITION = "persist:otome";
// The player's pop-out mini player opens itself as this named about:blank popup (src/static/audio.js).
const MINI_PLAYER_FRAME = "otome-mini-player";

if (process.env.OTOME_DESKTOP_USERDATA) app.setPath("userData", process.env.OTOME_DESKTOP_USERDATA);
if (process.env.OTOME_DESKTOP_DOWNLOAD_DIR) {
  try {
    fs.mkdirSync(process.env.OTOME_DESKTOP_DOWNLOAD_DIR, { recursive: true });
    app.setPath("downloads", process.env.OTOME_DESKTOP_DOWNLOAD_DIR);
  } catch (err) { console.error("Could not set download directory:", err); }
}
app.setAppUserModelId("com.meenanox.otomecdcollection");

const windows = new Map();          // BrowserWindow.id -> shell
const contentShells = new Map();    // content webContents.id -> shell
const titlebarShells = new Map();   // title-bar webContents.id -> shell
let mainShell = null;
let splash = null;
let backend = null;
let backendUrl = null;
let localOrigin = null;
let quitting = false;
let closePromptOpen = false;
let restarting = false;
let starting = false;
let lastErrorMessage = "";
let lastErrorLog = "";
let manualUpdate = false;
let updateChecking = false;
let updateError = null;
let statusTimers = new Map();

function argValue(name) {
  const i = process.argv.indexOf(name);
  if (i >= 0 && process.argv[i + 1]) return process.argv[i + 1];
  const prefix = `${name}=`;
  const hit = process.argv.find((a) => a.startsWith(prefix));
  return hit ? hit.slice(prefix.length) : null;
}

function log(message) {
  const line = `[desktop] ${new Date().toISOString()} ${message}`;
  console.log(line);
  try {
    const settings = config.load();
    const base = settings.libraryRoot || app.getPath("userData");
    const folder = path.join(base, "data", "LOGS");
    fs.mkdirSync(folder, { recursive: true });
    fs.appendFileSync(path.join(folder, "desktop.log"), `${line}\n`, "utf8");
  } catch { /* logging must never stop the app */ }
}

function startupLog(message) {
  // Always under Electron's own user data, even before a library has been chosen.
  try {
    const folder = path.join(app.getPath("userData"), "logs");
    fs.mkdirSync(folder, { recursive: true });
    fs.appendFileSync(path.join(folder, "startup.log"),
      `[desktop] ${new Date().toISOString()} ${message}\n`, "utf8");
  } catch { /* ignore */ }
}

function logFile() {
  const settings = config.load();
  const base = settings.libraryRoot || app.getPath("userData");
  return path.join(base, "data", "LOGS", "desktop.log");
}

// ---------------------------------------------------------------- library selection

function pickLibrary(firstRun) {
  const settings = config.load();
  const forced = argValue("--library-dir") || process.env.OTOME_LIBRARY_DIR;
  if (forced) {
    const root = path.resolve(forced);
    fs.mkdirSync(root, { recursive: true });
    // --library-dir / OTOME_LIBRARY_DIR is an explicit choice (setup, tests, or a portable folder).
    config.save({ libraryRoot: root, libraryChosen: true });
    return { root, fresh: false, quiet: true };
  }
  if (!firstRun && settings.libraryRoot) {
    if (fs.existsSync(settings.libraryRoot)) return { root: settings.libraryRoot, fresh: false };
    settings.libraryRoot = null;
    config.save({ libraryRoot: null });
    // fall through to the chooser
  }
  if (!app.isPackaged) {
    const root = config.repoRoot();
    config.save({ libraryRoot: root, libraryChosen: true });
    return { root, fresh: false, quiet: true };
  }
  if (settings.libraryRoot && !firstRun) return { root: settings.libraryRoot, fresh: false };
  return null;
}

async function chooseLibrary() {
  for (;;) {
    const result = pickLibrary(false);
    if (result) return result;
    const answer = await dialog.showMessageBox({
      type: "question",
      title: `Welcome to ${APP_NAME}`,
      message: "Where should your library live?",
      detail: "A new library starts in Documents\\Otome CD Collection. An existing library keeps using its folder; nothing is moved or copied.",
      buttons: ["Start a new library", "Use an existing folder...", "Quit"],
      defaultId: 0,
      cancelId: 2,
      noLink: true,
    });
    if (answer.response === 2) return { quit: true };
    let root;
    let fresh = false;
    if (answer.response === 0) {
      root = config.defaultLibraryDir();
      fresh = true;
    } else {
      const picked = await dialog.showOpenDialog({
        title: "Choose your library folder",
        defaultPath: app.getPath("documents"),
        properties: ["openDirectory", "createDirectory"],
      });
      if (picked.canceled || !picked.filePaths[0]) continue;
      root = picked.filePaths[0];
    }
    fs.mkdirSync(root, { recursive: true });
    config.save({ libraryRoot: root, libraryChosen: true, libraryWasFresh: fresh });
    return { root, fresh };
  }
}

function seedLibrary(root) {
  const source = config.seedDir();
  if (!app.isPackaged || !fs.existsSync(source)) return;
  for (const name of fs.readdirSync(source)) {
    const src = path.join(source, name);
    const dest = path.join(root, name);
    if (!fs.existsSync(dest)) fs.cpSync(src, dest, { recursive: true, force: false });
  }
  log(`seeded a new library at ${root}`);
}

function libraryRoot() {
  return config.load().libraryRoot || config.defaultLibraryDir();
}

function relaunchArgs() {
  // Do not carry a one-off --library-dir / --backend-port into the relaunched app: the new
  // library has just been saved in settings and must win.
  const args = process.argv.slice(1);
  const out = [];
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === "--library-dir" || arg === "--backend-port") { i++; continue; }
    if (arg.startsWith("--library-dir=") || arg.startsWith("--backend-port=")) continue;
    out.push(arg);
  }
  return out;
}

// ---------------------------------------------------------------- backend lifecycle

async function launchBackend() {
  const root = libraryRoot();
  const instance = new Backend({
    libraryRoot: root,
    readyFile: path.join(app.getPath("userData"), "backend-ready.json"),
    logFile: path.join(root, "data", "LOGS", "server.log"),
    port: argValue("--backend-port") || process.env.OTOME_DESKTOP_PORT || undefined,
  });
  const ready = await instance.start();
  backend = instance;
  backendUrl = ready.url;
  localOrigin = new URL(ready.url).origin;
  instance.on("exit", (info) => onBackendExit(instance, info));
  log(`library server ready at ${ready.url} (pid ${ready.pid}), library ${root}`);
  return ready;
}

async function onBackendExit(instance, info) {
  if (instance !== backend || quitting) return;
  backend = null;
  backendUrl = null;
  if (info.code === 75) {
    await restartBackend();
    return;
  }
  const message = `The library server stopped unexpectedly (exit ${info.code ?? info.signal}).`;
  log(message);
  showFatalError(message, logFile());
}

async function restartBackend() {
  if (restarting || quitting) return;
  restarting = true;
  setStatus("Restarting the library...");
  try {
    const previousOrigin = localOrigin;
    const ready = await launchBackend();
    if (quitting) return;
    await loadAllWindows(ready.url, previousOrigin);
    setStatus("", 0);
  } catch (err) {
    log(`restart failed: ${err && err.stack || err}`);
    showFatalError(String(err && err.message || err), logFile());
  } finally {
    restarting = false;
  }
}

async function loadAllWindows(url, previousOrigin) {
  for (const shell of windows.values()) {
    let target = url;
    if (shell !== mainShell) {
      let current = "";
      try { current = shell.content.webContents.getURL(); } catch { continue; }
      let rel = shell.lastPath || "/";
      try {
        const u = new URL(current);
        if (previousOrigin && u.origin === previousOrigin) rel = u.pathname + u.search + u.hash;
      } catch { /* keep the last known path */ }
      target = localOrigin + rel;
    } else if (shell.lastPath && shell.lastPath !== "/") {
      target = new URL(shell.lastPath, url).toString();
    }
    try { await shell.content.webContents.loadURL(target); } catch (err) { log(`could not reload shell: ${err.message}`); }
  }
}

// ---------------------------------------------------------------- status/title bar

function shellFromTitlebar(sender) {
  return titlebarShells.get(sender.id) || null;
}

function setTheme(shell, name) {
  const t = theme.normalize(name);
  shell.theme = t;
  const palette = theme.palette(t);
  try {
    shell.win.setTitleBarOverlay({ color: palette.overlay, symbolColor: palette.symbol, height: TITLE_HEIGHT });
  } catch { /* older/non-Windows window */ }
  if (!shell.titlebar.isDestroyed()) shell.titlebar.send("titlebar:theme", t);
}

function setStatus(text, ms = 6000, shell = mainShell) {
  if (!shell || shell.titlebar.isDestroyed()) return;
  if (statusTimers.has(shell.win.id)) clearTimeout(statusTimers.get(shell.win.id));
  shell.titlebar.send("titlebar:status", text || "");
  if (text && ms) {
    statusTimers.set(shell.win.id, setTimeout(() => {
      statusTimers.delete(shell.win.id);
      if (!shell.titlebar.isDestroyed()) shell.titlebar.send("titlebar:status", "");
    }, ms));
  }
}

// ---------------------------------------------------------------- shell windows

function restoredBounds() {
  const saved = config.load().windowBounds;
  const fallback = { width: 1320, height: 860 };
  if (!saved || !saved.width || !saved.height) return { bounds: fallback, maximize: false };
  const display = screen.getAllDisplays().find((d) => {
    const a = d.workArea;
    return saved.x < a.x + a.width && saved.x + saved.width > a.x && saved.y < a.y + a.height && saved.y + saved.height > a.y;
  });
  if (!display) return { bounds: fallback, maximize: false };
  return {
    bounds: { x: saved.x, y: saved.y, width: Math.max(960, saved.width), height: Math.max(620, saved.height) },
    maximize: !!saved.maximized,
  };
}

function createShellWindow({ url, file, query, isMain = false }) {
  const { bounds, maximize } = isMain ? restoredBounds() : { bounds: { width: 1040, height: 760 }, maximize: false };
  const win = new BaseWindow({
    ...bounds,
    minWidth: 960,
    minHeight: 620,
    show: false,
    title: APP_NAME,
    icon: ICON,
    backgroundColor: "#fdf7f4",
    titleBarStyle: "hidden",
    titleBarOverlay: { color: "#fdf1ef", symbolColor: "#5b4a52", height: TITLE_HEIGHT },
  });
  win.setMenuBarVisibility(false);
  const shell = {
    win, isMain, titlebar: null, content: null, theme: "classic", lastPath: "/", ready: null,
  };
  const titlebarView = new WebContentsView({
    webPreferences: {
      preload: path.join(__dirname, "preload-titlebar.js"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
    },
  });
  shell.titlebar = titlebarView.webContents;
  const view = new WebContentsView({
    webPreferences: {
      preload: path.join(__dirname, "preload-app.js"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      partition: PARTITION,
    },
  });
  shell.content = view;
  win.contentView.addChildView(titlebarView);
  win.contentView.addChildView(view);
  windows.set(win.id, shell);
  contentShells.set(view.webContents.id, shell);
  titlebarShells.set(shell.titlebar.id, shell);
  const winId = win.id;
  const contentId = view.webContents.id;
  const titlebarId = shell.titlebar.id;
  const layout = () => {
    if (win.isDestroyed()) return;
    const [w, h] = win.getContentSize();
    titlebarView.setBounds({ x: 0, y: 0, width: w, height: TITLE_HEIGHT });
    view.setBounds({ x: 0, y: TITLE_HEIGHT, width: w, height: Math.max(0, h - TITLE_HEIGHT) });
  };
  shell.layout = layout;
  layout();
  for (const event of ["resize", "maximize", "unmaximize", "enter-full-screen", "leave-full-screen"]) {
    win.on(event, layout);
  }
  win.on("ready-to-show", layout);

  setupContent(shell);
  win.on("closed", () => {
    log(`window closed (${isMain ? "main" : "child"})`);
    windows.delete(winId);
    contentShells.delete(contentId);
    titlebarShells.delete(titlebarId);
    if (statusTimers.has(winId)) { clearTimeout(statusTimers.get(winId)); statusTimers.delete(winId); }
    if (shell === mainShell) {
      for (const other of windows.values()) if (!other.isMain) other.win.close();
    }
  });
  if (isMain) {
    win.on("close", (event) => {
      if (quitting) return;
      event.preventDefault();
      if (closePromptOpen) return;
      closePromptOpen = true;
      confirmClose().finally(() => { closePromptOpen = false; });
    });
  }

  const titlebarLoaded = new Promise((resolve) => shell.titlebar.once("did-finish-load", resolve));
  titlebarView.webContents.loadFile(path.join(__dirname, "titlebar.html"));
  const contentLoaded = loadContent(shell, { url, file, query });
  shell.ready = Promise.all([titlebarLoaded, contentLoaded]);
  return shell;
}

async function loadContent(shell, { url, file, query }) {
  const wc = shell.content.webContents;
  if (url) {
    try { await wc.loadURL(url); } catch (err) { if (!/ERR_ABORTED/.test(err.message)) log(`content load failed: ${err.message}`); }
  } else if (file) {
    try { await wc.loadFile(file, query ? { query } : undefined); } catch (err) { log(`local page load failed: ${err.message}`); }
  }
}

function showShell(shell) {
  if (shell.win.isDestroyed()) return;
  shell.layout();
  shell.win.show();
  shell.win.focus();
  shell.layout();
}

function createSplash() {
  splash = new BrowserWindow({
    width: 480,
    height: 300,
    frame: false,
    transparent: true,
    resizable: false,
    show: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    backgroundColor: "#00000000",
    webPreferences: { sandbox: true, contextIsolation: true },
  });
  splash.loadFile(path.join(__dirname, "splash.html"));
  splash.once("ready-to-show", () => { if (splash && !splash.isDestroyed()) splash.show(); });
  splash.on("closed", () => { splash = null; });
}

function closeSplash() {
  if (splash && !splash.isDestroyed()) splash.close();
  splash = null;
}

// ---------------------------------------------------------------- content behaviour

function isLocalUrl(url) {
  if (!localOrigin) return false;
  try {
    const u = new URL(url);
    return (u.protocol === "http:" || u.protocol === "https:") && u.origin === localOrigin;
  } catch {
    return false;
  }
}

function openExternal(url) {
  try {
    const u = new URL(url);
    if (["http:", "https:", "mailto:"].includes(u.protocol)) shell.openExternal(url);
  } catch { /* ignore malformed */ }
}

function setupContent(shell) {
  const wc = shell.content.webContents;
  wc.setWindowOpenHandler((details) => {
    const { url, frameName } = details;
    // The player's pop-out mini player: a small window that stays above other applications. Electron's own
    // Document Picture-in-Picture has no window behind it, so the page opens this named about:blank popup
    // instead and fills it with the mini player (stylesheets copied, the element moved over).
    if (url === "about:blank" && frameName === MINI_PLAYER_FRAME) {
      return {
        action: "allow",
        overrideBrowserWindowOptions: {
          width: 540, height: 235, minWidth: 360, minHeight: 160, maxWidth: 900, maxHeight: 640,
          alwaysOnTop: true, fullscreenable: false, maximizable: false, autoHideMenuBar: true,
          title: APP_NAME, backgroundColor: "#fdf7f4",
        },
      };
    }
    if (url === "about:blank") return { action: "deny" };
    if (isLocalUrl(url)) {
      openChildWindow(url);
      return { action: "deny" };
    }
    openExternal(url);
    return { action: "deny" };
  });
  // Remember where the user put the mini player and put it back there next time.
  wc.on("did-create-window", (child, details) => {
    if (details.frameName !== MINI_PLAYER_FRAME) return;
    // Keep it above other applications. Electron's default "floating" level does not reliably make a
    // window topmost on Windows, so pin it with an explicit level whenever the window is shown.
    const pin = () => {
      if (!child.isDestroyed()) child.setAlwaysOnTop(true, "screen-saver");
    };
    pin();
    child.on("show", pin);
    child.webContents.on("did-finish-load", pin);
    try {
      const saved = config.load().miniBounds;
      const onScreen = saved && saved.width && saved.height && screen.getAllDisplays().some((d) => {
        const a = d.workArea;
        return saved.x < a.x + a.width && saved.x + saved.width > a.x && saved.y < a.y + a.height && saved.y + saved.height > a.y;
      });
      if (onScreen) child.setBounds(saved);
    } catch { /* keep the default position */ }
    child.on("close", () => {
      try { config.save({ miniBounds: child.getBounds() }); } catch { /* ignore */ }
    });
  });
  wc.on("will-navigate", (event, url) => {
    if (isLocalUrl(url)) return;
    event.preventDefault();
    openExternal(url);
  });
  wc.on("will-attach-webview", (event) => event.preventDefault());
  wc.on("context-menu", (_event, params) => {
    const items = [];
    if (params.isEditable) {
      items.push(
        { role: "undo", enabled: params.editFlags.canUndo },
        { role: "redo", enabled: params.editFlags.canRedo },
        { type: "separator" },
        { role: "cut", enabled: params.editFlags.canCut },
        { role: "copy", enabled: params.editFlags.canCopy },
        { role: "paste", enabled: params.editFlags.canPaste },
        { role: "selectAll", enabled: params.editFlags.canSelectAll },
      );
    } else if (params.selectionText) {
      items.push({ role: "copy" }, { role: "selectAll" });
    }
    if (items.length) Menu.buildFromTemplate(items).popup({ window: shell.win });
  });
  wc.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown") return;
    const key = (input.key || "").toLowerCase();
    if (key === "f5" || (input.control && key === "r")) {
      event.preventDefault();
      wc.reload();
    } else if (!app.isPackaged && (input.key === "F12" || (input.control && input.shift && key === "i"))) {
      event.preventDefault();
      wc.toggleDevTools();
    }
  });
  wc.on("did-navigate", (_event, url) => rememberPath(shell, url));
  wc.on("did-navigate-in-page", (_event, url) => rememberPath(shell, url));
  wc.on("did-fail-load", (_event, code, description, url, isMainFrame) => {
    if (isMainFrame && code !== -3 && !/^file:/.test(url) && shell === mainShell && !quitting) {
      showFatalError(`The page could not load (${description}).`, logFile());
    }
  });
}

function rememberPath(shell, url) {
  if (!isLocalUrl(url)) return;
  try { const u = new URL(url); shell.lastPath = u.pathname + u.search + u.hash; } catch { /* ignore */ }
}

function openChildWindow(url) {
  const child = createShellWindow({ url, isMain: false });
  child.ready.then(() => {
    if (!child.win.isDestroyed()) child.win.show();
  }).catch(() => {});
  return child;
}

// ---------------------------------------------------------------- errors

function showFatalError(message, logPath) {
  lastErrorMessage = message || "The library could not start.";
  lastErrorLog = logPath || logFile();
  closeSplash();
  if (!mainShell || mainShell.win.isDestroyed()) {
    mainShell = createShellWindow({ file: path.join(__dirname, "error.html"), query: { message: lastErrorMessage }, isMain: true });
    mainShell.ready.then(() => showShell(mainShell));
    return;
  }
  setStatus("The library is not running", 0);
  mainShell.content.webContents.loadFile(path.join(__dirname, "error.html"), { query: { message: lastErrorMessage } });
}

async function retryBackend() {
  if (starting) return;
  starting = true;
  try {
    setStatus("Starting the library...", 0);
    const ready = await launchBackend();
    if (quitting) return;
    if (mainShell && !mainShell.win.isDestroyed()) {
      await mainShell.content.webContents.loadURL(ready.url);
      setStatus("", 0);
    }
  } catch (err) {
    log(`retry failed: ${err && err.stack || err}`);
    showFatalError(String(err && err.message || err), logFile());
  } finally {
    starting = false;
  }
}

// ---------------------------------------------------------------- menu & close

async function busyCount() {
  if (!backend) return null;
  const status = await backend.fetchJson("/api/app/status");
  return status && Number.isFinite(Number(status.busy)) ? Number(status.busy) : null;
}

async function confirmClose() {
  const busy = await busyCount();
  if (!busy) {
    quitting = true;
    app.quit();
    return;
  }
  const answer = await dialog.showMessageBox(mainShell.win, {
    type: "question",
    title: APP_NAME,
    message: `${busy} job${busy === 1 ? " is" : "s are"} still running`,
    detail: "Closing the app stops them. Your saved library is not changed.",
    buttons: ["Quit and stop", "Cancel"],
    defaultId: 1,
    cancelId: 1,
    noLink: true,
  });
  if (answer.response === 0) {
    quitting = true;
    app.quit();
  }
}

function showLibraryMenu(shell, x, y) {
  const template = [
    { label: "Check for updates...", click: () => checkForUpdates(true) },
    { type: "separator" },
    { label: "Open library folder", click: () => openLibraryFolder() },
    { label: "Library folder...", click: () => changeLibrary() },
    { type: "separator" },
    { label: "About Otome CD Collection", click: () => showAbout() },
    { type: "separator" },
    { label: "Quit", click: () => confirmClose() },
  ];
  Menu.buildFromTemplate(template).popup({
    window: shell.win, x: Math.max(0, Math.round(x || 0)), y: Math.max(0, Math.round(y || 0)),
  });
}

function openLibraryFolder() {
  const root = libraryRoot();
  fs.mkdirSync(root, { recursive: true });
  shell.openPath(root).catch((err) => dialog.showErrorBox("Could not open the library folder", String(err)));
}

async function changeLibrary() {
  const busy = await busyCount();
  if (busy) {
    const warn = await dialog.showMessageBox(mainShell.win, {
      type: "warning",
      title: APP_NAME,
      message: `${busy} job${busy === 1 ? " is" : "s are"} still running`,
      detail: "Changing the library restarts the app and stops them. Your files are not moved.",
      buttons: ["Choose another folder", "Cancel"],
      defaultId: 1,
      cancelId: 1,
    });
    if (warn.response !== 0) return;
  }
  const picked = await dialog.showOpenDialog(mainShell.win, {
    title: "Choose your library folder",
    defaultPath: libraryRoot(),
    properties: ["openDirectory", "createDirectory"],
  });
  if (picked.canceled || !picked.filePaths[0]) return;
  const root = picked.filePaths[0];
  if (path.resolve(root) === path.resolve(libraryRoot())) return;
  const answer = await dialog.showMessageBox(mainShell.win, {
    type: "question",
    title: APP_NAME,
    message: "Use this folder as your library?",
    detail: `${root}\n\nThe app will restart. Nothing in either folder is moved or deleted.`,
    buttons: ["Use this folder", "Cancel"],
    defaultId: 1,
    cancelId: 1,
  });
  if (answer.response !== 0) return;
  fs.mkdirSync(root, { recursive: true });
  config.save({ libraryRoot: root, libraryChosen: true });
  quitting = true;
  if (backend) backend.stop();
  app.relaunch({ args: relaunchArgs() });
  app.exit(0);
}

function showAbout() {
  dialog.showMessageBox(mainShell.win, {
    type: "info",
    title: `About ${APP_NAME}`,
    message: `${APP_NAME} ${app.getVersion()}`,
    detail: `A local, private drama CD library.\n\nLibrary: ${libraryRoot()}\nElectron ${process.versions.electron} · Chromium ${process.versions.chrome}`,
    buttons: ["OK"],
  });
}

// ---------------------------------------------------------------- downloads & permissions

function setupSession() {
  const ses = session.fromPartition(PARTITION);
  const allowed = new Set(["clipboard-sanitized-write", "clipboard-read", "fullscreen", "media"]);
  const permit = (wc, permission, url) => allowed.has(permission) && (isLocalUrl(url) || isLocalUrl(wc && wc.getURL && wc.getURL()));
  ses.setPermissionRequestHandler((wc, permission, callback, details) => callback(permit(wc, permission, details && details.requestingUrl)));
  ses.setPermissionCheckHandler((wc, permission, requestingOrigin) => permit(wc, permission, requestingOrigin));
  ses.on("will-download", (_event, item, webContents) => {
    const shell = contentShells.get(webContents.id) || mainShell;
    const owner = (shell && shell.win && !shell.win.isDestroyed() ? shell.win : mainWindowForDialogs()) || undefined;
    const name = item.getFilename();
    // No setSavePath here: Electron's native Save As routine sets it, like a browser does.
    log(`download requested: ${name}`);
    item.on("updated", (_e, state) => {
      if (state === "progressing" && item.getTotalBytes()) {
        const pct = Math.min(100, Math.round(item.getReceivedBytes() / item.getTotalBytes() * 100));
        setStatus(`Downloading ${name} - ${pct}%`, 0, shell);
      }
    });
    item.once("done", (_e, state) => {
      const filePath = item.getSavePath();
      if (state === "completed") {
        log(`download complete: ${filePath}`);
        setStatus(`Saved ${name} to ${filePath}`, 8000, shell);
        try { if (Notification.isSupported()) new Notification({ title: "Download complete", body: name }).show(); } catch { /* ignore */ }
      } else if (state === "interrupted") {
        log(`download interrupted: ${filePath}`);
        setStatus(`Download interrupted: ${name}`, 8000, shell);
      } else {
        log(`download did not complete (${state}): ${filePath}`);
        setStatus("Download cancelled", 4000, shell);
      }
    });
  });
}

function mainWindowForDialogs() {
  if (mainShell && !mainShell.win.isDestroyed()) return mainShell.win;
  return BrowserWindow.getAllWindows()[0] || null;
}

// ---------------------------------------------------------------- updates

function setupUpdates() {
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.logger = console;
  autoUpdater.on("error", (err) => {
    updateError = err;
    log(`update error: ${err && err.message || err}`);
    if (manualUpdate) {
      manualUpdate = false;
      dialog.showMessageBox(mainWindowForDialogs(), {
        type: "warning", title: APP_NAME, message: "Could not check for updates",
        detail: String(err && err.message || err), buttons: ["OK"],
      }).catch(() => {});
    }
  });
  autoUpdater.on("update-not-available", () => {
    if (manualUpdate) {
      manualUpdate = false;
      dialog.showMessageBox(mainWindowForDialogs(), {
        type: "info", title: APP_NAME, message: "You're up to date", buttons: ["OK"],
      }).catch(() => {});
    }
  });
  autoUpdater.on("update-available", async (info) => {
    manualUpdate = false;
    const busy = await busyCount();
    if (busy) {
      await dialog.showMessageBox(mainWindowForDialogs(), {
        type: "info", title: APP_NAME, message: `Version ${info.version} is available`,
        detail: "A job is still running. Finish it, then check for updates from the title bar menu.",
        buttons: ["OK"],
      });
      return;
    }
    const answer = await dialog.showMessageBox(mainWindowForDialogs(), {
      type: "info", title: APP_NAME, message: `Version ${info.version} is available`,
      detail: info.releaseNotes ? String(info.releaseNotes).replace(/<[^>]+>/g, " ").slice(0, 800) : "Download and install the update? Your library stays where it is.",
      buttons: ["Update now", "Later"], defaultId: 0, cancelId: 1, noLink: true,
    });
    if (answer.response === 0) {
      setStatus("Downloading the update...", 0);
      autoUpdater.downloadUpdate().catch((err) => { log(`update download failed: ${err.message}`); setStatus("", 0); });
    }
  });
  autoUpdater.on("download-progress", (p) => {
    setStatus(`Downloading the update - ${Math.round(p.percent)}%`, 0);
  });
  autoUpdater.on("update-downloaded", async (info) => {
    setStatus("Update ready", 0);
    const answer = await dialog.showMessageBox(mainWindowForDialogs(), {
      type: "info", title: APP_NAME, message: `Version ${info.version} is ready to install`,
      detail: "Restart now to use it. Your library is not changed. The update will also be installed the next time you quit.",
      buttons: ["Restart and update", "Later"], defaultId: 0, cancelId: 1, noLink: true,
    });
    if (answer.response === 0) {
      const busy = await busyCount();
      if (busy) {
        await dialog.showMessageBox(mainWindowForDialogs(), {
          type: "info", title: APP_NAME, message: "A job is still running",
          detail: "Finish it first; the update will be installed the next time you quit.", buttons: ["OK"],
        });
        return;
      }
      quitting = true;
      if (backend) backend.stop();
      autoUpdater.quitAndInstall(false, true);
    }
  });
}

async function checkForUpdates(manual = false) {
  if (app.isPackaged && !fs.existsSync(path.join(process.resourcesPath, "app-update.yml"))) {
    if (manual) {
      await dialog.showMessageBox(mainWindowForDialogs(), {
        type: "info", title: APP_NAME, message: "Updates are not configured for this build.",
        detail: "Install the released app to receive updates.", buttons: ["OK"],
      });
    }
    return;
  }
  if (!app.isPackaged) {
    if (manual) {
      await dialog.showMessageBox(mainWindowForDialogs(), {
        type: "info", title: APP_NAME, message: "Updates are only available in the installed app.",
        detail: "This is the development copy.", buttons: ["OK"],
      });
    }
    return;
  }
  if (updateChecking) return;
  updateChecking = true;
  manualUpdate = manual;
  updateError = null;
  try {
    if (manual) setStatus("Checking for updates...", 0);
    await autoUpdater.checkForUpdates();
  } catch (err) {
    if (manual) {
      manualUpdate = false;
      await dialog.showMessageBox(mainWindowForDialogs(), {
        type: "warning", title: APP_NAME, message: "Could not check for updates",
        detail: String(err && err.message || err), buttons: ["OK"],
      });
    }
    setStatus("", 0);
  } finally {
    updateChecking = false;
  }
}

function scheduleUpdateCheck() {
  if (!app.isPackaged || !fs.existsSync(path.join(process.resourcesPath, "app-update.yml"))) return;
  setTimeout(() => {
    const settings = config.load();
    if (!settings.lastUpdateCheck || Date.now() - settings.lastUpdateCheck > 24 * 60 * 60 * 1000) {
      config.save({ lastUpdateCheck: Date.now() });
      checkForUpdates(false).catch(() => {});
    }
  }, 15000);
}

// ---------------------------------------------------------------- ipc

function setupIpc() {
  ipcMain.on("titlebar:ready", (event) => {
    const shell = shellFromTitlebar(event.sender);
    if (!shell) return;
    setTheme(shell, shell.theme);
    event.sender.send("titlebar:status", "");
  });
  ipcMain.on("titlebar:menu", (event, pos) => {
    const shell = shellFromTitlebar(event.sender);
    if (shell) {
      log("titlebar menu requested");
      showLibraryMenu(shell, pos && pos.x, pos && pos.y);
    }
  });
  ipcMain.on("app:theme", (event, name) => {
    const shell = contentShells.get(event.sender.id);
    if (shell) setTheme(shell, name);
  });
  ipcMain.on("app:open-phone", (event) => {
    const shell = contentShells.get(event.sender.id);
    if (shell && localOrigin) openChildWindow(`${localOrigin}/mobile`);
  });
  ipcMain.on("app:retry-backend", () => retryBackend());
  ipcMain.on("app:open-logs", () => {
    try { shell.showItemInFolder(lastErrorLog || logFile()); } catch { /* ignore */ }
  });
  ipcMain.on("app:quit", () => { quitting = true; app.quit(); });
}

// ---------------------------------------------------------------- startup

async function start() {
  startupLog(`start argv=${JSON.stringify(process.argv)} OTOME_LIBRARY_DIR=${process.env.OTOME_LIBRARY_DIR || ""} OTOME_DESKTOP_USERDATA=${process.env.OTOME_DESKTOP_USERDATA || ""}`);
  Menu.setApplicationMenu(null);
  setupSession();
  setupIpc();
  setupUpdates();

  const choice = await chooseLibrary();
  if (choice.quit) { app.quit(); return; }
  startupLog(`library chosen: ${choice.root} fresh=${choice.fresh}`);
  if (choice.fresh) seedLibrary(choice.root);
  if (choice.fresh) config.save({ libraryWasFresh: false });

  createSplash();

  let ready = null;
  try {
    ready = await launchBackend();
  } catch (err) {
    log(`startup failed: ${err && err.stack || err}`);
    lastErrorMessage = String(err && err.message || err);
    lastErrorLog = logFile();
  }
  closeSplash();

  if (!ready) {
    mainShell = createShellWindow({
      file: path.join(__dirname, "error.html"),
      query: { message: lastErrorMessage },
      isMain: true,
    });
    await mainShell.ready;
    showShell(mainShell);
    return;
  }

  mainShell = createShellWindow({ url: ready.url, isMain: true });
  startupLog("main shell created; waiting for title bar and page");
  await mainShell.ready;
  startupLog("main shell ready");
  setTheme(mainShell, "classic");
  // remember the window's normal bounds when it closes
  mainShell.win.on("close", () => {
    if (!mainShell || mainShell.win.isDestroyed()) return;
    try {
      const b = mainShell.win.getNormalBounds();
      config.save({ windowBounds: { ...b, maximized: mainShell.win.isMaximized() } });
    } catch { /* ignore */ }
  });
  showShell(mainShell);
  startupLog(`main shell shown: visible=${mainShell.win.isVisible()} bounds=${JSON.stringify(mainShell.win.getBounds())}`);
  const saved = config.load().windowBounds;
  if (saved && saved.maximized) mainShell.win.maximize();
  scheduleUpdateCheck();
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainShell && !mainShell.win.isDestroyed()) {
      if (mainShell.win.isMinimized()) mainShell.win.restore();
      mainShell.win.show();
      mainShell.win.focus();
    }
  });
  app.whenReady().then(start).catch((err) => {
    console.error(err);
    dialog.showErrorBox(`${APP_NAME} could not start`, String(err && err.stack || err));
    app.quit();
  });
  app.on("before-quit", () => {
    quitting = true;
    if (backend) backend.stop();
  });
  app.on("window-all-closed", () => app.quit());
}
