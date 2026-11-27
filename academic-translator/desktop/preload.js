/** 只暴露打开 PDF 的窄接口，不把 IPC、Node.js 或文件系统交给页面。 */
const { contextBridge, ipcRenderer } = require('electron');

const listeners = new Set();
const pending = [];
ipcRenderer.on('desktop:open-pdf', (_event, file) => {
  if (listeners.size === 0) pending.push(file);
  else for (const listener of listeners) listener(file);
});

contextBridge.exposeInMainWorld('academicDesktop', Object.freeze({
  platform: process.platform,
  pickPdf: () => ipcRenderer.invoke('desktop:pick-pdf'),
  onOpenPdf(callback) {
    if (typeof callback !== 'function') return () => {};
    listeners.add(callback);
    while (pending.length) callback(pending.shift());
    // 监听器装好再取启动参数中的文件，避免首屏尚未挂载时丢失事件。
    ipcRenderer.send('desktop:renderer-ready');
    return () => listeners.delete(callback);
  },
}));
