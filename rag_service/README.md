# RAG 模块说明文档

本目录是“设备检修知识检索与作业系统”的独立 RAG 服务模块。它负责维护检修知识数据、执行语义检索、管理待审批知识条目，并为后端模块提供 5 个 HTTP 接口。

你可以把这个模块理解成系统里的“知识检索引擎”：后端把用户问题或对话总结交给 RAG 模块，RAG 模块负责从知识库里找相关内容，或者把新知识经过审批后加入知识库。

## 1. 模块整体定位

项目主流程中有三个主要角色：

- Vue 前端：负责页面展示和用户操作。
- FastAPI 后端：负责业务接口、大模型调用、用户会话管理。
- RAG 模块：负责知识切片、向量化、检索、待审批内容管理和知识入库。

本模块只做 RAG 相关工作，不直接调用云端大模型生成最终回答。云端大模型总结对话、生成检修建议等工作由后端完成。

整体关系如下：

```mermaid
flowchart LR
    FE[Vue 前端] --> API[FastAPI 后端]
    API --> LLM[云端大模型]
    API --> RAG[RAG 模块]
    RAG --> DB[(SQLite 原始数据库)]
    RAG --> VDB[(Chroma 向量数据库)]
```

## 2. 三类数据源头

当前 RAG 模块围绕三类数据源工作。

### 2.1 原始数据源：PDF 文件

原始数据源指最开始还没有进入数据库的资料，比如：

- 设备检修手册 PDF。
- 故障处理规范 PDF。
- 维修案例文档 PDF。

这些 PDF 文件放在：

```text
rag_service/data/raw_pdfs/
```

然后通过离线脚本导入：

```bash
python -m rag_service.ingest_pdf
```

导入时会做几件事：

1. 读取 PDF 文本。
2. 按固定长度切片。
3. 写入 SQLite 的 `knowledge_chunks` 表。
4. 生成向量。
5. 写入向量数据库。

### 2.2 原始数据库：SQLite

SQLite 是 RAG 模块维护的原始数据库。它保存可追溯的文本数据和待审批内容。

当前设计了两张核心表：

| 表名 | 作用 |
| --- | --- |
| `knowledge_chunks` | 已经正式入库的知识切片，和向量数据库保持一致 |
| `pending_records` | 待审批知识条目，一线维护人员提交总结后先进入这里 |

`knowledge_chunks` 可以理解为“正式知识表”。里面的数据已经可以被 RAG 检索。

`pending_records` 可以理解为“待审核暂存表”。里面的数据还不能被检索，必须管理员审批通过后才能进入正式知识表和向量数据库。

### 2.3 向量数据库：Chroma

向量数据库负责语义检索。

例如用户输入：

```text
设备运行时有周期性异常响声
```

RAG 模块会把这句话转成向量，然后去向量数据库里找语义相近的知识切片，比如：

```text
轴承磨损会导致设备运行时出现周期性异响。
```

本项目优先使用 Chroma。如果当前环境没有安装 Chroma，并且配置为 `RAG_VECTOR_BACKEND=auto`，模块会自动回退到本地 JSON 向量库，方便开发和测试。

## 3. 数据流转逻辑

### 3.1 PDF 初始知识入库

PDF 是系统最初的知识来源。

```mermaid
flowchart TD
    A[PDF 原始文件] --> B[抽取文本]
    B --> C[文本切片]
    C --> D[写入 SQLite knowledge_chunks]
    C --> E[生成 embedding 向量]
    E --> F[写入 Chroma 向量数据库]
```

这条流程的特点是：PDF 是管理员提前准备好的可信资料，所以导入后可以直接进入正式知识库。

### 3.2 用户问题检索

当用户在前端输入故障描述后，后端会调用 RAG 模块检索相关知识。

```mermaid
sequenceDiagram
    participant API as FastAPI 后端
    participant RAG as RAG 模块
    participant VDB as 向量数据库

    API->>RAG: POST /api/rag/retrieve
    RAG->>RAG: 将 message 转为向量
    RAG->>VDB: 相似度检索
    VDB-->>RAG: 返回相关 chunks
    RAG-->>API: 返回 chunks、score、source
```

RAG 模块只返回检索到的知识片段，不负责生成最终检修建议。后端拿到这些知识片段后，再交给云端大模型生成回答。

### 3.3 对话总结待审批

