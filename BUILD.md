# 桌面版构建与分发指南

面向开发者：如何从源码构建出可分发给他人的安装包。

1.3.1 随包提供 OPUS-MT 英译中模型、推理运行时和中文 PDF 字符映射。必须重新执行 `build:backend`，让 PyInstaller 将最新 Python 源码编译到桌面后端；仅复制前端产物无法更新翻译逻辑。包内 `/api/status` 与 `/api/meta/prompt` 应报告 `prompt_version: academic-v2`。

---

## 一键构建

```powershell
cd academic-translator\desktop

# 首次构建时准备 CPU 推理环境、模型和前端依赖（从 desktop 目录执行）
python -m venv ..\backend\.venv
..\backend\.venv\Scripts\python -m pip install -r ..\backend\requirements.txt pyinstaller
# 仅当 backend/models 中缺少模型时执行
if (!(Test-Path ..\backend\models\argos-en-zh-1.9\model\model.bin)) { python ..\backend\scripts\prepare_local_model.py }
npm ci --prefix ..\frontend
# 首次：安装依赖（会自动下载 Electron 二进制，约 100MB）
npm install

# 生成应用图标（可选，仓库里已有）
python scripts\make-icon.py

# 构建（前端 + 后端 + 安装包）
npm run dist:win
```

产物在 `academic-translator/desktop/build/installer/`：

| 文件 | 说明 |
| --- | --- |
| `学术文献翻译工具-安装程序-1.3.1.exe` | NSIS 安装程序（按用户安装，无需管理员） |
| `学术文献翻译工具-1.3.1-x64.zip` | 免安装便携版（解压即用） |
| `win-unpacked/` | 未打包目录，调试用 |

也可以分步执行：

```powershell
npm run build:frontend   # 只构建前端 → frontend/dist
npm run build:backend    # 只构建后端 → desktop/build/backend
npm run dist:win         # 前端 + 后端 + 打包
```

---

## 架构说明

```
学术文献翻译工具.exe                 ← Electron 主进程（main.js）
└── resources/
    ├── app.asar                    ← Electron 主进程代码
    └── backend/
        ├── academic-translator-server.exe   ← PyInstaller 打包的 FastAPI 后端
        ├── _internal/                       ← Python 运行时与依赖
        └── frontend/                        ← 前端构建产物（由后端托管）
```

启动流程：

1. Electron 主进程启动 `academic-translator-server.exe --port 0 --port-file <路径>`
2. 后端挑选一个**空闲端口**，把端口号写入该文件
3. Electron 轮询该文件，拿到本地服务地址 `http://127.0.0.1:<port>`
4. 界面实际加载固定的 `app://translator/`，安全协议处理器将资源和 API 请求转发给上述本地服务，保留流式输出
5. 固定的应用 origin 让 IndexedDB 历史、缓存和外观设置跨启动保留；前端与 API 同源

