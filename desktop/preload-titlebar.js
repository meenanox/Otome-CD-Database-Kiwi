const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("otomeTitlebar", {
  ready: () => ipcRenderer.send("titlebar:ready"),
  menu: (x, y) => ipcRenderer.send("titlebar:menu", { x, y }),
  onTheme: (cb) => ipcRenderer.on("titlebar:theme", (_event, name) => cb(name)),
  onStatus: (cb) => ipcRenderer.on("titlebar:status", (_event, text) => cb(text)),
});
