"""FastAPI 应用入口。

职责：
- 装配路由与 CORS；
- 统一异常处理，把一切异常转换为**用户能看懂的中文错误体**，
  绝不把底层堆栈返回给前端；
- 启动时打印安全提示（是否已配置 Key，但绝不打印 Key 内容）。
"""

from __future__ import annotations

import logging
import os
import sys
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.api import cache_api, settings_api, system, translate
from app.config import get_settings
from app.errors import AppError, ErrorCode
from app.logging_config import setup_logging
from app.models.schemas import ErrorResponse
from app.services.key_store import api_key_store

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """启动横幅：明确告知 Key 配置状态，但绝不打印 Key 内容。"""
    settings = get_settings()

    if not api_key_store.is_configured():
        key_state = "未配置 —— 请在设置页填写，或在 .env 中设置 DEEPSEEK_API_KEY"
    else:
        source_label = {
            "env": "环境变量 DEEPSEEK_API_KEY",
            "saved": "已加密保存的密钥文件（重启后自动读取）",
            "runtime": "本次运行内存（重启后需重新填写）",
        }.get(api_key_store.source(), api_key_store.source())
        # 只打印掩码，绝不打印明文
        key_state = f"已配置 {api_key_store.masked()}（来源: {source_label}）"

    logger.info("=" * 62)
    logger.info("学术文献翻译工具后端 v%s 已启动", __version__)
    logger.info("模型: %s @ %s", settings.deepseek_model, settings.deepseek_base_url)
    logger.info("API Key: %s", key_state)
    if not api_key_store.persistence_available():
        logger.warning(
            "提示：API Key 加密保存当前不可用（%s）。"
            "本次会话的 Key 不会持久化；也可改用 .env 中的 DEEPSEEK_API_KEY。",
            api_key_store.persistence_error() or "未知原因",
        )
    logger.info("=" * 62)
    yield


def create_app() -> FastAPI:
    setup_logging()
    settings = get_settings()

    app = FastAPI(
        title="专业学术文献翻译工具 API",
        version=__version__,
        description=(
            "面向学术论文阅读的翻译后端。"
            "DeepSeek API Key 仅保存在服务端，前端无法获取。"
        ),
        docs_url="/docs",
        redoc_url=None,
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        # 本地单用户工具：允许常规方法即可
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept"],
        max_age=600,
    )

    app.include_router(system.router, prefix="/api")
    app.include_router(translate.router, prefix="/api")
    app.include_router(settings_api.router, prefix="/api")
    app.include_router(cache_api.router, prefix="/api")

    _register_exception_handlers(app)

    # 必须在所有 API 路由之后挂载：桌面版由后端直接托管前端静态文件，
    # 这样 Electron 只需加载一个 http URL —— 同源、无 CORS、也避免 file:// 的路径问题。
    _mount_frontend(app)

    return app


def _mount_frontend(app: FastAPI) -> None:
    """托管已构建的前端（dist）。

    查找顺序：
      1. 环境变量 FRONTEND_DIR 指定的目录（开发/自定义部署）
      2. 打包后随程序分发的 frontend 目录（PyInstaller 的 sys._MEIPASS 或可执行文件同级）
      3. 仓库内的 academic-translator/frontend/dist（本地开发时的 `npm run build` 产物）

    找不到时不报错：开发者用 `npm run dev` 跑前端时并不需要这个挂载。
    """
    directory = _resolve_frontend_dir()
    if directory is None:
        logger.info("未找到前端构建产物（dist），仅提供 API。开发时请用 npm run dev。")
        return

    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    index_file = directory / "index.html"
    if not index_file.is_file():
        logger.warning("前端目录缺少 index.html：%s", directory)
        return

    # SPA 回退：非 /api、非静态资源的路径统一返回 index.html
    class SpaStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope):  # type: ignore[override]
            try:
                response = await super().get_response(path, scope)
                # Windows file associations can classify the PDF.js module worker as text/plain.
                if path.lower().endswith(".mjs") and response.status_code in (200, 206):
                    response.headers["content-type"] = "text/javascript; charset=utf-8"
                return response
            except StarletteHTTPException as exc:
                if exc.status_code == 404 and not path.startswith("api/"):
                    return FileResponse(index_file)
                raise

    app.mount("/", SpaStaticFiles(directory=str(directory), html=True), name="frontend")
    logger.info("已托管前端静态文件：%s", directory)


def _resolve_frontend_dir() -> Path | None:
    """定位前端构建产物目录。"""
    candidates: list[Path] = []

    env_dir = os.getenv("FRONTEND_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir).expanduser())

    # PyInstaller 解包目录（--add-data 放进去的资源）
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "frontend")

    # 打包后的可执行文件同级目录（onedir 布局）
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "frontend")

    # 仓库内构建产物（本地开发）
    backend_dir = Path(__file__).resolve().parent.parent
    candidates.append(backend_dir.parent / "frontend" / "dist")

    for candidate in candidates:
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
    return None


def _register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        """业务异常 → 统一中文错误体。底层 detail 只进日志。"""
        request_id = uuid.uuid4().hex[:12]
        logger.warning(
            "[%s] AppError %s: %s", request_id, exc.code.value, exc.detail
        )
        payload = ErrorResponse(request_id=request_id, **exc.to_payload())
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """参数校验失败 → 友好中文提示（不暴露 Pydantic 原始结构）。"""
        request_id = uuid.uuid4().hex[:12]
        first = exc.errors()[0] if exc.errors() else {}
        raw_location = [str(p) for p in first.get("loc", ()) if p != "body"]
        # 纯数字段是 JSON 解析错误的字符偏移量，对用户没有意义，直接丢弃
        location = ".".join(p for p in raw_location if not p.isdigit())
        reason = str(first.get("msg", "参数不合法"))
        error_type = str(first.get("type", ""))

        # 把常见校验错误翻译成人话，避免把 Pydantic 的英文原文丢给用户
        if error_type == "json_invalid":
            message = "请求体不是合法的 JSON，请检查请求格式。"
        elif error_type == "extra_forbidden":
            message = f"请求包含未知字段「{location or 'unknown'}」，请检查参数名。"
        elif "text" in location and ("at least 1" in reason or error_type == "value_error"):
            message = "没有检测到可翻译的文本内容。"
        elif "too_long" in reason.lower() or "at most" in reason.lower():
            message = "请求内容超出长度限制，请缩短后重试。"
        else:
            message = f"请求参数不合法（{location or 'body'}）：{reason}"

        logger.info("[%s] validation error: %s", request_id, reason)
        payload = ErrorResponse(
            code=ErrorCode.INVALID_REQUEST.value,
            message=message,
            retryable=False,
            request_id=request_id,
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def _unhandled_handler(_request: Request, exc: Exception) -> JSONResponse:
        """兜底：记录完整堆栈（已脱敏），对外只给通用中文提示。"""
        request_id = uuid.uuid4().hex[:12]
        logger.exception("[%s] unhandled error: %s", request_id, type(exc).__name__)
        payload = ErrorResponse(
            code=ErrorCode.INTERNAL_ERROR.value,
            message="服务端发生内部错误，请查看后端日志了解详情。",
            retryable=True,
            request_id=request_id,
        )
        return JSONResponse(status_code=500, content=payload.model_dump())


app = create_app()
