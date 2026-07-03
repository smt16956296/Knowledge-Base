---
title: bf-qt-cow-multithread-double-free-crash
tags: [cpp, qt, crash, solved, bf, implicit-sharing, race-condition, heap-corruption, double-free]
date: 2026-07-02
---

## 问题现象

> [!bug] 现象描述
> `best_fit_server.exe` 在 4 个机器人并发执行自动引导时随机崩溃，运行 30 分钟 ~ 2 小时后稳定复现。两台工控机均能复现。关闭客户端（消除 RPC 请求）后仍然崩溃——说明与客户端请求无关，是自动引导内部问题。

**5 次崩溃汇总**：

| # | Dump | 异常码 | 崩溃位置 | 现象 |
|---|------|--------|----------|------|
| 1 | `213613684` | `c0000005` | `best_fit_server!TypeConverter<json::Value, unsigned int>::convert` | QVector<Hotspot3DInfo> d-pointer 指向已释放内存（日志已复用） |
| 2 | `115738596` | `c0000005` | `best_fit_gen!QVector<BussFlowConfig>::begin()` | this 指针为垃圾值 `0x4071...` |
| 3 | `procdump_1701 minidump` | `c0000374` | `best_fit_gen!_Atomic_fetch_sub_4` | SharedPtr 引用计数操作的堆损坏 |
| 4 | `175120 full` | `c0000374` | `best_fit_gen!QVector<PartPictureConfig>::~QVector` → `free` | 在 `onGuideStop` 清理缓存时 free 已释放的 QVector → double-free |
| 5 | `110835` (修错方向后) | `c0000374` | `best_fit_gen!QVector<PartPictureConfig>::detach` → `freeData` | `getIndex` 中 `auto&` 触发 detach → 秒崩 |

## 排查过程

### 第 1 次崩溃 → 方向一：RPC 序列化

第 1 个 Dump 显示崩溃在 RPC 序列化 `getBussflowPointInfoList` 响应中的 `QVector<Hotspot3DInfo>`。初步判断是序列化路径的数据损坏。

**调用栈**：
```
_onCommonRpcServerMethod_f → serializeForTuple → MeasurePointConfig → TemplateInfo
  → Template3DParam → QVector<Hotspot3DInfo> → Hotspot3DInfo[0] → CRASH
```

Dump 中 `Hotspot3DInfo[0]` 的指针是 `0x7c3332e1860618ea`（垃圾），而 QVector 本身地址有效，但 d-pointer 指向的地址 `0x000001ac65d3e7b0` 内容是日志文本——证明是 use-after-free，且日志系统复用了该内存。

**错误假设**：推测是 Qt COW 跨线程共享导致的 UAF，提出"锁内深拷贝"修复方案。

### 第 2 次崩溃 → 方向二：`bussFlowPtr` 悬空指针

关掉客户端后仍然崩在 `captureStartProcess` → `genPointFeatureData` 中。`QVector<BussFlowConfig>::begin()` 的 `this`（rcx）是垃圾值 `0x407191c419888ae8`（看起来是 double 浮点数覆盖了指针）。

**根因定位**：`GuideCacheData::bussFlowPtr` 是裸指针，指向 `m_data.partConfig.bussFlows`（QVector）内部元素。非 const `auto&` 循环触发 QVector detach → 数组重分配 → 旧元素析构 → `bussFlowPtr` 悬空。

**修复**：`bussFlowPtr` → `bussFlowIndex`（下标索引），`auto&` 循环 → `const auto&`。文件：
- `auto_guide_flow.h:37`：`BussFlowConfig* bussFlowPtr` → `int32_t bussFlowIndex`
- `auto_guide_flow.cpp`：约 23 处 `*m_data.bussFlowPtr` / `m_data.bussFlowPtr->` → `at(index)` 访问

→ **第 2 次崩溃消除，但第 4 次仍崩** — 修对了但不是唯一根因。

### 第 4 次崩溃 → 方向三：析构 double-free

在 `onGuideStop` → `m_data = GuideCacheData()` 清理缓存时，`~BussFlowConfig()` → `~QVector<PartPictureConfig>()` → `free(0x2a3faaab3d0)` 触发堆损坏。

`!heap -p -a 0x2a3faaab3d0` 输出：
```
HEAP_ENTRY: 000002a3faaab3d0 —— state: (free)
```

**结论**：**double-free** —— 该内存已被释放过一次。QVector 的 d-pointer 被其他线程的 detach 释放后，本线程清理时又 free 一次。

### 第 5 次崩溃 → 秒崩暴露真正根因

尝试了"在 `getPartConfigByPartNo` 中 `detach()` 返回数据"的修复方案。部署后 **42 秒即崩溃**——说明该改动反而让问题恶化。

新 Dump 显示崩溃在 `PartMgr::getIndex` → `QVector<PartPictureConfig>::detach()` → `freeData` → `deallocate` → 堆损坏。

检查 `getIndex` 代码后发现：**baseline_2.3.x（2.3.5.release.267）的 `getIndex` 使用 `auto&` （非 const）遍历 `m_parts`**，而 `emerg_2.3.10` 已经是 `const auto&`。

