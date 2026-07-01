# RAG模块与后端模块交互接口文档

## 1. 文档说明

本文档用于约定后端模块与 RAG 模块之间的交互接口。结合《RAG模块接口.xlsx》的规划，接口分为三大模块，共10个接口，并全面支持多模态信息传递：

- **核心检索**：向量检索
- **对话存储**：获取列表、获取详情、追加/新建、删除对话
- **审核处理**：新增待审、待审列表、待审详情、拒绝(删除)、通过(入库)

## 2. 通用约定

### 2.1 请求与文件传递机制

**所有的请求与响应均统一使用 `application/json` 格式传输数据。** 

**关于多模态文件传递的特别说明：**
前端与后端之间可以采用 `multipart/form-data` 上传文件，但在后端与 RAG 模块（即服务器端与服务器端之间）交互时，为了避免大文件的反复编解码与网络传输开销，**禁止使用 Form-Data 传输二进制流**。
后端需先将前端上传的文件落盘（或上传至统一的 OSS 对象存储），然后在调用 RAG 模块的 JSON 接口时，通过 `files` 数组传递文件的访问 URL 或在共享存储系统中的标识路径。

### 2.2 统一响应格式

RAG 模块返回给后端的数据统一采用如下结构：

```json
{
  "success": true,
  "message": "操作结果说明",
  "data": {}
}
```

字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| success | boolean | 表示本次请求是否处理成功 |
| message | string | 返回结果说明 |
| data | object | 具体业务数据 |

---

## 3. 核心检索模块

### 3.1 向量检索
后端将用户的一段输入内容及多模态文件发送给 RAG 模块，RAG 模块召回相似的 Chunk（文本/多模态）。

- **请求方式**: `POST /internal/rag/retrieve`
- **Content-Type**: `application/json`
- **请求 Body**:
  ```json
  {
    "userId": "u_001",
    "message": "当前用户的输入文本",
    "topK": 5,
    "files": [
      {
        "fileName": "example.png",
        "fileUrl": "http://backend-module:8000/uploads/example.png",
        "fileType": "image/png"
      }
    ]
  }
  ```
  *(注：`userId`, `topK`, `files` 均为可选字段)*

- **响应示例**:
  ```json
  {
    "success": true,
    "data": {
      "chunks": [
        {
          "chunkId": "chunk_001",
          "content": "检索片段内容",
          "score": 0.92,
          "source": "来源文档",
          "files": [
            {
              "fileName": "ref.png", 
              "fileUrl": "http://rag-module:8001/uploads/ref.png", 
              "fileType": "image/png"
            }
          ]
        }
      ]
    }
  }
  ```

---

## 4. 对话存储模块

### 4.1 获取对话列表
返回用户的历史对话概览列表。

- **请求方式**: `GET /internal/rag/conversations`
- **Query 参数**: 
  - `userId` (string, 必填): 用户标识
- **响应示例**:
  ```json
  {
    "success": true,
    "data": {
      "conversations": [
        {"id": "conv_1", "summary": "历史话题", "updatedAt": "2026-06-30T10:00:00"}
      ]
    }
  }
  ```

### 4.2 获取对话详情
返回某次对话的详细多轮聊天记录，包含多模态文件 URL。

- **请求方式**: `GET /internal/rag/conversations/{sessionId}`
- **Query 参数**:
  - `userId` (string, 必填): 用户标识
- **响应示例**:
  ```json
  {
    "success": true,
    "data": {
      "messages": [
        {
          "role": "user", 
          "content": "请分析图片", 
          "timestamp": "2026-06-30T10:00:00",
          "files": [{"fileName": "img.png", "fileUrl": "...", "fileType": "image/png"}]
        }
      ]
    }
  }
  ```

### 4.3 追加/新建对话
如果对话 ID 不存在则创建，如果存在则追加对话记录并更新 summary。

