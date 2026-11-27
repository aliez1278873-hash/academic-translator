/**
 * Electron 主进程。
 *
 * 职责：
 *  1. 启动随程序分发的 Python 后端子进程（PyInstaller 打出的 exe）
 *  2. 从后端的端口文件读取实际监听端口
 *  3. 后端就绪后加载固定 app://translator/，由安全协议转发给本地后端；
 *     前端与 API 同源，历史、缓存与设置不随后端端口变化
 *  4. 退出时确保后端进程被回收，不留孤儿进程
 *
 * 为什么用「端口握手」而不是固定 8000：
 *  用户机器上 8000 可能已被占用。后端自动挑空闲端口并通过 stdout 告知，
 *  可以让软件在任何机器上都稳定启动。
 */

const { app, BrowserWindow, shell, dialog, Menu, ipcMain, protocol, net, session, screen } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');

// 固定 origin：后端端口每次启动可变化，IndexedDB 历史、缓存和设置仍使用同一存储空间。
const APP_URL = 'app://translator/';
protocol.registerSchemesAsPrivileged([{
  scheme: 'app',
  privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, stream: true },
}]);
app.setAppUserModelId('com.academictranslator.desktop');

// === 运行日志 ===
// 写到用户数据目录下，便于最终用户与开发者排查启动问题。
// 环境变量 AT_DIAG_LOG 可覆盖路径（构建验证时使用）。
let diagStream = null;
let diagPath = '';
function diag(message) {
  const line = `[${new Date().toISOString()}] ${message}\n`;
  try {
    if (!diagStream) {
      diagPath = process.env.AT_DIAG_LOG || path.join(app.getPath('userData'), 'app.log');
      fs.mkdirSync(path.dirname(diagPath), { recursive: true });
      diagStream = fs.createWriteStream(diagPath, { flags: 'a' });
    }
    diagStream.write(line);
  } catch {
    /* 日志失败不能影响主流程 */
  }
}
diag('module loaded');
diag('isPackaged=' + app.isPackaged + ' resourcesPath=' + (process.resourcesPath || 'n/a'));
process.on('exit', (code) => diag('process exit code=' + code));
process.on('uncaughtException', (error) => diag('uncaughtException: ' + (error && error.stack)));
process.on('unhandledRejection', (reason) => diag('unhandledRejection: ' + reason));

/** 启动超时（毫秒）：打包后首次启动可能稍慢 */
const STARTUP_TIMEOUT = 60_000;

/** @type {import('node:child_process').ChildProcess | null} */
let backendProcess = null;
/** @type {BrowserWindow | null} */
let mainWindow = null;
/** @type {BrowserWindow | null} */
let splashWindow = null;
let baseUrl = null;
let quitting = false;
let rendererReady = false;
let pendingPdfPath = null;
let pendingPdfPayload = null;
let pdfRequest = 0;
let dialogPending = false;
let backendStopping = null;

function isAppUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'app:' && url.host === 'translator';
  } catch { return false; }
}

function trustedSender(event) {
  return mainWindow && event.sender === mainWindow.webContents &&
    event.senderFrame === mainWindow.webContents.mainFrame && isAppUrl(event.senderFrame.url);
}

function openExternal(target) {
  try {
    const url = new URL(target);
    if (url.protocol === 'https:' || url.protocol === 'http:') {
      void shell.openExternal(url.toString()).catch((error) => diag('openExternal failed: ' + error.message));
    }
  } catch { /* 忽略无效链接与系统协议 */ }
}

async function readPdfFile(filePath) {
  if (typeof filePath !== 'string' || !path.isAbsolute(filePath) || !/\.pdf$/i.test(filePath)) {
    throw new Error('请选择 PDF 文件。');
  }
  const stat = await fs.promises.stat(filePath);
  if (!stat.isFile()) throw new Error('所选项目不是文件。');
  if (stat.size > 300 * 1024 * 1024) throw new Error('PDF 超过 300 MB，请拆分后再打开。');
  return {
    name: path.basename(filePath),
    bytes: new Uint8Array(await fs.promises.readFile(filePath)),
    lastModified: stat.mtimeMs,
  };
}

