# 后端镜像：FastAPI + uvicorn
FROM python:3.12-slim

# 避免生成 .pyc、保证日志实时输出
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 先装依赖，利用 Docker 层缓存
COPY academic-translator/backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# 复制后端源码
COPY academic-translator/backend/ ./

EXPOSE 8000

# 注意：API Key 通过环境变量注入，绝不写入镜像
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
