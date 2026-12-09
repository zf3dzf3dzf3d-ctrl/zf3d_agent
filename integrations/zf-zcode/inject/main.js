// 朱峰智能体无限 - ZCode 界面替换注入入口
// 原理：Electron 优先加载 resources\app\ 目录而忽略 app.asar
// 还原：删除 C:\Program Files\ZCode\resources\app 目录即恢复原版 ZCode
// 2026-xx 修改：启动时不加载任何页面，仅显示空白窗口（不最大化）
const { app, BrowserWindow, shell } = require('electron');

const ZF_URL = 'http://127.0.0.1:8600';

function createWindow() {
  const win = new BrowserWindow({
    width: 1200,
    height: 800,
    autoHideMenuBar: true,
    backgroundColor: '#0d1117',
    webPreferences: { contextIsolation: true, nodeIntegration: false }
  });
  // 不加载任何 URL，保持空白窗口
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith(ZF_URL)) return { action: 'allow' };
    shell.openExternal(url);
    return { action: 'deny' };
  });
}

app.whenReady().then(() => {
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => app.quit());