async function pickPdf() {
  if (!mainWindow || dialogPending) return null;
  dialogPending = true;
  try {
    const result = await dialog.showOpenDialog(mainWindow, {
      title: '打开文献',
      buttonLabel: '打开文献',
      filters: [{ name: 'PDF 文献', extensions: ['pdf'] }],
      properties: ['openFile'],
    });
    if (result.canceled || !result.filePaths[0]) return null;
    const file = await readPdfFile(result.filePaths[0]);
    app.addRecentDocument(result.filePaths[0]);
    return file;
  } finally { dialogPending = false; }
}

async function deliverPendingPdf() {
  if (!rendererReady || !mainWindow || (!pendingPdfPath && !pendingPdfPayload)) return;
  const filePath = pendingPdfPath;
  const payload = pendingPdfPayload;
  const request = pdfRequest;
  pendingPdfPath = null;
  pendingPdfPayload = null;
  try {
    const file = payload || await readPdfFile(filePath);
    if (request !== pdfRequest) return;
    if (mainWindow && !mainWindow.isDestroyed() && rendererReady) mainWindow.webContents.send('desktop:open-pdf', file);
    else pendingPdfPayload = file;
    if (filePath) app.addRecentDocument(filePath);
  } catch (error) {
    dialog.showErrorBox('无法打开文献', error.message || '请确认文件存在且可读取。');
  }
}

function queuePdf(filePath) {
  if (typeof filePath !== 'string' || !/\.pdf$/i.test(filePath)) return;
  pdfRequest += 1;
  pendingPdfPayload = null;
  pendingPdfPath = path.resolve(filePath);
  void deliverPendingPdf();
}

function pdfFromArgs(args) {
  return args.find((value) => /\.pdf$/i.test(value) && path.isAbsolute(value));
}

// macOS 文件事件需要在 ready 之前注册；Windows/Linux 由启动参数传入。
app.on('open-file', (event, filePath) => { event.preventDefault(); queuePdf(filePath); });
queuePdf(pdfFromArgs(process.argv));

function registerDesktopBridge() {
  ipcMain.handle('desktop:pick-pdf', async (event) => {
    if (!trustedSender(event)) throw new Error('此页面无权打开本地文件。');
    return pickPdf();
  });
  ipcMain.on('desktop:renderer-ready', (event) => {
    if (!trustedSender(event)) return;
    rendererReady = true;
    void deliverPendingPdf();
  });
}

function registerAppProtocol() {
  protocol.handle('app', async (request) => {
    if (!isAppUrl(request.url) || !baseUrl) return new Response('Not found', { status: 404 });
    const url = new URL(request.url);
    const headers = new Headers(request.headers);
    headers.delete('host');
    headers.delete('origin');
    const body = ['GET', 'HEAD'].includes(request.method) ? undefined : await request.arrayBuffer();
    try {
      const response = await net.fetch(baseUrl + url.pathname + url.search, {
        method: request.method, headers, body, signal: request.signal,
      });
      const responseHeaders = new Headers(response.headers);
      // Windows 的 MIME 注册表可能把 .mjs 映射成 text/plain，模块 worker 会被 Chromium 拒绝。
      if (/\.m?js$/i.test(url.pathname)) responseHeaders.set('Content-Type', 'text/javascript; charset=utf-8');
      responseHeaders.set('Content-Security-Policy',
        "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; " +
        "img-src 'self' data: blob:; connect-src 'self'; worker-src 'self' blob:; " +
        "font-src 'self' data:; object-src 'none'; frame-ancestors 'none'");
      // 保留 ReadableStream，翻译流式输出不会等到整段完成后才出现。
      return new Response(response.body, { status: response.status, statusText: response.statusText, headers: responseHeaders });
    } catch (error) {
      diag('local request failed: ' + error.message);
      return new Response(JSON.stringify({ message: '本地服务暂时不可用，请重启软件。' }), {
        status: 503, headers: { 'Content-Type': 'application/json' },
      });
    }
  });
  const allowedPermissions = new Set(['clipboard-sanitized-write', 'fullscreen']);
  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback, details) => {
    callback(webContents === mainWindow?.webContents && isAppUrl(details.requestingUrl) && allowedPermissions.has(permission));
  });
  session.defaultSession.setPermissionCheckHandler((webContents, permission, origin) =>
    webContents === mainWindow?.webContents && allowedPermissions.has(permission) && isAppUrl(origin));
}

/* ------------------------------------------------------------------ */
/* 路径解析                                                            */
/* ------------------------------------------------------------------ */

