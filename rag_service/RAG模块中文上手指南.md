# RAG 模块中文操作指南

本文档面向第一次接手本项目 RAG 模块的组员，目标是让你能完成三件事：

- 配好环境并启动 RAG 服务。
- 跑通知识导入、向量检索、会话存储、待审提交、管理员审批入库的完整流程。
- 理解每一步背后的意义，知道数据为什么这样存、接口为什么这样拆。

当前模块目录是：

```text
rag_service/
```

## 1. 模块定位

本项目的主链路是：

```mermaid
flowchart LR
    FE["Vue 前端"] --> API["FastAPI 后端"]
    API --> LLM["云端大模型"]
    API --> RAG["RAG 模块"]
    RAG --> ODB[("原始知识库 rag.sqlite3")]
    RAG --> CDB[("会话库 conversation.sqlite3")]
    RAG --> VDB[("Chroma 向量数据库")]
```

各模块职责如下：

| 模块 | 职责 |
| --- | --- |
| Vue 前端 | 收集用户输入，展示检索结果、历史会话、审批页面 |
| FastAPI 后端 | 对接前端、调用云端大模型、把内部请求转发给 RAG |
| RAG 模块 | 负责知识检索、知识入库、待审记录管理、会话数据存取 |
| 云端大模型 | 负责最终回答生成；当前 RAG 模块不负责生成自然语言答案 |
| SQLite | 保存可追溯的原始文本、待审记录、历史会话 |
| Chroma | 保存知识切片向量，用于相似度检索 |

一句话理解：

> 后端把用户问题和文件 URL 发给 RAG，RAG 返回相关知识片段；后端再把知识片段交给大模型生成最终检修建议。

## 2. 当前数据存储设计

当前 RAG 模块会产生三类本地数据文件。

| 文件或目录 | 作用 | 默认位置 |
| --- | --- | --- |
| 原始知识库 | 保存正式知识切片和待审记录 | `rag_service/data/rag.sqlite3` |
| 会话数据库 | 保存用户历史会话和每轮 Q&A | `rag_service/data/conversation.sqlite3` |
| 向量数据库 | 保存知识切片向量索引 | `rag_service/data/chroma/` |
| PDF 原始资料 | 放置待离线导入的 PDF | `rag_service/data/raw_pdfs/` |

### 2.1 `rag.sqlite3`

这是 RAG 的原始知识库，主要有两类表：

| 表 | 作用 |
| --- | --- |
| `knowledge_chunks` | 已正式入库的知识切片，和向量数据库中的 chunk 保持对应 |
| `pending_records` | 待审核记录，管理员通过后才会进入正式知识库和向量库 |

`knowledge_chunks` 存的是文本，方便追溯来源和人工查看。

`pending_records` 可以存多模态对话，但多模态文件只保存 URL/路径元数据，不保存二进制文件。

### 2.2 `conversation.sqlite3`

这是新增的会话数据库，专门保存用户历史对话。

| 表 | 作用 |
| --- | --- |
| `conversations` | 保存会话标题、所属用户、创建时间、更新时间 |
| `conversation_messages` | 保存某个会话下的每一次 user/assistant 消息 |

会话隔离规则是：

- 获取会话列表时，必须传 `userId`。
- 获取会话详情时，同时校验 `conversation_id + userId`。
- 会话列表只返回标题，不返回全部聊天内容。
- 会话详情才返回完整消息和文件 URL。

### 2.3 Chroma 向量数据库

Chroma 负责语义检索。它保存：

- `chunk_id`
- `embedding`
- `document`
- `metadata`

当前知识库只存文本条目。即使用户输入包含图片、PDF、音频等多模态文件，检索命中的知识条目仍然是文本 chunk。

## 3. 环境配置

建议在项目根目录执行命令：

```powershell
cd "C:\Desktop\大三\大三下\软件综合实践"
```

### 3.1 创建并激活虚拟环境

如果还没有 `.venv`：

```powershell
python -m venv .venv
```

激活虚拟环境：

```powershell
.\.venv\Scripts\Activate.ps1
```

看到命令行前面出现 `(.venv)`，说明已经激活。

### 3.2 安装依赖

```powershell
pip install -r rag_service\requirements.txt
```

主要依赖包括：

