# RAG 模块中文上手指南

本文档面向第一次接触本项目的组员，目标是帮助你完成三件事：

- 把 RAG 模块的运行环境配置好。
- 按步骤跑通“导入知识、检索知识、提交待审批、审批入库、驳回删除”的完整流程。
- 理解每一步背后的设计意义，知道为什么项目要这样拆分。

本指南对应的代码目录是：

```text
rag_service/
```

## 1. 先理解这个模块在项目中的位置

本项目整体可以拆成三层：

```mermaid
flowchart LR
    FE[Vue 前端] --> API[FastAPI 后端]
    API --> LLM[云端大模型]
    API --> RAG[RAG 模块]
    RAG --> DB[(SQLite 原始数据库)]
    RAG --> VDB[(Chroma 向量数据库)]
```

各部分职责如下：

| 模块 | 职责 |
| --- | --- |
| Vue 前端 | 展示页面，收集用户输入，显示检修建议和审批内容 |
| FastAPI 后端 | 负责业务接口、用户会话、大模型调用、把请求转发给 RAG |
| RAG 模块 | 负责知识切片、向量化、相似度检索、待审批内容管理和知识入库 |
| 云端大模型 | 根据 RAG 找到的知识片段生成最终回答或对话总结 |
| SQLite 原始数据库 | 保存原始文本、正式知识切片、待审批总结 |
| Chroma 向量数据库 | 保存知识切片的向量，用于语义检索 |

一句话理解：

> 后端问 RAG：“这段故障描述和哪些知识最相关？”RAG 返回知识片段；后端再把这些片段交给大模型生成最终检修建议。

## 2. 为什么要有 SQLite 和向量数据库

RAG 系统一般需要两类数据。

第一类是“可追溯的原始文本”，例如：

- PDF 检修手册切出来的文字。
- 一线维护人员总结的维修经验。
- 管理员审批通过后的检修案例。

这些内容放在 SQLite 中，方便查看、修改、删除和追溯来源。

第二类是“用于语义检索的向量索引”，例如：

```text
文本：轴承磨损会导致设备运行时出现周期性异响。
向量：[0.12, -0.04, 0.33, ...]
```

这些向量放在 Chroma 中，方便根据用户问题做相似度检索。

所以两者关系是：

```mermaid
flowchart LR
    A[原始文本] --> B[SQLite 保存原文]
    A --> C[生成 embedding 向量]
    C --> D[Chroma 保存向量索引]
```

SQLite 解决“知识是什么、从哪来、能不能追溯”的问题。

Chroma 解决“用户问的问题和哪些知识最相似”的问题。

## 3. 目录结构

```text
rag_service/
├── app.py                  # FastAPI HTTP 服务入口，暴露 5 个接口
├── service.py              # RAG 核心业务逻辑
├── db.py                   # SQLite 数据库表结构和增删查操作
├── vector_store.py         # Chroma/本地向量库统一封装
├── embedding.py            # 文本转向量，当前默认 mock embedding
├── text_splitter.py        # 文本切片工具
├── schemas.py              # 接口请求和响应结构
├── config.py               # 路径、chunk 大小、向量库等配置
├── ingest_pdf.py           # PDF 离线导入脚本
├── smoke_test.py           # 核心流程自测脚本
├── requirements.txt        # 依赖列表
├── README.md               # 模块说明文档
└── data/
    └── raw_pdfs/           # 放 PDF 原始资料
```

建议阅读顺序：

1. 先读 `README.md`。
2. 再读 `schemas.py`，理解接口字段。
3. 再读 `app.py`，看 HTTP 接口怎么暴露。
4. 重点读 `service.py`，看核心流程怎么串起来。
5. 最后读 `db.py`、`vector_store.py`、`embedding.py`。

## 4. 环境配置

### 4.1 基础要求

建议环境：

| 项目 | 建议版本 |
| --- | --- |
| 操作系统 | Windows 11 |
| Python | 3.10 或以上 |
| pip | 随 Python 安装 |
| 运行目录 | 项目根目录 `C:\Desktop\大三\大三下\软件综合实践` |

