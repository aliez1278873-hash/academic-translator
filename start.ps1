# ============================================================================
# 一键启动脚本（Windows PowerShell）
# ============================================================================
# 用法：
#   .\start.ps1
#
# 会分别启动后端（8000）与前端（5173），并等待就绪后提示访问地址。
# 按 Ctrl + C 停止（会同时结束后端与前端进程）。
#
# 首次使用前请先安装依赖：
#   cd academic-translator\backend ; pip install -r requirements.txt
#   cd academic-translator\frontend ; npm install
# ============================================================================

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

$backendDir = Join-Path $root 'academic-translator\backend'
$frontendDir = Join-Path $root 'academic-translator\frontend'

# ---- 检查 .env ----
if (-not (Test-Path (Join-Path $root '.env'))) {
    Write-Host '[提示] 未找到 .env 文件。' -ForegroundColor Yellow
    Write-Host '       可以复制 .env.example 为 .env 并填入 DEEPSEEK_API_KEY，' -ForegroundColor Yellow
    Write-Host '       也可以启动后在界面右上角「设置」中填写。' -ForegroundColor Yellow
    Write-Host ''
}

# ---- 选择 Python 解释器 ----
$python = $null
foreach ($candidate in @(
        (Join-Path $backendDir '.venv\Scripts\python.exe'),
        'python',
        'py'
    )) {
    try {
        $resolved = Get-Command $candidate -ErrorAction Stop
        $python = $resolved.Source
        break
    }
    catch { continue }
}
if (-not $python) {
    Write-Host '[错误] 未找到 Python，请先安装 Python 3.10+。' -ForegroundColor Red
    exit 1
}
Write-Host "[1/3] 使用 Python: $python" -ForegroundColor Cyan

# ---- 启动后端 ----
Write-Host '[2/3] 启动后端 (http://127.0.0.1:8000) ...' -ForegroundColor Cyan
$backend = Start-Process -FilePath $python `
    -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000' `
    -WorkingDirectory $backendDir -PassThru -NoNewWindow

# ---- 启动前端 ----
Write-Host '[3/3] 启动前端 (http://localhost:5173) ...' -ForegroundColor Cyan
$npm = (Get-Command npm -ErrorAction SilentlyContinue).Source
if (-not $npm) {
    Write-Host '[错误] 未找到 npm，请先安装 Node.js 20+。' -ForegroundColor Red
    Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue
    exit 1
}
$frontend = Start-Process -FilePath $npm `
    -ArgumentList 'run', 'dev' `
    -WorkingDirectory $frontendDir -PassThru -NoNewWindow

# ---- 等待后端就绪 ----
$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 700
    try {
        $null = Invoke-RestMethod 'http://127.0.0.1:8000/api/health' -TimeoutSec 2
        $ready = $true
        break
    }
    catch { continue }
}

Write-Host ''
if ($ready) {
    Write-Host '==============================================================' -ForegroundColor Green
    Write-Host ' 已启动完成，请在浏览器打开： http://localhost:5173' -ForegroundColor Green
    Write-Host ' 后端接口文档：              http://127.0.0.1:8000/docs' -ForegroundColor Green
    Write-Host '==============================================================' -ForegroundColor Green
}
else {
    Write-Host '后端在 15 秒内未就绪，请查看上方后端日志排查。' -ForegroundColor Yellow
}
Write-Host '按 Ctrl + C 停止服务。' -ForegroundColor DarkGray

# ---- 等待并清理 ----
try {
    Wait-Process -Id $backend.Id, $frontend.Id -ErrorAction SilentlyContinue
}
finally {
    Write-Host ''
    Write-Host '正在停止服务 ...' -ForegroundColor DarkGray
    Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue
    Stop-Process -Id $frontend.Id -Force -ErrorAction SilentlyContinue
}