一线维护人员完成一次检修对话后，后端会让大模型总结本轮对话。总结后的内容发送给 RAG 模块，RAG 模块先写入 `pending_records`。

```mermaid
flowchart TD
    A[后端提交对话总结] --> B[RAG 接收总结文本]
    B --> C[写入 pending_records]
    C --> D[等待管理员审批]
```

注意：这一步不会写入向量数据库。因为一线人员提交的经验可能不完整或不准确，需要管理员先审核。

### 3.4 管理员审批通过

管理员审批通过后，RAG 模块会把待审批条目正式转入知识库。

```mermaid
flowchart TD
    A[管理员审批通过] --> B[RAG 读取 pending_records]
    B --> C[文本切片]
    C --> D[写入 knowledge_chunks]
    C --> E[生成 embedding]
    E --> F[写入向量数据库]
    F --> G[删除 pending_records 中对应记录]
```

审批通过后，这条知识就可以参与后续 RAG 检索。

### 3.5 管理员审批不通过

管理员审批不通过时，RAG 模块直接删除对应待审批条目。

```mermaid
flowchart TD
    A[管理员审批不通过] --> B[RAG 删除 pending_records 中对应记录]
    B --> C[不写入 knowledge_chunks]
    B --> D[不写入向量数据库]
```

本项目当前采用“直接舍弃”策略，不保留 rejected 历史记录。

## 4. 对外提供的 5 个接口

RAG 模块对后端提供 5 个接口，路径与 `RAG_BACKEND_INTERFACES.md` 保持一致。

### 4.1 检索知识片段

```http
POST /api/rag/retrieve
```

请求示例：

```json
{
  "conversationId": "conv_001",
  "message": "设备运行时有异常响声",
  "topK": 5
}
```

作用：

- 对 `message` 生成向量。
- 在向量数据库中检索相似知识切片。
- 返回相关 chunk。

响应中的核心字段：

| 字段 | 说明 |
| --- | --- |
| `chunkId` | 知识切片 ID |
| `content` | 切片文本内容 |
| `score` | 相似度分数 |
| `source` | 来源 |
| `documentId` | 原始文档 ID |

### 4.2 查询待审批条目

```http
GET /api/rag/pending-records
```

作用：

- 从 SQLite 的 `pending_records` 表中读取所有待审批内容。
- 提供给管理员页面展示。

### 4.3 新增待审批条目

```http
POST /api/rag/pending-records
```

请求示例：

```json
{
  "dialogue": "本次检修中，设备运行时出现周期性异常响声，经检查发现轴承磨损，更换轴承后恢复正常。",
  "source": "backend"
}
```

作用：

- 把后端提交的对话总结写入 `pending_records`。
- 等待管理员审批。

### 4.4 审批通过

```http
POST /api/rag/pending-records/approve
```

请求示例：

```json
{
  "ids": [1, 2]
}
```

作用：

- 读取 `pending_records` 中指定 ID 的内容。
- 切片。
- 写入 `knowledge_chunks`。
- 写入向量数据库。
- 删除待审批记录。

### 4.5 审批不通过

```http
POST /api/rag/pending-records/reject
```

请求示例：

```json
{
  "ids": [3, 4]
}
```

作用：

- 删除 `pending_records` 中指定 ID 的记录。
- 不进入正式知识库。
- 不进入向量数据库。

## 5. 文件结构说明

```text
rag_service/
├── app.py                  # FastAPI HTTP 服务入口
├── service.py              # RAG 核心业务流程
├── db.py                   # SQLite 数据库操作
├── vector_store.py         # Chroma/本地向量库适配
├── embedding.py            # Embedding 抽象与 mock 实现
├── text_splitter.py        # 文本切片工具
├── schemas.py              # 请求和响应数据结构
├── config.py               # 路径、chunk 参数、向量库配置
├── ingest_pdf.py           # PDF 离线导入脚本
├── smoke_test.py           # 核心流程测试
├── requirements.txt        # 运行依赖
└── data/
    └── raw_pdfs/           # PDF 原始资料目录
```

## 6. 核心代码理解

### 6.1 `app.py`

`app.py` 是 HTTP 服务入口，定义了 5 个接口。

它的职责比较薄，只负责：

- 接收后端请求。
- 调用 `service.py` 中的业务函数。
- 把结果包装成统一响应。
- 把异常转换成 HTTP 错误。

真正的 RAG 逻辑不写在这里。

### 6.2 `service.py`