| 依赖 | 作用 |
| --- | --- |
| `fastapi` | 提供 HTTP 接口 |
| `uvicorn` | 启动服务 |
| `pydantic` | 校验请求和响应数据 |
| `chromadb` | 向量数据库 |
| `pypdf` | 读取 PDF 文本 |

### 3.3 可选配置项

不配置环境变量也能运行，默认会使用 `rag_service/data/` 下的路径。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RAG_SQLITE_PATH` | `rag_service/data/rag.sqlite3` | 原始知识库路径 |
| `RAG_CONVERSATION_SQLITE_PATH` | `rag_service/data/conversation.sqlite3` | 会话数据库路径 |
| `RAG_FILE_STORAGE_DIR` | `rag_service/data/files` | RAG 本地文件本体目录 |
| `RAG_PUBLIC_BASE_URL` | `http://localhost:8001` | RAG 对外生成文件 URL 的基础地址 |
| `RAG_LAN_IP_OVERRIDE` | 空 | 手动指定局域网 IP，避免多网卡自动识别错误 |
| `RAG_FILE_DOWNLOAD_TIMEOUT` | `10` | RAG 接管外部文件 URL 的下载超时秒数 |
| `RAG_FILE_MAX_BYTES` | `20971520` | 单个外部文件最大下载字节数，默认 20MB |
| `RAG_CHROMA_PATH` | `rag_service/data/chroma` | Chroma 存储目录 |
| `RAG_RAW_PDF_DIR` | `rag_service/data/raw_pdfs` | PDF 原始资料目录 |
| `RAG_VECTOR_BACKEND` | `auto` | 优先 Chroma，缺失时回退本地 JSON |
| `RAG_EMBEDDING_PROVIDER` | `mock` | 默认 mock embedding |
| `RAG_CHUNK_SIZE` | `500` | 文本切片长度 |
| `RAG_CHUNK_OVERLAP` | `80` | 切片重叠长度 |

PowerShell 临时设置示例：

```powershell
$env:RAG_VECTOR_BACKEND = "chroma"
$env:RAG_EMBEDDING_PROVIDER = "mock"
# 可选：多网卡或自动识别错误时，手动指定当前局域网 IP
$env:RAG_LAN_IP_OVERRIDE = "192.168.1.88"
```

### 3.4 文件 URL 的动态局域网 IP

RAG 保存文件时，数据库里记录的是文件元数据和 `fileId`。当后端请求会话详情、待审详情或文件元数据时，RAG 会在响应阶段动态生成可访问 URL。

规则如下：

- 自动 IP 选择优先级是：`RAG_LAN_IP_OVERRIDE` > Windows 默认路由 `route print -4` > `ipconfig` 中带默认网关的网卡 > UDP 路由探测 > 普通私有网段候选。
- VMware、VirtualBox、Hyper-V 等虚拟网卡如果没有默认网关，通常不会被选中。
- 如果文件有 `fileId`，RAG 返回 `http://当前局域网IP:8001/internal/rag/files/{fileId}`。
- 如果历史记录里只有 `http://localhost:8000/uploads/mn.jpg` 这类 URL，RAG 只在响应里把 `localhost` 改为当前局域网 IP，端口和路径保持不变。
- 如果 URL 已经是真实域名或固定 IP，例如 `http://example.com/a.jpg`，RAG 不会改写。
- GET 查询接口不修改数据库，只修改本次响应内容。

示例：

```text
http://localhost:8000/uploads/mn.jpg
-> http://当前局域网IP:8000/uploads/mn.jpg

http://localhost:8001/internal/rag/files/file_xxx
-> http://当前局域网IP:8001/internal/rag/files/file_xxx
```

如果断网重连后 IP 变化，下一次查询响应会重新获取当前 IP。若自动识别仍然不符合预期，可以设置 `RAG_LAN_IP_OVERRIDE` 强制指定，例如你的 WLAN 地址 `192.168.253.34`。

## 4. 启动和自检

### 4.1 运行冒烟测试

```powershell
python -m rag_service.smoke_test
```

成功时会输出：

```text
RAG smoke test passed
```

这个测试会在临时目录里跑完整流程，不会污染你当前 `rag_service/data/` 里的真实数据库。

测试覆盖内容：

- 文档入库。
- 多模态参数参与检索。
- 新建、追加、查询、删除会话。
- 会话和待审接口接收后端临时文件 URL，并由 RAG 自动下载托管。
- 新增含文件 URL 的待审记录。
- 查询待审列表和详情。
- 审批通过后只把文本写入知识库。
- 驳回待审记录。

