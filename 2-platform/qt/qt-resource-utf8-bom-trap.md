---
title: Qt 资源文件 UTF-8 BOM 导致 JSON 解析失败
date: 2026-05-09
tags: [qt, encoding, utf8, bom, json, debugging]
category: 2-platform/qt
---

## 问题背景

BF 项目源码从 GBK 批量转为 UTF-8 后，客户端首次启动时 `d3p_renderer_init` 失败，进程退出。

排查链：`d3p_renderer_init` 失败 → d3p 配置为空 → 默认配置回填失败 → `default_config.json` 解析失败 → **UTF-8 BOM 导致 JSON 首字节非法**。

## 根因

Qt 资源文件 `default_config.json`（.qrc 内嵌、编译进二进制）在编码转换时被加上了 UTF-8 BOM（`EF BB BF`）。`QFile::readAll()` 不会自动去除 BOM，三个字节成为 JSON 数据的前缀。JSON 解析器看到首字节 `0xEF` → 非法 → 解析失败 → 配置回填空 → 三维渲染初始化失败。

## 排查思路

1. **从现象反推数据流**：`d3p_renderer_init failed` 只是终点，往上追溯 d3p 配置从哪来、何时写入。
2. **隔离变量**：唯一变量是 GBK→UTF-8 转换，已确认转换前正常、转换后必现。
3. **验证中间产物**：`readJson()` 返回值 → `defaultConfig` 是否为空 → 写入后的 `config.json` 内容。
4. **考虑编码转换副作用**：不仅 .cpp/.h 受影响，资源文件、配置文件模板等任何文本文件都可能被加 BOM。

## 修复方案

### 方案 A（推荐）：从源文件去除 BOM

**最简单直接的方案**——将 `default_config.json` 另存为无 BOM 的 UTF-8，与其他 JSON 文件保持一致。大多数编辑器（VS Code、Notepad++）都支持"以 UTF-8 无 BOM 保存"。此方案无需改一行代码。

### 方案 B（兜底）：代码层跳过 BOM

增强代码鲁棒性，即使文件带 BOM 也能正常解析：

```cpp
// 1. readJson() 中跳过 BOM（核心修复）
if (data.size() >= 3
    && static_cast<unsigned char>(data[0]) == 0xEF
    && static_cast<unsigned char>(data[1]) == 0xBB
    && static_cast<unsigned char>(data[2]) == 0xBF)
{
    data = data.mid(3);
}

// 2. 回填判断加固：不仅检查 getConfig 成功，还要值是非空对象
const bool d3pOk = (retD3p == MANAGER_ERROR_NO && d3p.isObject() && !d3p.empty());

// 3. 防御性路径构造：显式 fromUtf8
readJson(QString::fromUtf8(_DEFAULT_CONFIG_PATH_), defaultConfig);

// 4. readJson 失败时返回错误，不再静默吞掉
if (!readJson(...)) {
    printf("read default config failed\n");
    return Ret(ERROR_GENERAL, ...);
}
```

## 关键知识点

### 1. BOM 特征字节

| 编码 | BOM |
|------|-----|
| UTF-8 | `EF BB BF` |
| UTF-16 LE | `FF FE` |
| UTF-16 BE | `FE FF` |

### 2. Qt 中 BOM 的行为

- `QFile::readAll()` **不自动去除 BOM**，返回原始字节。
- `QTextStream` 以 `QIODevice::Text` 模式打开时**可能**跳过 BOM，但 Qt 文档未明确保证，不可依赖。
- `QString::fromUtf8()` 要求传入不含 BOM 的纯 UTF-8 数据，带 BOM 会产生乱码或断言失败。
- `QString(const char*)` 和 `QString::fromUtf8(const char*)` 对纯 ASCII 字符串行为相同。但对非 ASCII 路径，`fromUtf8` 是正确的防御性写法。

### 3. 编码转换项目的检查清单

GBK→UTF-8 批量转换后需排查：

- [ ] 资源文件（.qrc 中的 .json / .qss / .xml）是否有 BOM
- [ ] 配置文件模板（.json / .ini / .xml）是否有 BOM
- [ ] 第三方库的配置/数据文件是否有 BOM
- [ ] 构建脚本中的编码假设是否仍然成立
- [ ] `QString::fromLocal8Bit()` 调用点的语义是否仍然正确

### 4. JSON 解析的防御性编码

```cpp
// 通用模式：任何从文件读取 JSON 前先处理 BOM
QByteArray readJsonFile(const QString& path) {
    QFile f(path);
    f.open(QIODevice::ReadOnly);
    QByteArray data = f.readAll();
    if (data.startsWith("\xEF\xBB\xBF"))
        data.remove(0, 3);
    return data;
}
```

## 关联

- BF Bug: BUG2026050700324
- 代码: `applications/best_fit_client/src/modules/config/config_mgr.cpp`
- 资源: `applications/best_fit_client/src/resources/best_fit_client/default_config.json`