`service.py` 是最重要的文件，核心类是 `RagService`。

它负责把 SQLite、Embedding、向量库串起来。

主要方法：

| 方法 | 作用 |
| --- | --- |
| `retrieve` | 根据用户问题检索相关知识切片 |
| `list_pending_records` | 查询待审批内容 |
| `add_pending_record` | 新增待审批内容 |
| `approve_pending_records` | 审批通过并正式入库 |
| `reject_pending_records` | 审批不通过并删除 |
| `ingest_document` | 导入 PDF 抽取出的文档内容 |

可以把它理解为 RAG 模块的大脑。

### 6.3 `db.py`

`db.py` 负责 SQLite 表结构和数据操作。

启动服务或运行测试时，会自动创建两张表：

- `knowledge_chunks`
- `pending_records`

这里不负责向量检索，只负责保存原始文本和审批数据。

### 6.4 `vector_store.py`

`vector_store.py` 负责向量数据库。

它定义了统一接口：

- `upsert`
- `query`
- `delete`

当前支持两种实现：

- `ChromaVectorStore`：正式向量库实现。
- `LocalVectorStore`：本地 JSON fallback，方便没有 Chroma 时测试。

### 6.5 `embedding.py`

`embedding.py` 负责把文本转成向量。

当前默认是 `MockEmbeddingProvider`，特点是：

- 不依赖网络。
- 不需要 API Key。
- 结果稳定，适合开发测试。

后续如果要接云端 embedding，可以在 `CloudEmbeddingProvider` 里扩展 Qwen、OpenAI-compatible 或其他服务。

### 6.6 `ingest_pdf.py`

`ingest_pdf.py` 是离线 PDF 导入脚本。

它会：

1. 扫描 `data/raw_pdfs/`。
2. 用 `pypdf` 提取文本。
3. 调用 `RagService.ingest_document` 入库。

## 7. 如何运行

### 7.1 安装依赖

```bash
pip install -r rag_service/requirements.txt
```

### 7.2 启动 RAG HTTP 服务

```bash
uvicorn rag_service.app:app --reload --port 8001
```

启动后可访问：

```text
http://localhost:8001/health
```

### 7.3 运行核心流程测试

即使没有安装 FastAPI 和 Chroma，也可以先跑核心测试：

```bash
python -m rag_service.smoke_test
```

测试覆盖：

- 文档入库。
- 检索。
- 新增待审批条目。
- 审批通过。
- 审批不通过。
- 不存在 ID 的异常处理。

### 7.4 导入 PDF

将 PDF 放入：

```text
rag_service/data/raw_pdfs/
```

执行：

```bash
python -m rag_service.ingest_pdf
```

## 8. 配置项

可以通过环境变量调整配置。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `RAG_DATA_DIR` | `rag_service/data` | 数据目录 |
| `RAG_SQLITE_PATH` | `rag_service/data/rag.sqlite3` | SQLite 文件路径 |
| `RAG_CHROMA_PATH` | `rag_service/data/chroma` | Chroma 存储目录 |
| `RAG_VECTOR_BACKEND` | `auto` | 向量库后端，`auto`、`chroma` 或本地 fallback |
| `RAG_EMBEDDING_PROVIDER` | `mock` | embedding 提供方 |
| `RAG_EMBEDDING_DIMENSION` | `384` | mock embedding 维度 |
| `RAG_CHUNK_SIZE` | `500` | 文本切片大小 |
| `RAG_CHUNK_OVERLAP` | `80` | 相邻切片重叠长度 |

## 9. 推荐理解顺序

如果你要读这个模块，建议按下面顺序看：

1. 先看 `README.md`，理解整体数据流。
2. 再看 `schemas.py`，知道接口输入输出长什么样。
3. 再看 `app.py`，理解 5 个接口如何暴露。
4. 重点看 `service.py`，理解待审批、审批通过、检索的主逻辑。
5. 看 `db.py`，理解两张 SQLite 表。
6. 看 `vector_store.py` 和 `embedding.py`，理解向量检索怎么被抽象出来。
7. 最后看 `ingest_pdf.py`，理解 PDF 初始知识如何进入系统。

## 10. 一句话总结

这个 RAG 模块做的事情就是：

> 把可信的检修资料和审批通过的维修经验切成知识片段，保存原文，再生成向量索引；当用户提出故障问题时，用向量检索找出最相关的知识片段，交给后端和大模型生成最终检修建议。