### 4.2 启动 RAG HTTP 服务

```powershell
python -m uvicorn rag_service.app:app --reload --port 8001
```

启动成功后访问健康检查：

```powershell
Invoke-RestMethod -Uri "http://localhost:8001/health"
```

期望结果：

```json
{
  "status": "ok"
}
```

接口文档页面：

```text
http://localhost:8001/docs
```

## 5. 离线导入 PDF 知识

把 PDF 文件放到：

```text
rag_service/data/raw_pdfs/
```

然后执行：

```powershell
python -m rag_service.ingest_pdf
```

执行后会发生这些事：

```mermaid
flowchart TD
    A["PDF 文件"] --> B["提取文本"]
    B --> C["文本切片"]
    C --> D["写入 rag.sqlite3 的 knowledge_chunks"]
    C --> E["生成 embedding"]
    E --> F["写入 Chroma 向量库"]
```

背后意义：

- PDF 是初始可信知识来源，可以直接进入正式知识库。
- SQLite 保存原文切片，方便查看和追溯。
- Chroma 保存向量，用于后续用户问题检索。

## 6. 正式接口总览

当前正式接口统一使用 `/internal/rag/*`，表示它们是“后端模块调用 RAG 模块”的内部接口。

| 模块 | 功能 | 请求方式 | 接口路径 | 多模态 |
| --- | --- | --- | --- | --- |
| 文件托管 | 上传文件 | POST | `/internal/rag/files` | 可选备用，直接接收文件本体 |
| 文件托管 | 访问文件 | GET | `/internal/rag/files/{fileId}` | 返回文件本体 |
| 核心检索 | 向量检索 | POST | `/internal/rag/retrieve` | 支持，传 RAG URL 或文件元数据 |
| 对话存储 | 获取会话列表 | GET | `/internal/rag/conversations` | 不需要 |
| 对话存储 | 获取会话详情 | GET | `/internal/rag/conversations/{id}` | 支持返回 URL |
| 对话存储 | 新建或追加会话 | POST | `/internal/rag/conversations` | 支持，传后端临时 URL，RAG 自动接管 |
| 对话存储 | 删除会话 | DELETE | `/internal/rag/conversations/{id}` | 不需要 |
| 审核处理 | 新增待审 | POST | `/internal/rag/pending-records` | 支持，传后端临时 URL，RAG 自动接管 |
| 审核处理 | 待审列表 | GET | `/internal/rag/pending-records` | 不返回完整文件列表 |
| 审核处理 | 待审详情 | GET | `/internal/rag/pending-records/{id}` | 支持返回 URL |
| 审核处理 | 拒绝待审 | DELETE | `/internal/rag/pending-records/{id}` | 不需要 |
| 审核处理 | 审批通过 | POST | `/internal/rag/pending-records/{id}/approve` | 入库时剔除多模态 |

旧接口仍然保留兼容：

- `POST /api/rag/retrieve`
- `GET /api/rag/pending-records`
- `POST /api/rag/pending-records`
- `POST /api/rag/pending-records/approve`
- `POST /api/rag/pending-records/reject`

新开发建议优先使用 `/internal/rag/*`。

## 7. 核心检索流程

### 7.1 请求示例

```powershell
$body = @{
  userId = "u_001"
  conversationId = "conv_demo_001"
  message = "发动机运行时有周期性异响，可能是什么原因？"
  topK = 5
  files = @(
    @{
      fileId = "file_xxx"
      fileName = "engine_noise.jpg"
      fileUrl = "http://localhost:8001/internal/rag/files/file_xxx"
      fileType = "image/jpeg"
      size = 12345
    }
  )
} | ConvertTo-Json -Depth 5

Invoke-RestMethod `
  -Uri "http://localhost:8001/internal/rag/retrieve" `
  -Method POST `
  -ContentType "application/json" `
  -Body $body
```

### 7.2 返回含义

返回结果中最重要的是 `chunks`：

```json
{
  "success": true,
  "message": "retrieve success",
  "data": {
    "conversationId": "conv_demo_001",
    "userId": "u_001",
    "chunks": [
      {
        "chunkId": "manual_001_chunk_0001",
        "content": "相关检修知识片段",
        "score": 0.82,
        "source": "sample",
        "documentId": "manual_001",
        "metadata": {}
      }
    ]
  }
}
```

