# 前端镜像：构建静态产物后用 vite preview 提供服务
FROM node:22-alpine AS build

WORKDIR /app

# 先装依赖，利用 Docker 层缓存
COPY academic-translator/frontend/package*.json ./
RUN npm ci

# 复制前端源码并构建
COPY academic-translator/frontend/ ./
RUN npm run build

# ---------------------------------------------------------------------------

FROM node:22-alpine AS runtime

WORKDIR /app

ENV NODE_ENV=production

# 只保留运行 preview 所需的内容
COPY --from=build /app/package*.json ./
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY --from=build /app/vite.config.ts ./vite.config.ts

EXPOSE 5173

# preview 会把 /api 代理到后端容器（见 vite.config.ts 的 preview.proxy）
ENV VITE_BACKEND_URL=http://backend:8000

# --host 让容器外可访问；生产构建已在前一阶段完成
CMD ["npx", "vite", "preview", "--host", "0.0.0.0", "--port", "5173"]