/**
 * 后端可执行文件的路径。
 * 打包后位于 resources/backend/，开发时位于 desktop/build/backend/。
 */
function resolveBackendPath() {
  const exeName =
    process.platform === 'win32' ? 'academic-translator-server.exe' : 'academic-translator-server';

  const candidates = app.isPackaged
    ? [path.join(process.resourcesPath, 'backend', exeName)]
    : [path.join(__dirname, 'build', 'backend', 'academic-translator-server', exeName)];

  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) return candidate;
  }
  return null;
}

/* ------------------------------------------------------------------ */
/* 启动画面                                                            */
/* ------------------------------------------------------------------ */

function createSplash() {
  splashWindow = new BrowserWindow({
    width: 460,
    height: 260,
    frame: false,
    resizable: false,
    center: true,
    show: true,
    transparent: false,
    backgroundColor: '#f3f5f9',
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });

  const html = `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>启动中</title>
<style>
  html,body{margin:0;height:100%;font-family:'Segoe UI','Microsoft YaHei',system-ui,sans-serif;}
  body{display:flex;flex-direction:column;align-items:center;justify-content:center;
       background:#f3f5f9;color:#1d2129;user-select:none;
       border:1px solid #d8dce2;border-radius:10px;overflow:hidden;}
  .logo{width:44px;height:44px;border-radius:10px;background:#4263d0;color:#fff;
        display:flex;align-items:center;justify-content:center;font-size:20px;font-weight:700;
        margin-bottom:14px;}
  h1{font-size:15px;font-weight:600;margin:0 0 6px;}
  p{font-size:12px;color:#5b6472;margin:0;}
  .bar{margin-top:18px;width:220px;height:3px;background:#e8eaee;border-radius:2px;overflow:hidden;}
  .bar i{display:block;height:100%;width:40%;background:#4263d0;border-radius:2px;
         animation:slide 1.1s ease-in-out infinite;}
  @keyframes slide{0%{transform:translateX(-100%)}100%{transform:translateX(350%)}}
</style></head>
<body>
  <div class="logo">译</div>
  <h1>学术文献翻译工具</h1>
  <p>正在启动本地服务，请稍候…</p>
  <div class="bar"><i></i></div>
</body></html>`;

  void splashWindow.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html));
  splashWindow.on('closed', () => {
    splashWindow = null;
  });
}

/* ------------------------------------------------------------------ */
/* 后端进程                                                            */
/* ------------------------------------------------------------------ */

/**
 * 启动后端并等待就绪。
 *
 * 握手方式：后端把实际监听的端口写入 `portFile`，这里轮询该文件。
 *
 * 为什么不用「读子进程 stdout」：
 *   以管道方式捕获子进程输出，在部分受限环境（沙箱、企业级杀软的进程防护）
 *   下会被直接拒绝，Windows 上表现为 `spawn EPERM`，导致桌面应用完全无法启动。
 *   写文件没有任何权限门槛，因此更稳健。
 *
 * @param {string} portFile 后端写端口的位置
 * @returns {Promise<string>} 后端基地址，例如 http://127.0.0.1:51808
 */
