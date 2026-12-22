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

$node = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $node) {
    Write-Host '[错误] 未找到 Node.js，请先安装 Node.js 20+。' -ForegroundColor Red
    exit 1
}
$viteEntry = 'node_modules/vite/bin/vite.js'
if (-not (Test-Path -LiteralPath (Join-Path $frontendDir $viteEntry) -PathType Leaf)) {
    throw '前端依赖未安装。请在 academic-translator/frontend 运行 npm install。'
}
& $python -c 'import uvicorn, fastapi'
if ($LASTEXITCODE -ne 0) {
    throw '后端依赖未安装。请在 academic-translator/backend 运行 pip install -r requirements.txt。'
}

foreach ($port in @(8000, 5173)) {
    $probe = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try {
        $probe.ExclusiveAddressUse = $true
        $probe.Start()
    }
    catch [Net.Sockets.SocketException] {
        throw "本机端口 $port 无法使用。请关闭占用端口的服务后重试。"
    }
    finally {
        $probe.Stop()
    }
}

if ($PSVersionTable.PSEdition -eq 'Desktop' -and -not ('TranslatorProcessTree' -as [type])) {
    # Windows PowerShell 5.1 的 .NET Framework 没有 Process.Kill(entireProcessTree)。
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;

public static class TranslatorProcessTree
{
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct ProcessEntry
    {
        public uint Size, Usage, Id;
        public UIntPtr DefaultHeap;
        public uint ModuleId, Threads, ParentId;
        public int Priority;
        public uint Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string Executable;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr CreateToolhelp32Snapshot(uint flags, uint processId);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool Process32First(IntPtr snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern bool Process32Next(IntPtr snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);

    public static void Stop(Process root)
    {
        const uint processSnapshot = 2;
        IntPtr snapshot = CreateToolhelp32Snapshot(processSnapshot, 0);
        if (snapshot == new IntPtr(-1)) throw new Win32Exception();

        var children = new Dictionary<int, List<int>>();
        try
        {
            var entry = new ProcessEntry { Size = (uint)Marshal.SizeOf(typeof(ProcessEntry)) };
            if (!Process32First(snapshot, ref entry)) throw new Win32Exception();
            do
            {
                int parent = (int)entry.ParentId;
                List<int> ids;
                if (!children.TryGetValue(parent, out ids)) children[parent] = ids = new List<int>();
                ids.Add((int)entry.Id);
            } while (Process32Next(snapshot, ref entry));
        }
        finally { CloseHandle(snapshot); }

        StopChildren(root.Id, children);
        if (!root.HasExited) root.Kill();
    }

    private static void StopChildren(int parent, Dictionary<int, List<int>> children)
    {
        List<int> ids;
        if (!children.TryGetValue(parent, out ids)) return;
        children.Remove(parent);
        foreach (int id in ids)
        {
            StopChildren(id, children);
            try { using (var child = Process.GetProcessById(id)) child.Kill(); }
            catch (ArgumentException) { /* The process already exited. */ }
            catch (InvalidOperationException) { /* The process exited before Kill. */ }
        }
    }
}
'@
}

function Stop-StartedProcessTree($process) {
    if ($process -and -not $process.HasExited) {
        # Windows 虚拟环境的 Python 和 Vite 都可能启动子进程。
        if ($PSVersionTable.PSEdition -eq 'Core') {
            $process.Kill($true)
        }
        else {
            [TranslatorProcessTree]::Stop($process)
        }
    }
}

$backend = $null
$frontend = $null
try {
    Write-Host '[2/3] 启动后端 (http://127.0.0.1:8000) ...' -ForegroundColor Cyan
    $backend = Start-Process -FilePath $python `
        -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000' `
        -WorkingDirectory $backendDir -PassThru -NoNewWindow

    Write-Host '[3/3] 启动前端 (http://localhost:5173) ...' -ForegroundColor Cyan
    # package.json 的 dev 脚本直接执行 Vite。保留 Vite 的进程句柄以便退出时清理。
    $frontend = Start-Process -FilePath $node.Source `
        -ArgumentList $viteEntry, '--host', '127.0.0.1', '--strictPort' `
        -WorkingDirectory $frontendDir -PassThru -NoNewWindow

    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    $ready = $false
    while (-not $backend.HasExited -and -not $frontend.HasExited -and [DateTime]::UtcNow -lt $deadline) {
        try {
            $health = Invoke-RestMethod 'http://127.0.0.1:5173/api/health' -TimeoutSec 2
            if ($health.status -eq 'ok' -and -not $backend.HasExited -and -not $frontend.HasExited) {
                $ready = $true
                break
            }
        }
        catch { }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) {
        throw '前端或后端启动失败或未能就绪，请检查上方日志和端口占用。'
    }

    Write-Host '已启动完成，请在浏览器打开 http://localhost:5173' -ForegroundColor Green
    Write-Host '后端接口文档 http://127.0.0.1:8000/docs' -ForegroundColor Green
    Write-Host '按 Ctrl + C 停止服务。' -ForegroundColor DarkGray

    while (-not $backend.HasExited -and -not $frontend.HasExited) {
        Start-Sleep -Milliseconds 500
    }
    throw '一个服务已退出，正在停止其余服务。请检查上方日志。'
}
finally {
    try {
        Stop-StartedProcessTree $frontend
    }
    finally {
        Stop-StartedProcessTree $backend
    }
}
