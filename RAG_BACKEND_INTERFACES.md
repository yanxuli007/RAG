# RAG模块与后端模块交互接口文档

## 1. 文档说明

本文档用于约定后端模块与 RAG 模块之间的交互接口，主要覆盖以下五类功能：

1. 后端发送对话内容，RAG 返回检索到的 chunk。
2. 后端请求获取当前原始数据库中的“未审核表格”数据。
3. 后端发送一段对话，加入原始数据库“未审核表格”。
4. 后端请求审批通过选中的“未审核表格”条目。
5. 后端请求审批不通过选中的“未审核表格”条目，并丢弃对应数据。

## 2. 通用约定

### 2.1 请求格式

所有 POST 请求均使用 JSON 格式传输数据：

```http
Content-Type: application/json
```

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

## 3. 接口一：后端发送对话，RAG 返回检索到的 chunk

### 3.1 接口说明

后端将用户的一段对话内容发送给 RAG 模块，RAG 模块根据该内容进行向量检索或关键词检索，并返回相关的文本 chunk。

### 3.2 请求方式

```http
POST /api/rag/retrieve
```

### 3.3 请求参数

```json
{
  "conversationId": "conv_001",
  "message": "用户本轮输入内容",
  "topK": 5
}
```

字段说明：

| 字段 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| conversationId | string | 否 | 当前对话 ID，用于关联上下文 |
| message | string | 是 | 后端发送给 RAG 的用户对话内容 |
| topK | number | 否 | 希望返回的 chunk 数量，默认可由 RAG 模块自行决定 |

### 3.4 响应示例

```json
{
  "success": true,
  "message": "检索成功",
  "data": {
    "chunks": [
      {
        "chunkId": "chunk_001",
        "content": "检索到的文本片段内容",
        "score": 0.92,
        "source": "文档来源或数据库来源"
      }
    ]
  }
}
```

响应字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| chunks | array | RAG 检索到的文本片段列表 |
| chunkId | string | chunk 的唯一标识 |
| content | string | chunk 的具体文本内容 |
| score | number | 当前 chunk 与用户输入的相关度分数 |
| source | string | chunk 来源 |

## 4. 接口二：后端获取当前原始数据库“未审核表格”

### 4.1 接口说明

后端请求 RAG 模块返回当前原始数据库中所有处于“未审核”状态的数据，用于在前端或后台管理页面展示。

### 4.2 请求方式

```http
GET /api/rag/pending-records
```

### 4.3 请求参数

无。

### 4.4 响应示例

```json
{
  "success": true,
  "message": "获取未审核数据成功",
  "data": {
    "records": [
      {
        "id": 1,
        "dialogue": "待审核的一段对话内容",
        "createdAt": "2026-06-29 10:00:00",
        "status": "pending"
      }
    ]
  }
}
```

响应字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| records | array | 未审核表格数据列表 |
| id | number | 未审核条目的唯一 ID |
| dialogue | string | 待审核的对话内容 |
| createdAt | string | 该条数据加入未审核表格的时间 |
| status | string | 当前审核状态，未审核时为 pending |

## 5. 接口三：后端发送一段对话，加入原始数据库“未审核表格”

### 5.1 接口说明

后端将一段对话发送给 RAG 模块，RAG 模块将该对话写入原始数据库中的“未审核表格”，等待人工或后续流程审批。

### 5.2 请求方式

```http
POST /api/rag/pending-records
```

### 5.3 请求参数

```json
{
  "dialogue": "需要加入未审核表格的一段对话内容",
  "source": "backend"
}
```

字段说明：

| 字段 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| dialogue | string | 是 | 需要加入未审核表格的对话内容 |
| source | string | 否 | 数据来源，例如 backend |

### 5.4 响应示例

```json
{
  "success": true,
  "message": "加入未审核表格成功",
  "data": {
    "id": 12
  }
}
```

响应字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | number | 新加入未审核表格的数据 ID |

## 6. 接口四：后端审批通过选中的“未审核表格”条目

### 6.1 接口说明

后端将选中的未审核条目 ID 发送给 RAG 模块，RAG 模块将这些条目标记为审批通过，并将其正式加入可用于检索的原始数据库或知识库。

### 6.2 请求方式

```http
POST /api/rag/pending-records/approve
```

### 6.3 请求参数

```json
{
  "ids": [1, 2, 3]
}
```

字段说明：

| 字段 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| ids | array | 是 | 需要审批通过的未审核条目 ID 列表 |

### 6.4 响应示例

```json
{
  "success": true,
  "message": "审批通过成功",
  "data": {
    "approvedIds": [1, 2, 3]
  }
}
```

响应字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| approvedIds | array | 已成功审批通过的条目 ID 列表 |

## 7. 接口五：后端审批不通过选中的“未审核表格”条目

### 7.1 接口说明

后端将选中的未审核条目 ID 发送给 RAG 模块，RAG 模块将这些条目标记为审批不通过，并从“未审核表格”中丢弃或移除。

### 7.2 请求方式

```http
POST /api/rag/pending-records/reject
```

### 7.3 请求参数

```json
{
  "ids": [4, 5]
}
```

字段说明：

| 字段 | 类型 | 是否必填 | 说明 |
| --- | --- | --- | --- |
| ids | array | 是 | 需要审批不通过并丢弃的未审核条目 ID 列表 |

### 7.4 响应示例

```json
{
  "success": true,
  "message": "丢弃成功",
  "data": {
    "rejectedIds": [4, 5]
  }
}
```

响应字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| rejectedIds | array | 已成功丢弃的条目 ID 列表 |

## 8. 接口汇总

| 序号 | 功能 | 请求方式 | 接口路径 |
| --- | --- | --- | --- |
| 1 | 对话检索 chunk | POST | /api/rag/retrieve |
| 2 | 获取未审核表格 | GET | /api/rag/pending-records |
| 3 | 新增未审核对话 | POST | /api/rag/pending-records |
| 4 | 审批通过未审核条目 | POST | /api/rag/pending-records/approve |
| 5 | 审批不通过并丢弃条目 | POST | /api/rag/pending-records/reject |

