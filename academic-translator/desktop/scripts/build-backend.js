/**
 * 构建后端：用 PyInstaller 把 FastAPI 后端打成独立可执行文件，
 * 并把前端产物放到可执行文件同级目录，供后端托管。
 *
 * 产物：desktop/build/backend/academic-translator-server/
 *         ├── academic-translator-server.exe
 *         ├── _internal/...
 *         └── frontend/            <- 前端静态文件
 */

const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const desktopDir = path.resolve(__dirname, '..');
const backendDir = path.resolve(desktopDir, '..', 'backend');
const frontendDist = path.resolve(desktopDir, '..', 'frontend', 'dist');

const buildRoot = path.join(desktopDir, 'build');
const distDir = path.join(buildRoot, 'backend');
const workDir = path.join(buildRoot, 'pyinstaller-work');
const specDir = path.join(buildRoot, 'pyinstaller-spec');
const outDir = path.join(distDir, 'academic-translator-server');
const modelDir = path.join(backendDir, 'models', 'argos-en-zh-1.9');

/**
 * 排除无关的巨型依赖。
 *
 * 必要性：若在 conda 这类「什么都装了」的环境里打包，
 * PyInstaller 会被各种 hook 牵连进 matplotlib/numpy 等完全用不到的包，
 * 不仅体积暴涨，还会因为 numpy 在隔离环境中加载失败而直接打包报错。
 */
const EXCLUDES = [
  'matplotlib', 'scipy', 'pandas', 'IPython', 'ipykernel', 'jupyter', 'notebook',
  'PIL', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'tkinter', 'test', 'unittest', 'pydoc',
  'setuptools', 'pip', 'wheel', 'pytest', 'docutils', 'sphinx', 'nbformat', 'nbconvert',
  'sqlalchemy', 'h5py', 'tables', 'sklearn', 'skimage', 'sympy', 'numba', 'cupy',
  'torch', 'tensorflow', 'cv2', 'bokeh', 'plotly', 'seaborn', 'statsmodels',
];

/** uvicorn 的动态导入需要显式声明，否则运行时会找不到。 */
const HIDDEN_IMPORTS = [
  'uvicorn.logging',
  'uvicorn.loops',
  'uvicorn.loops.auto',
  'uvicorn.protocols',
  'uvicorn.protocols.http',
  'uvicorn.protocols.http.auto',
  'uvicorn.protocols.websockets',
  'uvicorn.protocols.websockets.auto',
  'uvicorn.lifespan',
  'uvicorn.lifespan.on',
];

/**
 * 找出一个「装了 PyInstaller 的」Python 解释器。
 *
 * 注意：Windows 上 PATH 里的 `python` 往往是 Microsoft Store 的占位程序，
 * 执行后会打开商店而不是运行脚本。因此这里优先探测常见的真实安装位置
 * （Anaconda / 官方安装包），最后才回退到 PATH。
 *
 * 探测只使用退出码（stdio: 'ignore'），不通过管道捕获输出 ——
 * 这样在任何受限环境下都能工作，也避免探测过程刷屏。
 */
function findPython() {
  const home = process.env.USERPROFILE || process.env.HOME || '';
  const localAppData = process.env.LOCALAPPDATA || '';

  const candidates = [
    process.env.PYTHON,
    path.join(backendDir, '.venv', 'Scripts', 'python.exe'),
    path.join(backendDir, '.venv', 'bin', 'python'),
    path.join(home, 'anaconda3', 'python.exe'),
    path.join(home, 'miniconda3', 'python.exe'),
    path.join(localAppData, 'anaconda3', 'python.exe'),
    path.join(localAppData, 'Programs', 'Python', 'Python313', 'python.exe'),
    path.join(localAppData, 'Programs', 'Python', 'Python312', 'python.exe'),
    path.join(localAppData, 'Programs', 'Python', 'Python311', 'python.exe'),
    path.join(localAppData, 'Programs', 'Python', 'Python310', 'python.exe'),
    path.join(process.env.ProgramFiles || '', 'Python313', 'python.exe'),
    path.join(process.env.ProgramFiles || '', 'Python312', 'python.exe'),
    'py',
    'python3',
    'python',
  ].filter(Boolean);

  for (const candidate of candidates) {
    if (candidate.includes(path.sep) && !fs.existsSync(candidate)) continue;
    const probe = spawnSync(candidate, ['-c', 'import PyInstaller, ctranslate2, sentencepiece'], {
      stdio: 'ignore',
      shell: false,
    });
    if (probe.status === 0) return candidate;
  }
  return null;
}

