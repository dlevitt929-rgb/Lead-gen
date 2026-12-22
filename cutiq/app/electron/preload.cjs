const { contextBridge, ipcRenderer, webUtils } = require('electron')
contextBridge.exposeInMainWorld('cutiq', {
  pick: o => ipcRenderer.invoke('pick', o),
  reveal: p => ipcRenderer.invoke('reveal', p),
  open: p => ipcRenderer.invoke('open', p),
  pathOf: f => webUtils.getPathForFile(f),
  onMenu: f => { ipcRenderer.on('page', (_, p) => f(p)) },
})
