---
title: kb-rag-setup
tags: [kb, rag, setup, documentation]
date: 2026-07-02
---

## 概念/定义

> [!tip] 核心思路
> 知识库 RAG（Retrieval-Augmented Generation）系统，基于 ChromaDB + `bge-small-zh-v1.5` 中文 embedding 模型，为知识库笔记提供语义搜索能力。

## 目录结构

```
kb-rag/
├── chroma_db/          ← 向量数据库（由 rag-index.py 自动生成）
├── embed.py            ← 中文 embedding 模型封装
├── rag-index.py        ← 索引构建脚本
├── rag-query.py        ← 查询脚本
└── requirements.txt    ← Python 依赖
```

## 环境要求

- Python 3.12+
- 安装依赖：`pip install -r requirements.txt`

## 首次部署

> [!warning] 模型缓存位置
> embedding 模型文件下载后缓存到：
> `%TEMP%\fastembed_cache\models--Qdrant--bge-small-zh-v1.5\`
> **不要手动清除此目录！** 删除后需要重新下载。

### 网络环境

由于 HuggingFace 在国内访问不稳定，需要使用镜像站 `hf-mirror.com`：

```batch
set HF_ENDPOINT=https://hf-mirror.com
set NO_PROXY=*
py -3 kb-rag/rag-index.py
```

> [!tip] 环境变量
> - `HF_ENDPOINT=https://hf-mirror.com` — 使用 HuggingFace 镜像
> - `NO_PROXY=*` — 绕过系统代理（某些工厂网络代理会干扰 SSL 连接）

### 首次运行

首次运行会自动下载约 80MB 的 ONNX 模型文件。需要联网，约 1-2 分钟。

## 日常使用

### 重建索引

添加新笔记后，重建索引：

```batch
set HF_ENDPOINT=https://hf-mirror.com
set NO_PROXY=*
py -3 kb-rag/rag-index.py --rebuild
```

> [!tip] `--rebuild` 标志
> 不指定 `--rebuild` 会增量添加新笔记；指定则会先清空现有索引再全量重建。新增笔记时**建议用 `--rebuild`**，确保 chunk 分配最优。

### 查询

```batch
set HF_ENDPOINT=https://hf-mirror.com
set NO_PROXY=*
py -3 kb-rag/rag-query.py "查询内容" --paths-only
```

- `--paths-only` — 只返回文件路径
- 不加 `--paths-only` — 返回完整片段

## 注意事项

> [!danger] 严禁删除模型缓存
> `%TEMP%\fastembed_cache\models--Qdrant--bge-small-zh-v1.5\` 下的 ONNX 模型文件是运行 RAG 的基础。删除后重建需要重新下载 ~80MB 文件，在 HuggingFace 访问受限的环境下极为困难。**任何时候都不要手动清除此目录。**

## 参考资料

- [[kb-link-suggester]] — 基于 RAG 的链接推荐 skill
- [[kb-manager]] — 知识库管理 skill