function run(command, args, cwd) {
  console.log(`\n$ ${command} ${args.join(' ')}`);
  const result = spawnSync(command, args, { cwd, stdio: 'inherit', shell: false });
  if (result.status !== 0) {
    console.error(`\n命令失败（exit ${result.status}）`);
    process.exit(result.status ?? 1);
  }
}

console.log('=== 构建后端可执行文件 ===');

const python = findPython();
if (!python) {
  console.error(
    '未找到可用的 Python（或未安装 PyInstaller）。\n\n请先执行：\n  pip install -r "' +
      path.join(backendDir, 'requirements.txt') +
      '"\n  pip install pyinstaller\n\n' +
      '若使用非默认解释器，可设置环境变量 PYTHON 指向它。',
  );
  process.exit(1);
}
console.log(`使用 Python: ${python}`);

if (!fs.existsSync(path.join(modelDir, 'model', 'model.bin'))) {
  throw new Error('缺少内置英译中模型，请运行 backend/scripts/prepare_local_model.py 后重新构建。');
}

if (!fs.existsSync(path.join(frontendDist, 'index.html'))) {
  console.error(
    `未找到前端产物：${frontendDist}\n请先运行：npm run build:frontend`,
  );
  process.exit(1);
}

// 清掉上一次的产物，避免残留文件混入
for (const dir of [outDir, workDir, specDir]) {
  const relative = path.relative(buildRoot, path.resolve(dir));
  if (!relative || relative.startsWith('..') || path.isAbsolute(relative)) {
    throw new Error(`拒绝清理构建目录之外的路径：${dir}`);
  }
  fs.rmSync(dir, { recursive: true, force: true });
}

const args = [
  '-m', 'PyInstaller',
  '--noconfirm', '--clean', '--onedir', '--console',
  '--name', 'academic-translator-server',
  '--distpath', distDir,
  '--workpath', workDir,
  '--specpath', specDir,
  '--collect-submodules', 'app',
  '--collect-binaries', 'ctranslate2',
];
for (const mod of HIDDEN_IMPORTS) args.push('--hidden-import', mod);
for (const mod of EXCLUDES) args.push('--exclude-module', mod);
args.push('desktop_launcher.py');

run(python, args, backendDir);

// 把前端产物放到可执行文件同级目录（backend/main.py 会从这里托管）
const target = path.join(outDir, 'frontend');
if (path.dirname(path.resolve(target)) !== path.resolve(outDir)) throw new Error('前端目标路径越界');
fs.rmSync(target, { recursive: true, force: true });
fs.cpSync(frontendDist, target, { recursive: true });
fs.cpSync(modelDir, path.join(outDir, 'models', path.basename(modelDir)), { recursive: true });

if (!fs.existsSync(path.join(outDir, 'academic-translator-server.exe')) &&
    !fs.existsSync(path.join(outDir, 'academic-translator-server'))) {
  console.error('未找到构建出的可执行文件，打包可能失败。');
  process.exit(1);
}

const totalBytes = (function size(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).reduce((sum, entry) => {
    const full = path.join(dir, entry.name);
    return sum + (entry.isDirectory() ? size(full) : fs.statSync(full).size);
  }, 0);
})(outDir);

console.log(`\n后端构建完成：${outDir}`);
console.log(`体积：${(totalBytes / 1024 / 1024).toFixed(1)} MB`);