### 7.3 背后意义

当前 mock embedding 还不能真正理解图片内容，所以 RAG 会把下面这些信息拼成一个整体用于检索：

- 用户文本 `message`
- 文件名 `fileName`
- 文件类型 `fileType`
- 文件 URL `fileUrl`

将来接入真实混合多模态 embedding 时，只需要替换 `embedding.py` 中的 provider，接口形态可以保持不变。

注意：

> 用户输入可以多模态，但当前知识库只存文本，所以检索结果仍然是文本知识条目。

## 8. 会话存储流程

会话数据从大到小分为：

```text
某个用户的所有会话 -> 单个会话 -> 一次 user/assistant 消息
```

### 8.1 新建会话

如果 `id` 为空，RAG 会自动生成 `conv_` 开头的会话 ID。

```powershell
$body = @{
  userId = "u_001"
  title = "发动机异响咨询"
  messages = @(
    @{
      role = "user"
      content = "发动机运行时有周期性异响"
      files = @(
        @{
          fileName = "noise.png"
          fileUrl = "http://backend.local/uploads/noise.png"
          fileType = "image/png"
        }
      )
    },
    @{
      role = "assistant"
      content = "建议先检查轴承磨损和固定螺栓。"
      files = @()
    }
  )
} | ConvertTo-Json -Depth 6

Invoke-RestMethod `
  -Uri "http://localhost:8001/internal/rag/conversations" `
  -Method POST `
  -ContentType "application/json" `
  -Body $body
```

返回示例：

```json
{
  "success": true,
  "message": "upsert conversation success",
  "data": {
    "id": "conv_xxx",
    "messageCount": 2
  }
}
```

### 8.2 追加会话消息

把上一步返回的 `id` 传回去，就会追加消息。

```powershell
$body = @{
  id = "conv_xxx"
  userId = "u_001"
  title = "发动机异响复查"
  messages = @(
    @{
      role = "user"
      content = "复查后发现轴承温度偏高。"
      files = @()
    }
  )
} | ConvertTo-Json -Depth 5

Invoke-RestMethod `
  -Uri "http://localhost:8001/internal/rag/conversations" `
  -Method POST `
  -ContentType "application/json" `
  -Body $body
```

### 8.3 获取某个用户的会话列表

```powershell
Invoke-RestMethod -Uri "http://localhost:8001/internal/rag/conversations?userId=u_001"
```

返回只包含会话标题和时间，不包含完整聊天记录：

```json
{
  "success": true,
  "data": {
    "conversations": [
      {
        "id": "conv_xxx",
        "userId": "u_001",
        "title": "发动机异响复查",
        "createdAt": "2026-06-30T10:00:00+00:00",
        "updatedAt": "2026-06-30T10:03:00+00:00"
      }
    ]
  }
}
```

这样设计是为了避免列表页一次性拉取大量历史消息。

### 8.4 获取会话详情

```powershell
Invoke-RestMethod -Uri "http://localhost:8001/internal/rag/conversations/conv_xxx?userId=u_001"
```

返回完整消息，包括文件 URL：

```json
{
  "success": true,
  "data": {
    "id": "conv_xxx",
    "userId": "u_001",
    "title": "发动机异响复查",
    "messages": [
      {
        "role": "user",
        "content": "发动机运行时有周期性异响",
        "files": [
          {
            "fileName": "noise.png",
            "fileUrl": "http://backend.local/uploads/noise.png",
            "fileType": "image/png"
          }
        ]
      }
    ]
  }
}
```

### 8.5 删除会话

```powershell
Invoke-RestMethod `
  -Uri "http://localhost:8001/internal/rag/conversations/conv_xxx?userId=u_001" `
  -Method DELETE
```

当前采用硬删除：会话标题和消息都会删除。

## 9. 待审记录流程

待审流程用于把一线维护人员的真实对话经验沉淀进知识库。

完整流程是：

```mermaid
flowchart TD
    A["后端提交原始对话和文件 URL"] --> B["RAG 写入 pending_records"]
    B --> C["管理员查看待审列表"]
    C --> D{"是否通过"}
    D -->|"不通过"| E["删除待审记录"]
    D -->|"通过"| F["提取纯文本"]
    F --> G["切片"]
    G --> H["写入 knowledge_chunks"]
    G --> I["生成 embedding"]
    I --> J["写入 Chroma"]
    H --> K["删除 pending_records 原记录"]
```

