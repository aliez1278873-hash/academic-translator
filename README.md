# 专业学术文献翻译工具

面向阅读英文科研论文的用户：**打开本地 PDF → 用鼠标选中文本 → 在原文附近直接获得专业学术中文译文**。

桌面版内置免费的 OPUS-MT 英译中模型。设置中可切换 DeepSeek API，网络或代理故障时自动回退到本地翻译。两种模式都支持公式、引用和图号保护。

---

## 两种使用方式

| 方式 | 适合谁 | 入口 |
| --- | --- | --- |
| **桌面版（独立软件）** | 想双击即用、不想装 Python / Node.js 的人 | 见 **[DESKTOP.md](DESKTOP.md)**：下载安装程序或便携版 zip |
| **源码运行（网页版）** | 想改代码、或需要在本机开发调试的人 | 见下方 [快速开始](#快速开始) |

桌面版与网页版共用同一套前后端；桌面版额外用 Electron 打包成独立程序，
后端作为子进程随软件启动并自动挑选空闲端口。

- 构建桌面版安装包 → **[BUILD.md](BUILD.md)**
- 桌面版使用说明 → **[DESKTOP.md](DESKTOP.md)**
- 界面设计方法与两套可切换外观 → **[DESIGN.md](DESIGN.md)**

---

## 目录

- [核心特性](#核心特性)
- [技术栈](#技术栈)
- [项目结构](#项目结构)
- [快速开始](#快速开始)
- [API Key 配置](#api-key-配置)
- [使用说明](#使用说明)
- [配置项](#配置项)
- [API 接口](#api-接口)
- [安全设计](#安全设计)
- [Docker 部署](#docker-部署)
- [测试与验证结果](#测试与验证结果)
- [已知限制](#已知限制)
- [常见问题](#常见问题)

---

## 核心特性

### PDF 阅读

- 通过文件选择器或**拖拽**导入本地 PDF
- 左侧「最近打开」可重新打开已保存的 PDF，也可单独移除索引。
- 拖选文字可用预设色或自选色标记，阅读标记可删除，并会随同一份 PDF 恢复。
- 选区工具支持写笔记、选择字体和字号。保存后点击浅灰选段旁的笔记图标即可重新查看或编辑。
- 多页连续滚动、页码显示、上一页/下一页、跳转指定页
- 放大、缩小、自适应宽度、全屏阅读
- 加载状态与渲染失败提示
- 未渲染的页面以**精确高度的占位块**呈现，滚动条不会跳动

### 文本选择与翻译

- 基于 pdf.js 文本层做真实文本选择，支持跨行、跨栏、段落选择
- 选中后出现翻译与高亮工具，默认点击「翻译」才提交请求。
- 可选的「选中即自动翻译」（默认**关闭**）
- 自动携带选段前后的**少量上下文**（默认单侧 400 字符）以提升短句翻译准确度
- 「选中的是中文」时给出提示而不是浪费一次 API 调用

### 翻译浮窗

- 自动定位到选段附近，空间不足时自动翻到上方，**永不超出浏览器可视区域**
- 可拖拽、可调字号、可复制、可重新翻译、可关闭
- 标题栏显示页码，点击可跳回原文页面
- Loading（含流式逐字显示）、错误提示、重试、取消
- 可折叠查看原文对照
- 同时最多保留 6 个浮窗

### 其它

- **学术翻译 Prompt**：9 条硬性规则（详见下文）
- **公式/代码占位符保护**：发送前把公式、LaTeX、代码、引用编号、图表编号替换为占位符，译文返回后原样还原 —— 从根本上防止模型改坏公式
- **流式输出**：逐字显示，首字延迟显著降低
- **两级翻译缓存**：浏览器 IndexedDB + 服务端内存 LRU，重复文本不再消耗额度
- **翻译历史**：记录原文、译文、时间、来源、论文名称与页码，点击可跳回原文位置；支持搜索、导出 Markdown
- **手动文本翻译面板**：长文本粘贴、字符/词数统计、`Ctrl + Enter` 翻译、取消请求、复制、清空、重新翻译
- **深色/浅色/跟随系统**主题
- **请求治理**：超时、最多 2 次重试（指数退避）、请求去重、防重复提交、本地限流、单次长度限制

---

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 19 + TypeScript 5.9 + Vite 7 + Tailwind CSS 4 + pdf.js (pdfjs-dist 5) + Zustand + lucide-react + idb-keyval |
| 后端 | Python 3.10+ / FastAPI + httpx + Pydantic v2 |
| 模型 | DeepSeek 官方 API（`https://api.deepseek.com`，OpenAI 兼容的 `/chat/completions`） |

> 未使用 `react-pdf` 包装库，而是直接使用 `pdfjs-dist`：因为需要访问 pdf.js 官方的 `TextLayer` 来构造文本层，这是「可靠获取选中文本与上下文」的前提，而包装库会把这一层隐藏掉。UI 组件仍按要求做了完整模块化拆分。

---

## 项目结构

```
文献翻译工具/
├── academic-translator/
│   ├── frontend/
│   │   ├── src/
│   │   │   ├── components/
│   │   │   │   ├── PdfViewer/          # PdfViewer / PdfPage / PdfToolbar / PdfDropzone
│   │   │   │   ├── TranslationPopup/   # 浮窗 + 选区「翻译」按钮
│   │   │   │   ├── TranslationPanel/   # 手动文本翻译面板
│   │   │   │   ├── History/            # 翻译历史
│   │   │   │   ├── Settings/           # 设置（API Key、翻译行为、外观、缓存）
│   │   │   │   └── Layout/             # 顶部栏 / 侧边导航 / 状态栏 / 提示条
│   │   │   ├── services/               # API 客户端、PDF 解析、文本提取、缓存、历史、设置
│   │   │   ├── hooks/                  # 主题、引导初始化、PDF 加载、文本选择、拖拽
│   │   │   ├── stores/                 # Zustand 全局状态
│   │   │   ├── types/                  # 与后端 Pydantic 模型对齐的类型
│   │   │   ├── utils/                  # 纯函数工具
│   │   │   └── styles/
│   │   ├── tests/                      # 单元测试（零依赖 runner）
│   │   ├── dist/                       # 已构建的生产产物（随仓库提供）
│   │   ├── index.html
│   │   ├── package.json
│   │   ├── tsconfig*.json
│   │   └── vite.config.ts
│   ├── backend/
│   │   ├── app/
│   │   │   ├── main.py                 # 应用装配 + 统一异常处理
│   │   │   ├── config.py               # 环境变量配置
│   │   │   ├── errors.py               # 错误码 → 中文提示映射
│   │   │   ├── logging_config.py       # 日志脱敏（确保 Key 不入日志）
│   │   │   ├── api/                    # system / translate / settings_api / cache_api
│   │   │   ├── services/               # DeepSeek 客户端、Prompt、缓存、限流、Key 仓库、编排
│   │   │   ├── models/                 # Pydantic 请求/响应模型
│   │   │   └── utils/text.py           # 文本清洗 + 公式保护/还原
│   │   ├── tests/                      # pytest 测试
│   │   ├── requirements.txt
│   │   └── requirements-dev.txt
├── docker/
│   ├── backend.Dockerfile
│   └── frontend.Dockerfile
├── docker-compose.yml
├── start.ps1                           # 一键启动（Windows PowerShell）
├── start.sh                            # 一键启动（macOS / Linux）
├── .env.example
├── .gitignore
└── README.md
```

---

## 快速开始

### 环境要求

- **Node.js ≥ 20**（开发使用 24.x）
- **Python ≥ 3.10**（开发使用 3.12）
- 使用云端翻译时需要 [DeepSeek API Key](https://platform.deepseek.com/api_keys)。

### 1. 克隆并进入项目

```bash
cd 文献翻译工具
```

### 2. 配置 API Key

```bash
# Windows PowerShell
Copy-Item .env.example .env

# macOS / Linux
cp .env.example .env
```

编辑 `.env`，填入你的 Key：

```ini
DEEPSEEK_API_KEY=sk-你的密钥
```

> 也可以跳过这一步，改为启动后在界面上点击「设置」填写（见 [API Key 配置](#api-key-配置)）。

### 3. 安装依赖

**后端：**

```bash
cd academic-translator/backend
python -m venv .venv

# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

**前端：**

```bash
cd academic-translator/frontend
npm install
```

### 4. 启动

#### 方式 A：一键启动（推荐）

在**项目根目录**执行：

```powershell
# Windows PowerShell
.\start.ps1
```

```bash
# macOS / Linux
chmod +x start.sh
./start.sh
```

脚本会同时拉起后端与前端，等后端就绪后打印访问地址；按 `Ctrl + C` 一并停止。

> 若 PowerShell 提示脚本被禁止执行，可先运行：
> `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`

#### 方式 B：手动启动（需要两个终端）

**终端 1 —— 后端**（监听 8000）：

```bash
cd academic-translator/backend
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

启动成功时会看到：

```
==============================================================
学术文献翻译工具后端 v1.0.0 已启动
模型: deepseek-flash @ https://api.deepseek.com
API Key: 已配置（来源: env）
==============================================================
```

**终端 2 —— 前端**（监听 5173）：

```bash
cd academic-translator/frontend
npm run dev
```

### 5. 打开使用

浏览器访问 **<http://localhost:5173>**

> 优先使用 **Chrome / Edge**（Chromium 内核），体验最佳。

### 生产构建

```bash
cd academic-translator/frontend
npm run build     # 产物输出到 dist/
npm run preview   # 本地预览生产构建（http://localhost:4173）
```

---

## API Key 配置

提供两种方式，**任选其一**。

### 方式一：界面设置页（推荐，填一次即可长期使用）

1. 点击右上角 **⚙ 设置**
2. 在「DeepSeek API Key」输入框粘贴 Key（输入框为密码类型，不回显明文）
3. 点击 **测试** 可先验证 Key 是否可用（会显示「API Key 可用，模型 … 连接正常」）
4. 保持 **记住 API Key** 勾选（默认已勾选），点击 **保存**

保存后 Key 会**加密保存到本机**，**下次启动后端会自动解密读取，无需重新填写**。
状态栏会显示 `(已加密保存)`；设置页也会显示保存时间。

不想保存时，取消勾选「记住 API Key」即可退回「仅本次运行」（状态栏显示 `(仅本次运行)`）。

#### 密钥是怎么存的

| 项目 | 说明 |
| --- | --- |
| 加密算法 | **AES-256-GCM**（经认证的加密，同时保证机密性与完整性） |
| 密文文件 | `academic-translator/backend/.key_store.json`（权限 600，已被 `.gitignore` 忽略） |
| 解密密钥 | 存放于**用户目录**：`~/.academic-translator/master.key`（32 字节随机值，权限 600） |
| 明文 | **绝不落盘**。文件里只有密文，`grep -r "sk-"` 扫不到 |

解密密钥刻意放在**用户目录而不是项目目录**，因此**项目目录可以安全地备份或同步到网盘/Git**
——即使拿到 `.key_store.json` 也解不开。

> ⚠️ **如实说明防护边界**：这是**本地静态加密**。它能防的是「明文落盘」引发的意外泄漏
> （被 `grep`/密钥扫描器扫到、误把项目目录上传）。它**防不住**已经能读你磁盘、
> 能以你的身份运行程序的攻击者 —— 因为解密密钥必须能在同一台机器上派生出来，
> 这是任何本地加密的固有上限。
> 若你的威胁模型需要抵御本地攻击者，请改用系统密钥环（Windows DPAPI / macOS Keychain），
> 或干脆只用方式二的 `.env`（Key 不落盘，但每次需自己管理文件）。

### 方式二：`.env` 文件（适合 CI / Docker / 多环境切换）

在项目根目录的 `.env` 中设置：

```ini
DEEPSEEK_API_KEY=sk-你的密钥
```

修改后需**重启后端**。这种方式下 Key 只存在于后端进程的环境变量中，
**优先级高于**设置页保存的密钥，且不会写入任何文件。

### 失效与重置

- **Key 无效**：界面上会显示明确中文提示（见下），不会显示底层报错。
- **换机器**：`master.key` 没有跟着项目走，因此在新机器上需要重新填写一次。
  想跨机复用，可把 `master.key` 一起拷过去，或改用 `DEEPSEEK_KEY_FILE_SECRET` 指定密钥。
- **忘记/丢失 master.key**：已保存的密钥将无法解密，后端会在日志中提示并忽略它，
  只需在设置页重新保存一次即可（这是加密的固有行为，不是 bug）。
- **彻底清除**：设置页点击 **清除**，会同时删除内存中的 Key 与磁盘上的密文文件。

### Key 无效时的表现

界面上会显示明确的中文提示（不会显示底层报错），例如：

- `DeepSeek API Key 无效或已失效，请在「设置」中检查后重新保存。`
- `DeepSeek 账户余额不足，请前往 platform.deepseek.com 充值后重试。`
- `尚未配置 DeepSeek API Key。请点击右上角「设置」填写，或在项目根目录的 .env 中设置 DEEPSEEK_API_KEY。`

---

## 使用说明

### 阅读并翻译 PDF

1. 点击顶部 **打开 PDF**，或把 PDF 文件拖到窗口中
2. 在页面上用鼠标**拖选**英文文本（支持跨行、段落；双栏 PDF 亦可）
3. 选区旁出现 **翻译** 按钮 —— 点击它
4. 译文出现在选段附近的**浮窗**中，可：
   - 拖动标题栏移动位置
   - 用 `−` / `+` 调整字号
   - 点击复制图标复制译文
   - 点击刷新图标**重新翻译**（忽略缓存）
   - 点击「显示原文」对照查看
   - 点击标题栏中的页码跳回原文位置

### 手动翻译长文本

1. 点击左侧 **文本翻译**
2. 粘贴文本（实时显示字符数与词数）
3. 按 `Ctrl + Enter` 或点击「翻译」
4. 译文显示在下方独立区域，可复制、清空、重新翻译；翻译中可**取消请求**

### 查看历史

1. 点击左侧 **历史**
2. 支持按原文/译文/文献名搜索，可只看「当前文献」的记录
3. 点击任意记录 → 弹出浮窗展示完整译文，并自动跳转到对应的 PDF 页面
4. 支持单条删除、全部清空、导出 Markdown

### 快捷键

| 快捷键 | 作用 |
| --- | --- |
| `Ctrl / Cmd + Enter` | 在文本翻译面板中提交翻译 |
| `Esc` | 关闭所有浮窗（设置页打开时关闭设置页） |

---

## 配置项

全部配置见 `.env.example`。常用的几项：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | *(空)* | DeepSeek 密钥，**必填** |
| `DEEPSEEK_MODEL` | `deepseek-flash` | 也可选 `deepseek-v4-pro`（更强更贵） |
| `DEEPSEEK_THINKING` | `false` | 思考模式。翻译场景建议关闭以降低首字延迟 |
| `DEEPSEEK_TEMPERATURE` | `1.3` | 翻译场景的推荐采样温度 |
| `MAX_SELECTED_CHARS` | `8000` | 单次选中文本上限 |
| `MAX_CONTEXT_CHARS` | `600` | 单侧上下文上限 |
| `MAX_OUTPUT_TOKENS` | `8192` | 输出 token 上限 |
| `RATE_LIMIT_PER_MINUTE` | `30` | 每分钟请求上限 |
| `RATE_LIMIT_BURST` | `8` | 10 秒内突发请求上限 |
| `CACHE_TTL_SECONDS` | `86400` | 服务端缓存有效期 |
| `REQUEST_TIMEOUT` | `90` | 请求超时（秒） |
| `CORS_ORIGINS` | `localhost:5173` 等 | 允许的前端来源 |
| `PERSIST_API_KEY` | `1` | 是否把设置页的密钥加密保存到本机。设为 `0` 则只存内存 |
| `DEEPSEEK_KEY_FILE_SECRET` | *(空)* | 自行指定解密密钥（适合 Docker）；留空则自动在用户目录生成 `master.key` |
| `MASTER_KEY_FILE` | *(空)* | 自定义 `master.key` 文件位置 |

界面上的偏好设置（主题、字号、上下文长度、是否自动翻译、是否启用缓存与流式等）在**设置页**中调整，保存在浏览器 localStorage，不涉及任何密钥。

---

## API 接口

后端默认监听 `http://127.0.0.1:8000`，交互式文档位于 **<http://127.0.0.1:8000/docs>**。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/health` | 存活探针 |
| `GET` | `/api/status` | 服务与 API 连接状态、限额、缓存统计 |
| `POST` | `/api/translate` | 非流式翻译 |
| `POST` | `/api/translate/stream` | 流式翻译（SSE） |
| `GET` | `/api/settings/api-key` | 查询 Key 状态（仅返回掩码与来源） |
| `PUT` | `/api/settings/api-key` | 保存 Key（仅存服务端） |
| `DELETE` | `/api/settings/api-key` | 清除运行时 Key |
| `POST` | `/api/settings/api-key/verify` | 测试 Key 是否可用 |
| `GET` | `/api/cache` | 服务端缓存统计 |
| `DELETE` | `/api/cache` | 清除服务端缓存 |

### 翻译请求示例

```jsonc
POST /api/translate
{
  "text": "The attention mechanism improves accuracy.",  // 必填，选中的原文
  "context_before": "...",        // 可选，仅供理解，不会被翻译
  "context_after": "...",         // 可选
  "doc_name": "paper.pdf",        // 可选，用于历史关联
  "page_number": 4,               // 可选
  "source": "pdf",                // pdf | manual | retry | history
  "protect_formulas": true,       // 是否启用公式/代码占位符保护
  "bypass_cache": false           // 是否强制忽略缓存重新翻译
}
```

### 流式事件（SSE）

事件序列为 `meta` → `chunk`* → `done`，失败时以 `error` 收尾：

```text
event: meta
data: {"model":"deepseek-flash","prompt_version":"academic-v1","cached":false,"protected_count":2,"char_count":42}

event: chunk
data: {"text":"注意力机制"}

event: done
data: {"translation":"注意力机制提升了准确率。","duration_ms":1840,"usage":{...}}

event: error
data: {"code":"api_key_invalid","message":"DeepSeek API Key 无效或已失效，请在「设置」中检查后重新保存。","retryable":false}
```

### 统一错误体

所有错误都归一化为同一结构，`message` 为面向用户的中文，**不含任何内部堆栈或凭据**：

```json
{
  "code": "api_key_invalid",
  "message": "DeepSeek API Key 无效或已失效，请在「设置」中检查后重新保存。",
  "retryable": false,
  "request_id": "e2cedf03ec8a"
}
```

错误码一览：`api_key_missing`、`api_key_invalid`、`insufficient_balance`、`invalid_request`、`text_too_long`、`empty_text`、`rate_limited`、`upstream_timeout`、`network_error`、`upstream_error`、`upstream_overloaded`、`token_limit`、`bad_response`、`cancelled`、`internal_error`。

---

## 安全设计

| 要求 | 实现方式 |
| --- | --- |
| **API Key 不暴露给前端** | Key 只存在于后端。前端可提交 Key、查询掩码与来源，**永远读不回明文**。前端代码中不含任何密钥，也不会被打包进 JS。 |
| **API Key 不落明文** | 保存到磁盘时使用 **AES-256-GCM** 加密，明文绝不落盘。解密密钥存放于用户目录而非项目目录，因此项目目录可安全备份/同步。防护边界（防不住本地攻击者）已在 [API Key 配置](#密钥是怎么存的) 中如实说明。 |
| **不上传整篇 PDF** | PDF 完全在浏览器本地用 pdf.js 解析。只有用户主动选中并点击翻译的**文本片段**会发往后端。 |
| **只发送必要上下文** | 默认单侧 400 字符，可在设置中调整或关闭；不提供"发送整篇文档"的路径。 |
| **后端校验请求参数** | Pydantic 严格模型（`extra="forbid"`），拒绝未知字段、空文本、越界页码。 |
| **限制单次文本长度** | `MAX_SELECTED_CHARS`（默认 8000）与 `MAX_TEXT_CHARS`（默认 20000）双重限制。 |
| **限制请求频率** | 10 秒突发窗口 + 60 秒滑动窗口双层限流，另有在途请求并发上限。 |
| **防止恶意超长请求** | 长度校验在进入上游之前完成；输出 `max_tokens` 有上限，避免费用失控。 |
| **Key 不写入日志** | 上游错误体在**构造错误对象时即脱敏**，另有一层 `logging.Filter` 对所有日志做兜底脱敏，即使业务代码误拼接 Key 也会被替换为 `***REDACTED***`。 |
| **不永久保存论文全文** | 服务端只缓存"用户主动选中并提交翻译的文本片段"，且受 LRU 容量与 TTL 限制；不接收、不存储原始 PDF。 |
| **错误日志不含 Key** | 有专门的单元测试断言 Key 不会出现在错误详情中。 |

---

## Docker 部署

```bash
cp .env.example .env      # 填入 DEEPSEEK_API_KEY
docker compose up --build
```

- 前端：<http://localhost:5173>（生产构建 + `vite preview`）
- 后端：<http://localhost:8000>（含 `/docs`）

`/api` 请求由前端容器的 preview 代理转发到后端容器（见 `vite.config.ts` 的 `preview.proxy`）。

---

## 测试与验证结果

### 后端 —— pytest

```bash
cd academic-translator/backend
python -m pytest tests/ -v
```

**结果：113 项全部通过（约 6 秒）**

| 测试文件 | 数量 | 覆盖内容 |
| --- | --- | --- |
| `test_text.py` | 21 | 文本清洗（连字符断词、段落保留、连字规范化）；公式/代码/引用/图表编号保护与**无损还原**；流式增量还原不泄漏占位符；不外溢保护纯散文；截断边界 |
| `test_deepseek_client.py` | 23 | 请求体构造（模型、流式开关、思考模式、学术 Prompt 内容）；SSE 解析与用量统计；`reasoning_content` 不混入译文；401/402/429/5xx/超时/网络异常/畸形 JSON/空响应/`finish_reason=length` 的错误映射；**Key 不出现在错误详情中** |
| `test_api.py` | 29 | 全部路由；参数校验（空文本、超长文本、未知字段、非法页码）；Key 增删查与掩码；**保存后重启进程仍可读取**；**密文文件中不含明文**；`persist` 开关与切换接口；流式事件序列；服务端缓存命中；限流 429；异常归一化（不泄漏内部细节与堆栈） |
| `test_services.py` | 29 | 缓存 LRU 淘汰/TTL 过期/键隔离；滑动窗口限流与并发守卫；Key 仓库优先级（环境变量 > 已保存 > 仅内存）与掩码；Prompt 的 9 条规则逐条断言；编排层归一化、超限拒绝、保护与还原、缓存复用、流式事件序列与跨分片还原 |
| `test_crypto.py` | 11 | AES-256-GCM 加解密往返；密文不含明文；**随机 nonce（同明文两次加密结果不同）**；篡改密文/篡改 nonce 被拒绝；换 master secret 无法解密；畸形信封拒绝；Unicode 往返；指纹稳定性；`master.key` 位于用户目录 |

### 前端 —— 单元测试

```bash
cd academic-translator/frontend
npm test
```

**结果：49 项全部通过**

| 测试文件 | 数量 | 覆盖内容 |
| --- | --- | --- |
| `tests/text.test.ts` | 25 | 文本清洗与选区清理；`isMostlyCjk` 判据（中英混排必须放行）；上下文定位（单句/跨行/双栏/跨页/空白容错/定位失败兜底/截断）；哈希、格式化等工具函数 |
| `tests/store.test.ts` | 24 | **浮窗定位永不越界**（下/上/左/右/超大浮窗五种情形）；设置容错与持久化往返；缓存键必须区分上下文、页码、模型、保护开关；请求体只发送必要内容 |

> 说明：前端测试使用一个零依赖的测试 runner（`tests/runner.ts` + `tests/register.mjs`），基于 Node 24 原生的 TypeScript 类型擦除与模块解析钩子。这样在无法运行 esbuild 的受限环境中 `npm test` 依然能真正执行，而不是被静默跳过。

### 静态检查与构建

```bash
cd academic-translator/frontend
npx tsc -b        # TypeScript 严格模式类型检查：无错误
npm run build     # 生产构建成功
```

生产构建产物（实测，随仓库以 `academic-translator/frontend/dist/` 提供）：

```
dist/index.html                          0.70 kB │ gzip:   0.48 kB
dist/assets/index-*.css                307.06 kB │ gzip:  52.01 kB
dist/assets/index-*.js                 315.09 kB │ gzip:  99.08 kB
dist/assets/pdfjs-*.js                 414.71 kB │ gzip: 123.17 kB
dist/assets/pdf.worker.min-*.mjs     1,232.30 kB
✓ 1708 modules transformed
```

### 真实浏览器交互验证（Playwright + 系统 Chrome）

```bash
# 1) 先启动前后端（见「快速开始」）
# 2) 安装一次性依赖
pip install playwright

# 3) 运行（复用系统已安装的 Chrome，无需下载浏览器）
cd verify
python verify_frontend.py    # 拖选→翻译核心链路（18 项）
python verify_settings.py    # 设置页「记住 API Key」交互（8 项）
```

**结果：18/18 项全部通过**（脚本会在 `verify/shots/` 下留截图）

该脚本用**真实 Chrome + 真实鼠标事件**覆盖核心链路，并拦截
`/api/translate/stream` 返回伪造译文，从而把「前端选区链路」与「DeepSeek 能否连通」
彻底隔离 —— 即使没有有效 API Key，也能确认拖选功能本身是否正常。

| 覆盖项 | 说明 |
| --- | --- |
| 页面加载 / 导入区 | DOM 就绪 |
| 导入 PDF | 文本层渲染出 span |
| 拖选文本 | 用 `mouse.down/move/up` 真实拖拽，断言浏览器选区非空 |
| 「翻译」按钮出现 | 选区旁出现按钮（实测 1 个） |
| 发出翻译请求 | 断言请求体含 `text`、`source=pdf`，且自动带上了选段附近的上下文 |
| 浮窗显示译文 | 浮窗存在且内含译文 |
| 字号调整 / 拖拽 / 关闭 | 拖拽断言位移量（实测 dx=125、dy=60，与拖拽距离一致） |
| 浮窗不越界 | 拖拽后仍在视口内 |
| 跨行拖选 | 多行选区同样出现按钮 |

> #### 这个套件抓到了一个致命 bug
>
> `PdfViewer` 里的 `containerRef` **从未被挂到任何 DOM 元素上** ——
> 它只是被传入、从未写成 `ref={containerRef}`。后果是选区监听的 effect
> 在容器为 `null` 时提前返回且不再重跑，**事件监听器永远挂不上**，
> 表现就是「在 PDF 上拖选文本，什么都不会发生，翻译按钮不出现」。
>
> 这类问题**单元测试与类型检查都发现不了**（类型完全合法、
> `tsc` 无报错、94 项后端测试与 49 项前端测试全绿），只有真实浏览器能暴露。
>
> 修复方式：改用**回调 ref**（`PdfViewer.tsx` 的 `attachContainer`），
> 它在写入 ref 的同时触发一次状态更新，保证容器挂载后监听一定挂得上；
> 并把「容器是否就绪」纳入选区 effect 的依赖。
> 该修复已由上述 18 项验证锁死。

### 端到端验证（实际启动并请求）

| 验证项 | 结果 |
| --- | --- |
| `uvicorn app.main:app` 启动 | ✅ 正常启动并打印配置横幅（不打印 Key） |
| `GET /api/health` / `GET /api/status` | ✅ 返回正确 JSON，状态接口不含任何 Key 字段 |
| `PUT /api/settings/api-key` | ✅ 返回 `{"configured":true,"masked":"sk-p******mnop","source":"saved","persisted":true}`，**不回显明文** |
| **密钥加密落盘** | ✅ 磁盘文件内容为 `v1$aes-256-gcm$<nonce>$<ciphertext>`，实测**不含明文 Key**；`master.key` 生成在用户目录而非项目目录 |
| **重启后免重填（核心诉求）** | ✅ 保存 Key → 杀掉后端进程 → 重新启动 → 状态直接为 `source=saved, persisted=true`，**无需重新填写**；且随后发起翻译真的用上了该 Key（请求到达 DeepSeek 并因假 Key 返回 401，而**不是** `api_key_missing`） |
| `POST /api/translate`（使用无效 Key） | ✅ 后端真实请求 DeepSeek 并收到 401，归一化为 `{"code":"api_key_invalid","message":"DeepSeek API Key 无效或已失效…"}` —— **证明「前端 → 后端 → DeepSeek → 后端 → 前端」整条链路已经打通** |
| `POST /api/translate/stream` | ✅ 正确输出 SSE：`event: meta` → `event: error`，事件格式与前端解析器一致 |
| Vite 开发服务器 | ✅ 启动正常，`index.html` 与各源码模块（含 pdf.js）均正确转换 |
| Vite `/api` 代理 | ✅ `http://localhost:5173/api/status` 正确转发到后端 |
| `vite preview` 生产构建 | ✅ HTML、JS、CSS 与 **pdf.js worker** 资源全部 200 可访问 |

### 未能验证的部分

以下行为**仍未验证**，请以你本机实测为准：

- 使用**真实有效**的 DeepSeek Key 时，真实译文的质量与端到端耗时
  （前端链路已用伪造响应验证，后端到 DeepSeek 的连通性已用接口实测验证，
  但「真实模型输出质量」只能由你自己的 Key 来体现）
- 双栏 PDF 的选区分栏行为（已用单栏多行验证，双栏未专门覆盖）
- 扫描版 PDF 的提示文案在真实扫描件上的表现
- Safari 浏览器（未做专门测试）

浏览器交互部分已由 `verify/verify_frontend.py` 在真实 Chrome 中自动化验证（18/18 通过）。

---

## 已知限制

1. **扫描版 PDF 无法选中文本。** 本工具依赖 PDF 的文本层。导入时会自动抽样检测，若判定为图片型 PDF 会明确提示，并说明未来计划支持 OCR —— 目前请先用其它工具做 OCR 后再导入。
2. **加密 PDF 需要密码。** 支持输入密码解锁，但密码错误时只是提示重试，没有尝试破解。
3. **端到端响应时间受 DeepSeek 影响。** 目标是把短文本首屏响应控制在约 3 秒，但这**取决于网络质量与模型生成速度**，并非本项目可控。已采用流式输出、两级缓存、精简上下文、合理的 `max_tokens` 来尽可能降低等待感；**未为了速度牺牲翻译质量**。
4. **翻译质量取决于模型。** 公式与代码通过占位符机制做了物理保护，但专业术语的译法选择仍由模型决定。若某篇论文术语译法不符合你的习惯，可开启「显示原文」对照，或调整 Prompt（见 `backend/app/services/prompts.py`，修改后请同步提升 `PROMPT_VERSION` 使缓存失效）。
5. **单进程内存缓存。** 服务端缓存与运行时 Key 都在进程内存中，多进程/多实例部署时各自独立；如需共享请接入 Redis。
6. **浏览器支持**：优先保证 Chromium（Chrome / Edge）。Firefox 采用自己的文本层选中行为，可用但字距渲染略有差异；Safari 未做专门测试。
7. **在途请求并发上限为 4**，一次性大量选中翻译时可能提示「请求过于频繁」。
8. **大文件**：前端限制单文件 ≤ 300 MB，超出会提示（浏览器内存通常支撑不到更大）。

---

## 常见问题

**Q：提示「无法连接到本地后端服务」？**
后端没有启动。请在另一个终端执行 `cd academic-translator/backend && python -m uvicorn app.main:app --reload`，并确认状态栏显示「后端已连接」。

**Q：提示「尚未配置 DeepSeek API Key」？**
在右上角「设置」中填写，或在项目根目录 `.env` 中设置 `DEEPSEEK_API_KEY` 后重启后端。

**Q：选中文本后没有出现「翻译」按钮？**
- 选区太短（少于 4 个字符）会被忽略，以防误触；
- 选中的内容看起来是中文时会提示而不弹按钮；
- 若 PDF 是扫描版（无文本层），无法选中文字 —— 界面会给出提示。

**Q：翻译结果是缓存里的旧内容？**
浮窗中点击刷新图标即可「重新翻译」，它会忽略缓存。也可以随时在「设置 → 缓存与数据」中清除本地与服务端缓存。

**Q：怎么只清掉翻译缓存，不动历史记录？**
打开「设置」，点击「清除翻译缓存」。历史记录需要单独在「历史」面板中清空。

**Q：`python -m venv .venv` 失败（例如 `ensurepip` 报错 `PermissionError` / `WinError 5`）？**

这通常是 Windows 上的临时目录权限问题，与项目无关。有三种应对方式，任选其一：

1. **改用 `virtualenv` 创建虚拟环境**（它不依赖 `ensurepip`）：
   ```bash
   python -m pip install --user virtualenv
   python -m virtualenv .venv
   ```

2. **把临时目录指到项目下面再重试**（PowerShell）：
   ```powershell
   New-Item -ItemType Directory -Force .tmp | Out-Null
   $env:TEMP = "$PWD\.tmp"; $env:TMP = "$PWD\.tmp"
   python -m venv .venv
   ```

3. **不使用虚拟环境**，直接在当前 Python 环境中安装（本地单用户使用完全够用）：
   ```bash
   pip install -r academic-translator/backend/requirements.txt
   ```

   若 pip 提示 `Permission denied`，改用当前用户安装：
   ```bash
   pip install --user -r academic-translator/backend/requirements.txt
   ```

**Q：`python` 命令找不到（Windows）？**

可能只安装了 `py` 启动器或 Anaconda。请把 `python` 换成对应的可执行文件，例如：
```powershell
py -m uvicorn app.main:app --reload          # 使用 py 启动器
& "$env:USERPROFILE\anaconda3\python.exe" -m uvicorn app.main:app --reload   # 使用 Anaconda
```

**Q：`npm install` 报 `EPERM`？**

在 Windows 上通常是杀毒软件或文件占用导致的。可尝试：
```bash
npm install --no-audit --no-fund
# 仍然失败时，跳过依赖包的构建脚本（esbuild 等在本项目中无需编译）
npm install --ignore-scripts --no-audit --no-fund
```

**Q：如何确认 Key 没有被泄漏到前端？**
在浏览器中打开开发者工具，检查 Network 面板：所有请求都只发往本地后端（`/api/...`），没有任何请求直连 `api.deepseek.com`，响应体中也只有掩码（如 `sk-d******cdef`）。前端构建产物中同样不含 Key。

**Q：思考模式要不要开？**
默认关闭。翻译属于"输入充分、输出确定"的任务，思考模式会显著增加首字延迟而收益有限。若你对某些艰深段落的准确性不满意，可在 `.env` 中设置 `DEEPSEEK_THINKING=true` 后重启后端对比。

---

## 许可

本项目仅供个人学习与研究使用。使用 DeepSeek API 时请遵守其服务条款。