检查 Python：

```powershell
python --version
```

如果能看到类似下面输出，说明 Python 可用：

```text
Python 3.10.x
```

### 4.2 创建虚拟环境

在项目根目录执行：

```powershell
python -m venv .venv
```

激活虚拟环境：

```powershell
.\.venv\Scripts\Activate.ps1
```

如果 PowerShell 提示脚本执行策略限制，可以临时执行：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

然后再次激活：

```powershell
.\.venv\Scripts\Activate.ps1
```

背后意义：

- 虚拟环境用于隔离依赖。
- 不同项目不会互相污染 Python 包。
- 课程答辩或组员协作时，依赖更容易复现。

### 4.3 安装依赖

```powershell
pip install -r rag_service\requirements.txt
```

主要依赖含义：

| 依赖 | 作用 |
| --- | --- |
| `fastapi` | 提供 HTTP 接口服务 |
| `uvicorn` | 启动 FastAPI 服务 |
| `pydantic` | 定义请求和响应数据结构 |
| `chromadb` | 向量数据库 |
| `pypdf` | 从 PDF 中提取文本 |

如果暂时不安装完整依赖，也可以先跑核心测试。代码中提供了本地 JSON 向量库 fallback，方便在没有 Chroma 时验证业务逻辑。

## 5. 配置项说明

RAG 模块默认可以直接运行，也可以通过环境变量调整配置。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RAG_DATA_DIR` | `rag_service/data` | 数据目录 |
| `RAG_SQLITE_PATH` | `rag_service/data/rag.sqlite3` | SQLite 数据库路径 |
| `RAG_CHROMA_PATH` | `rag_service/data/chroma` | Chroma 数据目录 |
| `RAG_LOCAL_VECTOR_PATH` | `rag_service/data/local_vectors.json` | 本地 fallback 向量库路径 |
| `RAG_VECTOR_BACKEND` | `auto` | 向量库后端，自动优先 Chroma |
| `RAG_EMBEDDING_PROVIDER` | `mock` | embedding 提供方 |
| `RAG_EMBEDDING_DIMENSION` | `384` | mock embedding 维度 |
| `RAG_CHUNK_SIZE` | `500` | 每个文本切片大小 |
| `RAG_CHUNK_OVERLAP` | `80` | 相邻切片重叠长度 |

如果想强制使用本地 fallback 向量库：

```powershell
$env:RAG_VECTOR_BACKEND = "local"
```

如果想强制使用 Chroma：

```powershell
$env:RAG_VECTOR_BACKEND = "chroma"
```

背后意义：

- `auto` 适合开发，能自动适应当前环境。
- `chroma` 适合正式演示，能体现真实向量数据库。
- `local` 适合调试，不依赖 Chroma。

## 6. 第一次运行：先跑核心自测

在项目根目录执行：

```powershell
python -m rag_service.smoke_test
```

成功时会看到：

```text
RAG smoke test passed
```

这个测试会自动完成：

1. 创建临时 SQLite 数据库。
2. 创建临时向量库。
3. 插入一段样例知识。
4. 执行检索。
5. 新增待审批记录。
6. 审批通过并入库。
7. 新增另一条待审批记录。
8. 审批不通过并删除。
9. 测试不存在 ID 的异常处理。

背后意义：

> 这一步不是为了演示给用户看，而是为了证明 RAG 模块核心逻辑是通的。只要 smoke test 通过，就说明 SQLite、切片、embedding、向量检索、审批流程这些关键环节可以串起来。

## 7. 启动 RAG HTTP 服务

安装依赖后执行：

```powershell
uvicorn rag_service.app:app --reload --port 8001
```

启动成功后访问：

```text
http://localhost:8001/health
```

预期返回：

```json
{
  "status": "ok"
}
```

背后意义：

- `rag_service.app:app` 表示启动 `rag_service/app.py` 里的 FastAPI 对象。
- `--reload` 表示代码修改后自动重启，开发阶段很方便。
- `--port 8001` 表示 RAG 服务监听 8001 端口。

后端模块后续就可以通过 HTTP 请求访问：

```text
http://localhost:8001/api/rag/...
```

## 8. 五个接口如何测试

下面使用 PowerShell 的 `Invoke-RestMethod` 测试接口。

测试前请确认 RAG 服务已经启动。

### 8.1 新增待审批条目

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://localhost:8001/api/rag/pending-records" `
  -ContentType "application/json" `
  -Body '{"dialogue":"本次检修中，设备出现周期性异常响声，经检查发现轴承磨损，更换轴承后恢复正常。","source":"manual-test"}'
```

