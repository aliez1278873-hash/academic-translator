"""pytest 配置：把 backend 目录加入导入路径，并提供公共 fixture。

重要：测试必须与**真实的**密钥文件、真实的 master key 完全隔离，
否则跑一次测试就会把用户已保存的 API Key 覆盖掉。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture(autouse=True)
def _isolate_key_storage(monkeypatch):
    """把密钥存储重定向到临时目录，确保测试不碰真实文件。

    两点说明：
    1. 重绑定**同一个** store 实例的文件路径（而不是替换实例）——因为
       `api_key_store` 被多个模块 `from ... import` 引用，替换模块属性
       无法影响那些已导入的引用。
    2. 自己建临时目录，**不依赖 pytest 的 `tmp_path`**：后者以及
       `tempfile.mkdtemp` 在部分受限环境（沙箱 / 严格 ACL）下会生成
       无法读写的目录，把整批测试变成 error。
    """
    import shutil
    import uuid
    from pathlib import Path

    from app.config import get_settings
    from app.services.cache import translation_cache
    from app.services.key_store import api_key_store

    # 放在仓库内的隐藏目录，权限可正常继承；不使用 mkdtemp（其内部 chmod
    # 在受限环境下会失败并留下不可访问的目录）。
    base = BACKEND_DIR.parent.parent / ".pytest-tmp"
    temp_dir = base / f"key-{uuid.uuid4().hex[:10]}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    store_file = temp_dir / ".key_store.json"
    # 用确定性的 master secret，避免读写用户目录下的 master.key
    monkeypatch.setenv("DEEPSEEK_KEY_FILE_SECRET", "unit-test-master-secret")
    monkeypatch.delenv("PERSIST_API_KEY", raising=False)
    monkeypatch.delenv("ALLOW_KEY_PERSIST", raising=False)
    # 确保不继承外部环境里的 Key（否则 source() 会一直是 env）
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    # get_settings 带 lru_cache：必须清掉，否则上一个测试设的环境变量会泄漏到下一个
    get_settings.cache_clear()

    api_key_store.rebind_store_file(store_file)

    translation_cache.clear()
    yield store_file

    translation_cache.clear()
    api_key_store.clear_key()
    get_settings.cache_clear()
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_globals():
    """每个测试前后都重置进程级单例，避免测试之间互相污染。"""
    from app.services.cache import translation_cache
    from app.services.key_store import api_key_store

    translation_cache.clear()
    api_key_store.clear_key()
    yield
    translation_cache.clear()
    api_key_store.clear_key()


@pytest.fixture
def client():
    """FastAPI 测试客户端。

    `raise_server_exceptions=False` 是必需的：Starlette 的 ServerErrorMiddleware
    在服务端异常时会**先记录日志再把异常重新抛出**，由外层服务器返回 500。
    测试中需要拿到那个 500 响应来断言「不泄漏内部细节」，因此要关闭重抛。
    """
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(), raise_server_exceptions=False) as test_client:
        yield test_client