```cpp
// baseline_2.3.x  — BUG
for (auto& eachPart : m_parts.parts)
    for (auto& eachBussflow : eachPart.bussFlows)
        for (auto& eachPic : eachBussflow.pictures)
            for (auto& eachPoint : eachPic.points)
                for (auto& eachTempl : eachPoint.templs)
                    for (auto& eachHotspot : eachTempl.paramPcd.templ3d.hotspots)

// emerg_2.3.10  — 已修复
for (const auto& eachPart : m_parts.parts)
    for (const auto& eachBussflow : eachPart.bussFlows)
        // ... 全部 const
```

## 根因分析

> [!danger] 根因
> `PartMgr::getIndex()` 使用非 const 的 `auto&` 遍历 `m_parts` 数据，当某个 QVector 被其他线程浅拷贝共享后（refcount > 1），非 const `begin()` 触发 Qt COW `detach()`，释放旧内存。但其他线程的浅拷贝仍指向该内存 → **最终 double-free**，表现为访问违例或堆损坏。

### 完整触发链

```
1. 多个自动引导线程通过 getPartConfigByPartNo 获得 m_parts 的浅拷贝
   → QVector d-pointer 的引用计数 > 1

2. 任意线程调用 getIndex（例如 getPictureInfo → getIndex）
   → auto& 循环触发 begin() → detach()
   → refcount 减 1 → 如果归零 → free(old data)

3. 其他线程的浅拷贝仍持有已释放的 d-pointer
   → 后续访问（读、析构、序列化）时 → 访问违例或 double-free

4. 几个细节让问题难以定位：
   - getIndex 被频繁调用（几乎每个 handler 都调用）
   - 崩溃点不在 detach 处，而在后续访问已释放内存时（延迟暴露）
   - 崩溃形式多样（访问违例、堆损坏、double-free 取决于内存是否被复用）
```

### 为什么 baseline 没崩在 emerg_2.3.10

`emerg_2.3.10` 的 `getIndex` 已在之前的开发中修复为 `const auto&`（所有 6 层循环），所以不会触发 detach。从 `emerg_2.3.10` 切回 `baseline_2.3.x` 测试时，该修复未同步到 baseline 分支。

## 解决方案

> [!success] 修复方式
> 遍历容器默认使用 `const auto&`，从根源消除 Qt COW 跨线程 detach 导致的 double-free。

**三处改动，核心是给遍历 `m_parts` 的 `auto&` 循环加 `const`：**

1. **`bussFlowPtr` → 下标索引**（`auto_guide_flow.h/cpp`）
   - 修复 dangling pointer → 消除第 2 次崩溃路径

2. **`getIndex` 6 层 `auto&` → `const auto&`**（`part_mgr.cpp`）
   - 修复 COW detach → 消除第 1、3、4、5 次崩溃根因

3. **`getPart` / `getPartList` `auto&` → `const auto&`**（`part_mgr.cpp`）
   - 同类型修复，预防性处理

```cpp
// 修复前（baseline_2.3.x）
for (auto& eachPart : m_parts.parts)            // 触发 detach!
{
    for (auto& eachBussflow : eachPart.bussFlows)  // 触发 detach!
    {
        for (auto& eachPic : eachBussflow.pictures) // 触发 detach!
        {
            // ... 6 层全部非 const
        }
    }
}

// 修复后
for (const auto& eachPart : m_parts.parts)        // const → 不触发 detach
{
    for (const auto& eachBussflow : eachPart.bussFlows)
    {
        for (const auto& eachPic : eachBussflow.pictures)
        {
            // ... 全部 const
        }
    }
}
```

**注意**：`loadPartFile()` 和 `loadZeroFile()` 中的 `auto&` 保持不变——它们有真正的写操作且在初始化阶段串行执行，无并发问题。

## 教训/预防

> [!tip] 如何避免再次踩坑
> Qt 隐式共享（COW）场景下，非 const 容器遍历会触发 detach 导致多线程内存竞争——`const auto&` 应作为编码基线。

1. **`const auto&` 默认原则**：遍历容器时，如果不需要修改元素，始终使用 `const auto&`。不只为性能（避免 detach 开销），更为了避免 Qt COW 多线程下的致命 bug。

2. **跨线程共享的数据必须是深拷贝或 const 访问**：Qt 隐式共享（COW）在多线程场景下是危险的。数据通过 `ReadLocker` 传出后，持有方应确保只通过 const 路径访问。==任何非 const 操作（包括 `begin()`、`operator[]`）都可能触发 detach 并释放共享内存。==

3. **同类问题定位技巧**：Dump 中如果出现 QVector/QString 的 `detach()` → `freeData()` → `deallocate()` 路径，且 free 的地址标记为 `(free)`（double-free），极大概率是 COW 跨线程问题。检查所有 `auto&` 循环并确认是否有并发访问。

4. **跨分支同步修复**：`emerg_2.3.10` 已修复但 `baseline_2.3.x` 未同步。建议在 SVN 提交时标注关联的 bug ID，方便追踪跨分支遗漏。

### 相关原理

- [[qt-implicit-sharing-cow]] — Qt 隐式共享 COW 机制详解
- [[heap-corruption-c0000374]] — 堆损坏（c0000374）诊断方法
- `isv::memory::SharedPtr` 使用原子引用计数（`sp_counted_base` → `InterlockedIncrement/Decrement`），线程安全

### 关联笔记

- [[cross-thread-image-race-serialization-crash]] — 同类：跨线程图片数据竞争导致序列化崩溃
- [[rivian-promise-double-setvalue-crash]] — 同类：double-setvalue 导致的堆损坏