预期返回类似：

```json
{
  "success": true,
  "message": "add pending record success",
  "data": {
    "id": 1
  }
}
```

背后意义：

这一步模拟“一线维护人员提交对话总结”。此时内容只进入 `pending_records`，还不能被检索。

### 8.2 查询待审批条目

```powershell
Invoke-RestMethod `
  -Method Get `
  -Uri "http://localhost:8001/api/rag/pending-records"
```

预期能看到刚才新增的记录。

背后意义：

这一步模拟“管理员打开审批页面”。管理员看到的是 `pending_records` 表里的内容。

### 8.3 审批通过

假设上一步返回的待审批 ID 是 `1`：

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://localhost:8001/api/rag/pending-records/approve" `
  -ContentType "application/json" `
  -Body '{"ids":[1]}'
```

预期返回类似：

```json
{
  "success": true,
  "message": "approve pending records success",
  "data": {
    "approvedIds": [1],
    "chunkCount": 1,
    "chunkIds": ["pending_1_chunk_0001"],
    "indexed": true
  }
}
```

背后意义：

审批通过后，RAG 模块会做四件事：

1. 从 `pending_records` 读取内容。
2. 切片。
3. 写入 `knowledge_chunks`。
4. 写入向量数据库。
5. 删除 `pending_records` 中的原记录。

这条知识从“待审批经验”变成“正式可检索知识”。

### 8.4 检索知识

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://localhost:8001/api/rag/retrieve" `
  -ContentType "application/json" `
  -Body '{"conversationId":"conv_001","message":"设备运行时有异常响声，可能是什么原因？","topK":5}'
```

预期返回相关 chunk。

背后意义：

这一步模拟“后端把用户故障问题交给 RAG”。RAG 不生成最终回答，只返回最相关的知识片段。后端再把这些片段交给大模型生成检修建议。

### 8.5 审批不通过

先再新增一条待审批记录：

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://localhost:8001/api/rag/pending-records" `
  -ContentType "application/json" `
  -Body '{"dialogue":"这是一条不完整的检修经验。","source":"manual-test"}'
```

假设返回 ID 是 `2`，执行驳回：

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://localhost:8001/api/rag/pending-records/reject" `
  -ContentType "application/json" `
  -Body '{"ids":[2]}'
```

背后意义：

审批不通过的内容会被直接删除，不进入 `knowledge_chunks`，也不会进入向量数据库。

这样可以防止错误经验污染知识库。

## 9. PDF 离线导入流程

### 9.1 放入 PDF

将检修手册 PDF 放到：

```text
rag_service/data/raw_pdfs/
```

例如：

```text
rag_service/data/raw_pdfs/motor_manual.pdf
```

### 9.2 执行导入脚本

```powershell
python -m rag_service.ingest_pdf
```

脚本会扫描 `raw_pdfs` 目录中的所有 PDF 文件。

### 9.3 导入背后发生了什么

```mermaid
flowchart TD
    A[PDF 文件] --> B[pypdf 抽取文本]
    B --> C[text_splitter 切片]
    C --> D[embedding.py 生成向量]
    C --> E[db.py 写入 knowledge_chunks]
    D --> F[vector_store.py 写入 Chroma]
```

背后意义：

- PDF 是初始可信资料，所以导入后直接进入正式知识库。
- 一线维护人员提交的经验不是初始可信资料，所以必须先进 `pending_records` 等待审批。

## 10. 两张表的实际意义

### 10.1 `knowledge_chunks`

这是正式知识表。

里面每一行代表一个可检索知识片段。

典型字段包括：

