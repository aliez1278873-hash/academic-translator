"""桌面版后端入口。

被 Electron 以子进程方式启动，职责：
  1. 选择一个可用端口（默认自动挑选，避免与其它程序冲突）
  2. 启动 uvicorn 提供 API 与前端静态文件
  3. 通过 stdout 打印 `@@DSH_READY <port>@@` 标记，告知父进程「已就绪 + 端口号」

为什么用 stdout 握手而不是固定端口：
  固定端口一旦被占用（用户可能同时装了别的东西占用 8000），程序就会启动失败。
  自动挑端口 + 握手标记可以让桌面版在任何机器上稳定启动。

单独运行（不开 Electron）也可以：
    python desktop_launcher.py --port 8000
"""

from __future__ import annotations

import os

# 必须在导入 cryptography / 任何加密相关模块**之前**设置。
#
# 原因：PyInstaller 打包后，cryptography 会尝试加载 OpenSSL 的 legacy provider
# 并在失败时抛 RuntimeError（"OpenSSL 3.0's legacy provider failed to load"）。
# 本项目只用 AES-256-GCM（现代算法，不需要 legacy provider），因此显式声明
# 「不使用 legacy 算法」即可，同时这也让程序在无法加载该 provider 时正常工作。
os.environ.setdefault("CRYPTOGRAPHY_OPENSSL_NO_LEGACY", "1")
# Windows 默认可能是 GBK，统一成 UTF-8，避免中文路径/日志出问题
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

import argparse
import socket
import sys
from pathlib import Path

# 已就绪标记：Electron 主进程通过解析这一行获知端口
READY_PREFIX = "@@DSH_READY"
READY_SUFFIX = "@@"


def _pick_free_port(preferred: int = 0) -> int:
    """挑选一个可用端口。

    :param preferred: 0 表示让操作系统自动分配；非 0 时若被占用则回退到自动分配。
    """
    if preferred:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", preferred))
                return preferred
            except OSError:
                pass  # 被占用，继续走自动分配

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _resource_dir() -> Path:
    """打包后资源所在目录（PyInstaller onedir 下就是可执行文件所在目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _write_port_file(path: Path, port: int) -> None:
    """把实际监听的端口写入文件，供父进程（Electron）读取。

    为什么用文件而不是 stdout 管道：
      以管道方式捕获子进程输出在部分受限环境（包括某些沙箱与企业级杀软的
      进程防护）下会被直接拒绝（Windows 上表现为 `spawn EPERM`），
      导致整个桌面应用无法启动。写文件没有任何权限门槛，更稳健。
    同时仍然保留 stdout 标记，方便在终端手动运行时观察。
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # 先写临时文件再原子替换，避免父进程读到写了一半的内容
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(str(port), encoding="utf-8")
        temp.replace(path)
    except OSError as exc:
        print(f"{READY_PREFIX} ERROR 无法写入端口文件: {exc} {READY_SUFFIX}", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="学术文献翻译工具 桌面版后端")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机）")
    parser.add_argument("--port", type=int, default=0, help="监听端口，0=自动选择")
    parser.add_argument("--log-level", default="info", help="日志级别")
    parser.add_argument(
        "--port-file",
        default="",
        help="把实际监听的端口写入该文件（桌面版用文件握手，避免依赖 stdout 管道）",
    )
    args = parser.parse_args(argv)

    # 让后端找到随程序分发的前端文件
    frontend_dir = _resource_dir() / "frontend"
    if frontend_dir.is_dir() and "FRONTEND_DIR" not in os.environ:
        os.environ["FRONTEND_DIR"] = str(frontend_dir)

    port = _pick_free_port(args.port)

    # 关键：先打印就绪标记再启动服务？
    # 不行 —— 必须等服务真正可接受连接后再打印，否则 Electron 会拿到端口却连不上。
    # 因此这里用 uvicorn 的 Server 对象手动控制启动流程。
    import uvicorn

    from app.main import create_app

    config = uvicorn.Config(
        create_app(),
        host=args.host,
        port=port,
        log_level=args.log_level,
        # 桌面版不需要 reload / workers
        reload=False,
        access_log=False,
    )
    server = uvicorn.Server(config)

    # uvicorn 的 startup 完成后会置位 started；用一个后台线程轮询并打印标记
    import threading
    import time

    def _announce_when_ready() -> None:
        port_file = Path(args.port_file).expanduser() if args.port_file else None

        deadline = time.time() + 30
        while time.time() < deadline:
            if getattr(server, "started", False):
                break
            if getattr(server, "should_exit", False):
                return
            time.sleep(0.05)
        else:
            print(f"{READY_PREFIX} ERROR 启动超时 {READY_SUFFIX}", flush=True)
            return

        # 再确认端口真的可连接，避免父进程拿到端口却连不上
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.settimeout(1.0)
            probe.connect((args.host, port))
        except OSError:
            print(f"{READY_PREFIX} ERROR 端口不可连接 {READY_SUFFIX}", flush=True)
            return
        finally:
            probe.close()

        if port_file is not None:
            _write_port_file(port_file, port)
        print(f"{READY_PREFIX} {port} {READY_SUFFIX}", flush=True)

    watcher = threading.Thread(target=_announce_when_ready, daemon=True)
    watcher.start()

    try:
        server.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