桌面运行时锁定为 **Electron 44.4.3**（[Electron 44 发布说明](https://www.electronjs.org/blog/electron-44-0)）。旧 Electron 33 的 Chromium 不支持当前 PDF.js 使用的 `Uint8Array.toHex`，会在打开 PDF 时失败，因此必须安装新版运行时。渲染器保持 `sandbox: true`、`contextIsolation: true`、`nodeIntegration: false`；`preload.js` 只暴露原生 PDF 导入接口。

Windows 的 Python MIME 数据可能把 `.mjs` 返回为 `text/plain`。桌面协议处理器会校正 JavaScript 模块的 MIME 类型，确保 PDF.js worker 正常加载。

### 为什么用「文件握手」而不是读子进程 stdout

以管道方式捕获子进程输出，在部分受限环境（沙箱、企业级杀软的进程防护）下会被
直接拒绝，Windows 上表现为 `spawn EPERM`，导致桌面应用完全无法启动。
写文件没有任何权限门槛，因此更稳健。

同理，Electron 用 `stdio: 'ignore'` 启动后端。

---

## 常见构建问题

### 1. `OpenSSL 3.0's legacy provider failed to load`

PyInstaller 打包后 `cryptography` 可能无法加载 OpenSSL legacy provider。

**已修复**：`desktop_launcher.py` 在导入任何加密模块**之前**设置
`CRYPTOGRAPHY_OPENSSL_NO_LEGACY=1`。本项目只用 AES-256-GCM（现代算法），
不需要 legacy provider。

### 2. `RuntimeError: Child process call to mpl_data_dir() failed` / numpy 报错

在 conda 这类「什么都装了」的环境里打包时，PyInstaller 会被各种 hook 牵连进
matplotlib / numpy 等完全用不到的包，导致体积暴涨甚至打包失败。

**已修复**：`scripts/build-backend.js` 里维护了一份 `EXCLUDES` 列表主动排除它们。
如果你新增了依赖却被打包时排除，请检查该列表。

### 3. `Cannot create symbolic link : 客户端没有所需的特权`

electron-builder 下载的 `winCodeSign` 归档里含 macOS 符号链接，Windows 上
解压需要「创建符号链接」的权限。

**解决办法（任选其一）**：

- **以管理员身份运行构建**（本仓库实际采用的方式）：
  ```powershell
  Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile","-ExecutionPolicy","Bypass","-File","<构建脚本>"
  ```
- 或开启 Windows **开发者模式**（设置 → 系统 → 开发者选项）
- 仅构建 Windows 时，也可以将该工具归档中的 Windows 文件解压到 `ELECTRON_BUILDER_CACHE/winCodeSign/winCodeSign-2.6.0/`，省略包含符号链接的 `darwin/` 目录后重试。此目录应包含 `rcedit-x64.exe`、`windows-10/` 等原始 Windows 工具，不需要修改应用配置或关闭渲染器沙箱。

### 4. `remove ... academic-translator-server.exe: Access is denied`

上一次运行残留的后端进程仍占用文件。先结束它：

```powershell
Get-Process academic-translator-server -ErrorAction SilentlyContinue | Stop-Process -Force
Remove-Item -Recurse -Force academic-translator\desktop\build\installer
```

### 5. `未找到可用的 Python（或未安装 PyInstaller）`

```powershell
pip install -r academic-translator\backend\requirements.txt
pip install pyinstaller
```

若使用非默认解释器，设置环境变量 `PYTHON` 指向它。
注意 Windows 上 PATH 里的 `python` 可能是 Microsoft Store 的占位程序
（执行后会打开商店），构建脚本已优先探测 Anaconda / 官方安装位置。

### 6. 加速下载（国内网络）

```powershell
$env:ELECTRON_MIRROR = 'https://npmmirror.com/mirrors/electron/'
$env:ELECTRON_BUILDER_BINARIES_MIRROR = 'https://npmmirror.com/mirrors/electron-builder-binaries/'
```

---

## 分发

### 方式一：GitHub Releases（推荐，有直链）

```bash
# 1. 在 GitHub 建一个仓库，把项目推上去
git init
git add .
git commit -m "学术文献翻译工具 v1.3.1"
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main

# 2. 打标签并推送（会自动创建 Release 页面草稿）
git tag v1.3.1
git push origin v1.3.1
```

然后在 GitHub 仓库页面 → **Releases** → **Draft a new release**：
- 选择标签 `v1.3.1`
- 把 `学术文献翻译工具-安装程序-1.3.1.exe` 和
  `学术文献翻译工具-1.3.1-x64.zip` 拖进附件区
- 发布后即可得到形如
  `https://github.com/<你>/<仓库>/releases/download/v1.3.1/学术文献翻译工具-安装程序-1.3.1.exe`
  的**直接下载链接**

> 提示：仓库里**不要**提交 `.env` 与 `key_store.json`（已在 `.gitignore` 中）。
> 打包产物（97–128 MB）建议只作为 Release 附件，不要提交进仓库。

### 方式二：网盘

蓝奏云（对 100 MB 以内文件友好）、百度网盘、阿里云盘等均可，直接分享链接。
注意部分网盘会限制单文件大小或要求客户端。

### 方式三：本地局域网分享

临时给同一网络的同事用时，可以用 Python 起一个静态服务器：

```powershell
cd academic-translator\desktop\build\installer
python -m http.server 8080
```

然后让对方访问 `http://<你的局域网IP>:8080/`。

### 附上校验值

建议在发布说明里附上 SHA256，方便别人校验文件完整性：

```powershell
Get-FileHash .\学术文献翻译工具-安装程序-1.3.1.exe -Algorithm SHA256
```

---

## 代码签名（可选）

未签名的程序会触发 SmartScreen 警告。若你有代码签名证书：

```powershell
$env:CSC_LINK = 'C:\path\to\cert.pfx'
$env:CSC_KEY_PASSWORD = '证书密码'
npm run dist:win
```

没有证书时跳过即可，不影响功能。

---

## 发布前自检清单

```powershell
# 1. 后端测试
cd academic-translator\backend
python -m pytest tests\ -q

# 2. 前端类型检查与单元测试
cd ..\frontend
npx tsc -b
npm test

# 3. 浏览器端交互验证（需先启动前后端）
cd ..\..\verify
python verify_frontend.py

# 4. 构建并安装验证
cd ..\academic-translator\desktop
npm run dist:win
# 双击 build\installer\学术文献翻译工具-安装程序-1.3.1.exe 安装后运行
```