| 字段 | 说明 |
| --- | --- |
| `chunk_id` | 切片唯一 ID |
| `document_id` | 原始文档或来源 ID |
| `content` | 切片文本 |
| `source_type` | 来源类型，比如 manual、conversation_summary |
| `source` | 来源文件或来源说明 |
| `metadata_json` | 附加元数据 |
| `created_at` | 入库时间 |

为什么要保存它？

- 方便追溯向量库中的每条向量来自哪段原文。
- 方便以后重新生成向量。
- 方便后台展示知识内容。

### 10.2 `pending_records`

这是待审批表。

里面每一行代表一条还没有经过管理员确认的经验总结。

典型字段包括：

| 字段 | 说明 |
| --- | --- |
| `id` | 待审批条目 ID |
| `dialogue` | 对话总结文本 |
| `source` | 来源 |
| `status` | 当前状态，默认为 pending |
| `created_at` | 创建时间 |

为什么要有它？

- 一线经验不一定可靠，必须先审核。
- 审核前不进入向量库，避免错误内容被检索出来。
- 管理员有明确入口处理“知识沉淀”。

## 11. 为什么当前默认使用 mock embedding

当前 `embedding.py` 默认使用 `MockEmbeddingProvider`。

它不是生产级 embedding，但很适合课程开发阶段：

- 不需要 API Key。
- 不需要联网。
- 不产生费用。
- 每次结果稳定，方便测试。

后续如果要接真实云端 embedding，可以扩展：

```text
CloudEmbeddingProvider
```

例如可以接：

- Qwen / DashScope embedding。
- OpenAI-compatible embedding 服务。
- 其他学校或企业提供的 embedding API。

背后意义：

> 先用 mock embedding 跑通系统闭环，再替换成真实 embedding 提升检索效果。这是更稳的开发节奏。

## 12. 常见问题

### 12.1 启动服务时报 `FastAPI is required`

说明没有安装 FastAPI。

执行：

```powershell
pip install -r rag_service\requirements.txt
```

### 12.2 Chroma 安装失败怎么办

可以先使用本地 fallback：

```powershell
$env:RAG_VECTOR_BACKEND = "local"
python -m rag_service.smoke_test
```

这能保证核心业务流程先跑通。

### 12.3 为什么检索结果看起来不够准

当前默认是 mock embedding，主要用于开发验证。

想提高检索效果，需要：

1. 接入真实云端 embedding。
2. 准备更高质量的检修文档。
3. 调整 `RAG_CHUNK_SIZE` 和 `RAG_CHUNK_OVERLAP`。
4. 优化用户问题和设备信息的拼接方式。

### 12.4 为什么审批不通过直接删除

这是当前项目约定。

好处是简单清晰：

- `pending_records` 只保存真正待处理的数据。
- 驳回内容不会污染正式知识库。
- 课程项目实现成本低。

如果后续需要审计记录，可以改成软删除或增加 `rejected_records` 表。

## 13. 推荐演示顺序

答辩或组内演示时，可以按这个顺序讲：

1. 说明 RAG 模块负责知识检索和知识入库。
2. 展示 SQLite + Chroma 的双存储设计。
3. 跑 `python -m rag_service.smoke_test` 证明核心流程可用。
4. 启动 `uvicorn rag_service.app:app --reload --port 8001`。
5. 调用新增待审批接口。
6. 调用查询待审批接口。
7. 调用审批通过接口。
8. 调用检索接口，展示刚入库的知识可以被检索。
9. 调用审批不通过接口，说明错误经验不会进入知识库。
10. 总结“知识沉淀闭环”：检修经验 -> 待审批 -> 入库 -> 后续可检索。

## 14. 一句话记忆

这个模块的核心闭环是：

```text
PDF/经验总结 -> 文本切片 -> 原文入 SQLite -> 向量入 Chroma -> 用户问题语义检索 -> 返回相关知识片段
```

其中一线维护人员的新经验必须先进入：

```text
pending_records
```

管理员审批通过后，才会进入：

```text
knowledge_chunks + 向量数据库
```

这样既能让知识库不断增长，又能避免错误经验直接污染检索结果。