- **请求方式**: `POST /internal/rag/conversations`
- **Content-Type**: `application/json`
- **请求 Body**:
  ```json
  {
    "id": "conv_1",
    "userId": "u_001",
    "summary": "需要更新的对话概要",
    "messages": [
      {
        "role": "user",
        "content": "文本内容",
        "files": [
          {
            "fileName": "test.pdf",
            "fileUrl": "...",
            "fileType": "application/pdf"
          }
        ]
      }
    ]
  }
  ```
  *(注：`id` 可选，为空则表示新建对话)*

- **响应示例**:
  ```json
  {
    "success": true,
    "data": { "id": "conv_1" }
  }
  ```

### 4.4 删除会话
硬删除或软删除数据库记录。

- **请求方式**: `DELETE /internal/rag/conversations/{id}`
- **Query 参数**:
  - `userId` (string, 必填): 用户标识
- **响应示例**:
  ```json
  { "success": true, "message": "删除成功" }
  ```

---

## 5. 审核处理模块

### 5.1 新增待审
将用户提交的多轮对话（包含文字与多模态资源 URL）存入审核表。

- **请求方式**: `POST /internal/rag/pending-records`
- **Content-Type**: `application/json`
- **请求 Body**:
  ```json
  {
    "summary": "待审对话摘要",
    "sourceUserId": "u_001",
    "dialogue": [
      {
        "role": "user",
        "content": "这是什么？",
        "files": [{"fileUrl": "..."}]
      }
    ]
  }
  ```
- **响应示例**:
  ```json
  { "success": true, "data": { "id": 12 } }
  ```

### 5.2 待审列表
返回审核表概要信息（支持分页）。

- **请求方式**: `GET /internal/rag/pending-records`
- **Query 参数**:
  - `page` (number, 默认1)
  - `size` (number, 默认10)
- **响应示例**:
  ```json
  {
    "success": true,
    "data": {
      "records": [{"id": 1, "summary": "...", "status": "pending"}]
    }
  }
  ```

### 5.3 待审详情
返回具体待审核的对话原文，包含相关的多模态文件 URL。

- **请求方式**: `GET /internal/rag/pending-records/{id}`
- **响应示例**:
  ```json
  {
    "success": true,
    "data": {
      "id": 1,
      "dialogue": [
        {"role": "user", "content": "问题...", "files": [{"fileUrl": "..."}]}
      ]
    }
  }
  ```

### 5.4 拒绝(删除)
将其从审核表中丢弃。

- **请求方式**: `DELETE /internal/rag/pending-records/{id}`
- **响应示例**:
  ```json
  { "success": true, "message": "丢弃成功" }
  ```

### 5.5 通过(入库)
RAG 自动将该记录切片(Chunking)、向量化并存入核心检索数据库，然后从审核表删除。

- **请求方式**: `POST /internal/rag/pending-records/{id}/approve`
- **Content-Type**: `application/json`
- **响应示例**:
  ```json
  { "success": true, "message": "入库成功" }
  ```

---

## 6. 接口汇总

| 模块 | 功能 | 请求方式 | 接口路径 | 支持多模态 |
| --- | --- | --- | --- | --- |
| 核心检索 | 向量检索 | POST | `/internal/rag/retrieve` | ✅ (传 URL) |
| 对话存储 | 获取列表 | GET | `/internal/rag/conversations` | ❌ |
| 对话存储 | 获取详情 | GET | `/internal/rag/conversations/{id}` | ✅ (传 URL) |
| 对话存储 | 追加/新建 | POST | `/internal/rag/conversations` | ✅ (传 URL) |
| 对话存储 | 删除对话 | DELETE | `/internal/rag/conversations/{id}` | ❌ |
| 审核处理 | 新增待审 | POST | `/internal/rag/pending-records` | ✅ (传 URL) |
| 审核处理 | 待审列表 | GET | `/internal/rag/pending-records` | ❌ |
| 审核处理 | 待审详情 | GET | `/internal/rag/pending-records/{id}` | ✅ (传 URL) |
| 审核处理 | 拒绝(删除) | DELETE | `/internal/rag/pending-records/{id}` | ❌ |
| 审核处理 | 通过(入库) | POST | `/internal/rag/pending-records/{id}/approve` | ❌ |