function startBackend(portFile) {
  return new Promise((resolve, reject) => {
    const backendPath = resolveBackendPath();
    if (!backendPath) {
      reject(new Error('未找到后端可执行文件。请先运行 npm run build:backend。'));
      return;
    }

    // 清掉上一次残留的端口文件，避免读到过期端口
    try {
      fs.rmSync(portFile, { force: true });
    } catch {
      /* ignore */
    }

    const env = {
      ...process.env,
      PYTHONUTF8: '1',
      PYTHONIOENCODING: 'utf-8',
      // PyInstaller 打包后 cryptography 需要它，避免 legacy provider 加载失败
      CRYPTOGRAPHY_OPENSSL_NO_LEGACY: '1',
    };

    backendProcess = spawn(
      backendPath,
      ['--port', '0', '--log-level', 'warning', '--port-file', portFile],
      {
        cwd: path.dirname(backendPath),
        env,
        windowsHide: true,
        // 关键：用 ignore 而不是 pipe，避免受限环境下 spawn 被拒
        stdio: 'ignore',
        detached: false,
      },
    );

    let settled = false;
    const startedAt = Date.now();

    const finish = (fn, arg) => {
      if (settled) return;
      settled = true;
      clearInterval(poller);
      fn(arg);
    };

    const poller = setInterval(() => {
      if (settled) return;

      // 后端进程已退出：立即失败，不必等超时
      if (backendProcess && backendProcess.exitCode !== null) {
        finish(
          reject,
          new Error(
            `后端进程已退出（code=${backendProcess.exitCode}）。\n` +
              '请检查杀毒软件是否拦截了随附的后端程序。',
          ),
        );
        return;
      }

      try {
        if (fs.existsSync(portFile)) {
          const text = fs.readFileSync(portFile, 'utf8').trim();
          const port = Number(text);
          if (Number.isInteger(port) && port > 0 && port < 65536) {
            diag('port file read: ' + port);
            finish(resolve, `http://127.0.0.1:${port}`);
            return;
          }
        }
      } catch {
        /* 文件可能正在被写入，下一轮再试 */
      }

      if (Date.now() - startedAt > STARTUP_TIMEOUT) {
        finish(
          reject,
          new Error(
            `后端启动超时（${Math.round(STARTUP_TIMEOUT / 1000)} 秒）。\n` +
              '请检查杀毒软件是否拦截了随附的后端程序。',
          ),
        );
      }
    }, 150);

    backendProcess.on('error', (error) => {
      finish(reject, new Error(`无法启动后端进程：${error.message}`));
    });

    backendProcess.on('exit', (code) => {
      const wasQuitting = quitting;
      backendProcess = null;
      if (!settled) {
        finish(reject, new Error(`后端进程意外退出（code=${code}）。`));
      } else if (!wasQuitting) {
        dialog.showErrorBox(
          '本地服务已停止',
          '后端服务意外退出，翻译功能将不可用。请重启本软件。',
        );
      }
    });
  });
}

function stopBackend() {
  if (backendStopping) return backendStopping;
  if (!backendProcess) return Promise.resolve();
  const proc = backendProcess;
  backendProcess = null;
  backendStopping = new Promise((resolve) => {
    const killDirect = () => { try { proc.kill(); } catch { /* 已退出 */ } };
    const timer = setTimeout(() => { killDirect(); resolve(); }, 3000);
    const done = () => { clearTimeout(timer); resolve(); };
    proc.once('exit', done);
    try {
    if (process.platform === 'win32') {
      // /T 连同子进程一起结束
      const killer = spawn('taskkill', ['/PID', String(proc.pid), '/T', '/F'], {
        windowsHide: true, stdio: 'ignore',
      });
      killer.once('error', killDirect);
      killer.once('exit', (code) => { if (code !== 0) killDirect(); });
    } else {
      proc.kill('SIGTERM');
    }
    } catch {
    try {
      proc.kill();
    } catch { done(); }
    }
  });
  return backendStopping;
}

/* ------------------------------------------------------------------ */
/* 主窗口                                                              */
/* ------------------------------------------------------------------ */

function createMainWindow(url) {
  let saved = {};
  try { saved = JSON.parse(fs.readFileSync(path.join(app.getPath('userData'), 'window-state.json'), 'utf8')); } catch { /* 初次启动 */ }
  const work = screen.getPrimaryDisplay().workAreaSize;
  mainWindow = new BrowserWindow({
    width: Math.min(work.width, Math.max(1000, Number(saved.width) || 1360)),
    height: Math.min(work.height, Math.max(700, Number(saved.height) || 900)),
    minWidth: 1000,
    minHeight: 700,
    show: false,
    backgroundColor: '#f3f5f9',
    title: '学术文献翻译工具',
    icon: path.join(__dirname, 'resources', 'icon.ico'),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      // 本软件是纯本地应用，禁用不需要的能力
      webSecurity: true,
      spellcheck: false,
    },
  });

  mainWindow.once('ready-to-show', () => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
    mainWindow.show();
    if (saved.maximized) mainWindow.maximize();
  });

  mainWindow.on('close', () => {
    try {
      const { width, height } = mainWindow.getNormalBounds();
      fs.writeFileSync(path.join(app.getPath('userData'), 'window-state.json'),
        JSON.stringify({ width, height, maximized: mainWindow.isMaximized() }));
      session.defaultSession.flushStorageData();
    } catch (error) { diag('save window state failed: ' + error.message); }
  });
  mainWindow.webContents.on('did-start-loading', () => { rendererReady = false; });

  // 外部链接（如 DeepSeek 官网）用系统浏览器打开，不在应用内导航
  mainWindow.webContents.setWindowOpenHandler(({ url: target }) => {
    openExternal(target);
    return { action: 'deny' };
  });

  // 阻止应用内跳转到外部站点
  mainWindow.webContents.on('will-navigate', (event, target) => {
    if (!isAppUrl(target)) {
      event.preventDefault();
      openExternal(target);
    }
  });
  mainWindow.webContents.on('will-attach-webview', (event) => event.preventDefault());
  mainWindow.webContents.on('did-fail-load', (_event, code, description, _url, mainFrame) => {
    if (mainFrame && code !== -3) {
      diag('main page failed: ' + code + ' ' + description);
      dialog.showErrorBox('页面加载失败', '请重新启动软件。若持续失败，请检查本地服务是否被拦截。');
      app.quit();
    }
  });

  void mainWindow.loadURL(url);

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