### 9.1 新增待审记录

```powershell
$body = @{
  summary = "发动机启动困难案例"
  sourceUserId = "u_001"
  source = "backend"
  dialogue = @(
    @{
      role = "user"
      content = "摩托车发动机启动困难，并伴随异常响声。"
      files = @(
        @{
          fileName = "engine.jpg"
          fileUrl = "http://backend.local/uploads/engine.jpg"
          fileType = "image/jpeg"
        }
      )
    },
    @{
      role = "assistant"
      content = "检查发现火花塞积碳，清理后启动恢复正常。"
      files = @()
    }
  )
} | ConvertTo-Json -Depth 6

Invoke-RestMethod `
  -Uri "http://localhost:8001/internal/rag/pending-records" `
  -Method POST `
  -ContentType "application/json" `
  -Body $body
```

返回示例：

```json
{
  "success": true,
  "message": "add pending record success",
  "data": {
    "id": 1,
    "status": "pending"
  }
}
```

### 9.2 查看待审列表

```powershell
Invoke-RestMethod -Uri "http://localhost:8001/internal/rag/pending-records"
```

列表只返回概要，不返回完整对话：

```json
{
  "records": [
    {
      "id": 1,
      "summary": "发动机启动困难案例",
      "sourceUserId": "u_001",
      "source": "backend",
      "status": "pending",
      "hasMultimodal": true
    }
  ]
}
```

### 9.3 查看待审详情

```powershell
Invoke-RestMethod -Uri "http://localhost:8001/internal/rag/pending-records/1"
```

详情会返回完整 `dialogue`，包含文件 URL，方便管理员审核上下文。

### 9.4 审批不通过

```powershell
Invoke-RestMethod `
  -Uri "http://localhost:8001/internal/rag/pending-records/1" `
  -Method DELETE
```

不通过时直接删除，不写入正式知识库，也不写入向量库。

### 9.5 审批通过

```powershell
Invoke-RestMethod `
  -Uri "http://localhost:8001/internal/rag/pending-records/1/approve" `
  -Method POST
```

审批通过时 RAG 会做这些事：

1. 读取 `pending_records` 中的记录。
2. 丢弃 `files` 里的多模态 URL。
3. 拼接 `summary` 和 `dialogue[*].content` 的所有文本。
4. 按 `chunk_size` 和 `chunk_overlap` 切片。
5. 写入 `knowledge_chunks`。
6. 对切片生成 embedding。
7. 写入 Chroma。
8. 删除原待审记录。

注意：

> 当前不调用大模型做总结，直接对原始对话纯文本入库。文件 URL 只用于审核查看，不进入正式知识切片和向量库。若待审记录里传入的是后端临时 URL，RAG 会先下载文件并替换成自己的长期 URL 后再保存。

## 10. 为什么文件本体要先进入 RAG

现在的目标是让 RAG 成为整个项目的数据来源，所以多模态文件本体不能只放在后端临时目录里。

主流程推荐是：后端在会话或待审 JSON 中传入临时 `fileUrl`，RAG 在接口内部自动下载并接管文件。

```mermaid
flowchart LR
    FE["Vue 前端上传文件"] --> API["后端临时保存文件"]
    API --> JSON_API["POST /internal/rag/conversations 或 pending-records"]
    JSON_API --> DOWNLOAD["RAG 根据后端临时 fileUrl 下载文件"]
    DOWNLOAD --> STORE["RAG 保存到 data/files"]
    STORE --> META["rag_files 保存元数据"]
    META --> REWRITE["替换为 RAG fileId + fileUrl"]
    REWRITE --> DB["会话库/待审表保存 RAG URL"]
```

`POST /internal/rag/files` 仍然保留，作为后端直接把文件本体上传给 RAG 的备用接口。

这样做的好处：

- 后端不需要长期保存多模态文件。
- 用户重新登录后，历史会话中的图片、PDF、音频仍然能通过 RAG URL 访问。
- RAG 返回详情时会把 `localhost` 文件 URL 动态改成当前局域网 IP，方便后端和前端在局域网中访问。
- 会话库和待审表只保存 `fileId/fileUrl/fileName/fileType/size`，文件本体放在 `data/files/`。
- 审批通过时仍只把文本写入 `knowledge_chunks` 和 Chroma，不把文件内容写入向量库。

