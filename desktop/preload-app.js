// Small, deliberate bridge for the real UI. Nothing can reach Node or arbitrary IPC from the page.
const { contextBridge, ipcRenderer } = require("electron");

function themeName() {
  const name = document.documentElement && document.documentElement.dataset.theme;
  return name || "classic";
}

function announceTheme() {
  ipcRenderer.send("app:theme", themeName());
}

window.addEventListener("DOMContentLoaded", () => {
  announceTheme();
  try {
    new MutationObserver(announceTheme).observe(document.documentElement, {
      attributes: true, attributeFilter: ["data-theme"],
    });
  } catch { /* ignore */ }
  window.addEventListener("storage", announceTheme);
});

contextBridge.exposeInMainWorld("otomeDesktop", {
  openPhonePage: () => ipcRenderer.send("app:open-phone"),
  retry: () => ipcRenderer.send("app:retry-backend"),
  openLogs: () => ipcRenderer.send("app:open-logs"),
  quit: () => ipcRenderer.send("app:quit"),
});