/* ------------------------------------------------------------------ */
/* 应用生命周期                                                        */
/* ------------------------------------------------------------------ */

// 单实例：已有窗口时聚焦而不是再开一个（避免端口与资源重复占用）
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', (_event, args) => {
    queuePdf(pdfFromArgs(args));
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  // 桌面版不需要默认菜单栏，但保留基本快捷键（复制/粘贴/缩放/退出）
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      {
        label: '文件',
        submenu: [
          {
            label: '打开文献…', accelerator: 'CmdOrCtrl+O',
            click: async () => {
              try {
                const file = await pickPdf();
                if (file) {
                  pdfRequest += 1;
                  pendingPdfPath = null;
                  pendingPdfPayload = file;
                  void deliverPendingPdf();
                }
              } catch (error) { dialog.showErrorBox('无法打开文献', error.message); }
            },
          },
          { type: 'separator' },
          { role: 'quit', label: '退出' },
        ],
      },
      {
        label: '编辑',
        submenu: [
          { role: 'undo', label: '撤销' },
          { role: 'redo', label: '重做' },
          { type: 'separator' },
          { role: 'cut', label: '剪切' },
          { role: 'copy', label: '复制' },
          { role: 'paste', label: '粘贴' },
          { role: 'selectAll', label: '全选' },
        ],
      },
      {
        label: '视图',
        submenu: [
          { role: 'reload', label: '重新加载' },
          { role: 'toggleDevTools', label: '开发者工具' },
          { type: 'separator' },
          { role: 'resetZoom', label: '实际大小' },
          { role: 'zoomIn', label: '放大' },
          { role: 'zoomOut', label: '缩小' },
          { type: 'separator' },
          { role: 'togglefullscreen', label: '全屏' },
        ],
      },
    ]),
  );

  app.whenReady().then(async () => {
    diag('whenReady resolved; isPackaged=' + app.isPackaged);
    diag('resolveBackendPath -> ' + resolveBackendPath());
    registerDesktopBridge();
    registerAppProtocol();
    createSplash();
    diag('splash created');

    // 端口握手的临时文件（放在用户数据目录，保证可写）
    const portFile = path.join(app.getPath('userData'), 'backend-port.txt');

    try {
      baseUrl = await startBackend(portFile);
      diag('backend ready at ' + baseUrl);
      createMainWindow(APP_URL);
      diag('main window created');
    } catch (error) {
      diag('startup failed: ' + (error && error.message));
      if (splashWindow && !splashWindow.isDestroyed()) {
        splashWindow.close();
        splashWindow = null;
      }
      dialog.showErrorBox(
        '启动失败',
        `${error && error.message ? error.message : String(error)}\n\n` +
          '可以尝试：\n' +
          '1. 重新启动本软件\n' +
          '2. 检查杀毒软件是否拦截了随附的后端程序\n' +
          '3. 若为源码运行，请先执行 npm run build:backend',
      );
      app.quit();
    }
  });

  app.on('window-all-closed', () => {
    app.quit();
  });

  app.on('before-quit', (event) => {
    if (quitting) return;
    event.preventDefault();
    quitting = true;
    void stopBackend().finally(() => app.quit());
  });

  // 兜底：进程被强制结束前也尝试回收后端
  process.on('exit', stopBackend);
  process.on('SIGINT', () => {
    app.quit();
  });
}