## 11. 数据文件在哪里

默认情况下，运行服务或导入数据后会出现：

```text
rag_service/data/
├── rag.sqlite3              # 原始知识库：knowledge_chunks + pending_records
├── conversation.sqlite3     # 会话数据库：conversations + conversation_messages
├── chroma/                  # Chroma 向量数据库目录
│   ├── chroma.sqlite3       # Chroma 内部元数据
│   └── <uuid>/              # Chroma 内部向量索引文件
└── raw_pdfs/                # PDF 原始资料
```

如果你运行的是：

```powershell
python -m rag_service.smoke_test
```

测试数据在临时目录里，测试结束会自动删除，所以你不会在 `rag_service/data/` 里看到 smoke test 的数据库文件。

## 12. 推荐调试顺序

第一次调试建议按这个顺序：

1. `python -m rag_service.smoke_test`
2. `python -m uvicorn rag_service.app:app --reload --port 8001`
3. 访问 `http://localhost:8001/health`
4. 放入 PDF 并执行 `python -m rag_service.ingest_pdf`
5. 调用 `/internal/rag/conversations`，在 `files.fileUrl` 中传后端临时 URL，确认详情里已变成 RAG fileUrl
6. 调用 `/internal/rag/pending-records` 新增待审，同样确认待审详情里的文件 URL 已由 RAG 接管
7. 调用 `/internal/rag/files` 是可选备用路径，用于后端直接上传文件本体
8. 调用 `/internal/rag/retrieve` 看是否能检索到 chunk
9. 调用 `/internal/rag/pending-records/{id}/approve` 审批入库
10. 再次调用 `/internal/rag/retrieve` 验证新知识是否能被检索

## 13. 常见问题

### 13.1 为什么我没看到调用向量模型 API

因为默认配置是：

```text
RAG_EMBEDDING_PROVIDER=mock
```

当前 mock embedding 是本地确定性算法，不访问网络，不需要 API Key。它适合课程项目开发和接口联调。

如果以后接云端 embedding，需要扩展 `embedding.py` 里的 `CloudEmbeddingProvider`。

### 13.2 为什么检索走的是 Chroma，不直接查 `rag.sqlite3`

当前检索流程是：

```text
用户问题 + files URL
-> embedding.py 生成 query 向量
-> Chroma 相似度检索
-> 返回最相似的文本 chunk
```

这个流程不直接读取 `rag.sqlite3`。

但 `rag.sqlite3` 仍然重要，因为它是原始知识库，负责保存可追溯文本、待审记录和后续重建向量库所需的数据。

### 13.3 为什么 `rag.sqlite3` 和 Chroma 里都有文本

为了开发简单，当前 Chroma 中也保存了一份 `document` 文本，这样检索时可以直接返回 chunk 内容。

两边关系是：

| 数据 | `rag.sqlite3` | Chroma |
| --- | --- | --- |
| 正式知识文本 | 有 | 有一份 document 副本 |
| metadata | 有 | 有一份检索用副本 |
| embedding 向量 | 没有 | 有 |
| 待审记录 | 有 | 没有 |
| 会话记录 | 没有 | 没有，单独在 `conversation.sqlite3` |

### 13.4 为什么审批通过后要删除待审记录

因为待审表只表示“等待管理员处理”。审批通过后，它已经进入正式知识库；审批不通过后，它被丢弃。

这样 `pending_records` 永远只保存真正待处理的数据，管理员页面会更清爽。

### 13.5 VS Code 插件打不开 SQLite 怎么办

建议确认三点：

1. 打开的文件是 `rag_service/data/rag.sqlite3` 或 `rag_service/data/conversation.sqlite3`。
2. 服务没有长时间占用数据库写事务。
3. 使用 SQLite 插件的 “Open Database” 命令，而不是把 `.sqlite3` 当普通文本打开。

也可以用命令行确认表是否存在：

```powershell
sqlite3 rag_service\data\rag.sqlite3 ".tables"
sqlite3 rag_service\data\conversation.sqlite3 ".tables"
```

如果系统没有 `sqlite3` 命令，可以继续用 VS Code 插件查看。

## 14. 一句话总结

这个 RAG 模块现在负责三件事：

> 第一，维护文本知识库和向量库；第二，保存用户历史会话；第三，把一线对话经验经过管理员审批后沉淀成新的可检索文本知识。
