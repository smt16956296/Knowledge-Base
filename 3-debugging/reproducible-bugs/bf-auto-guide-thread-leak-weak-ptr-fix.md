---
title: BF 自动引导切手动线程泄漏 — weak_ptr 修复
tags: [cpp, debug, solved, thread-leak, shared-ptr, auto-guide]
date: 2026-07-29
---

## 问题现象

> [!bug] 自动引导模式下每切换一次自动→手动→自动，进程增长约 15 个线程
> 长时间运行后进程膨胀到 900+ 线程，累计虚拟内存 37.8 GB，最终因 `std::future_error` 未捕获导致 `abort()` 崩溃。

关联现场分析：[[rivian-promise-double-setvalue-crash|Rivian 服务端崩溃分析]]（根本原因是同一个线程泄漏问题经过 30 天积累后触发的连锁崩溃）。

![[attachments/rivian-thread-count-946.png|崩溃时 946 线程，~850 阻塞在 OpenMP 屏障]]

## 排查过程

### 1. 线程分组规律

从 full dump 的 `!runaway` 输出发现，线程按每批 10~20 个、间隔 1~30 分钟均匀递增创建，**30 天从未衰减**。每批新线程都阻塞在 `vcomp140!PartialBarrierN::Block`。

→ 初步指向 **OpenMP 线程池泄漏**。但修复 OpenMP 配置后，线程增长并未完全停止。

### 2. 缩小范围：服务端模块切换测试

一开始怀疑是算法的线程释放有问题，屏蔽算法后验证发现服务端 `AutoGuideFlow` 中的线程仍然无法正常释放，于是修正排查方向：==AutoGuideFlow 的 m_worker 线程阻塞了 OpenMP 并行屏障==。

在本地环境复现：**每切一次自动→手动，增长 15 个线程**。这些线程不阻塞在 OpenMP 屏障，而是 `zyxlib::Thread` 的 worker 线程。

→ 锁定到 `AutoGuideHandler` 的自动引导模块。

### 3. 代码分析：`postTask` lambda 的 shared_ptr 捕获

`AutoGuideHandler` 中所有机器人信号处理函数都采用相同模式：通过 `postTask` 将信号处理派发到 `AutoGuideFlow` 的专用 worker 线程。

```cpp
// 修复前：shared_ptr 按值捕获
auto flow = m_flows[robotId];                          // 获取 shared_ptr
flow->postTask([flow, robotId, signal]() {              // lambda 按值捕获 shared_ptr
    flow->onPartReady(robotId, signal);
});
```

生命周期链条：
1. `m_flows` map 持有 `shared_ptr<AutoGuideFlow>` → refcount = 1
2. `postTask` 将 lambda 加入 worker 队列 → lambda 也持有 shared_ptr → refcount = 2
3. `switchToManual()` → `m_flows.clear()` → refcount 降到 1
4. worker 队列中的 lambda **仍然持有 shared_ptr** → refcount 永不归零
5. `~AutoGuideFlow()`（含 `m_worker->join()`）**永远不执行**
6. 线程永远活着

## 根因分析

> [!danger] 根因
> `postTask` lambda 按值捕获了 `shared_ptr<AutoGuideFlow>`，导致 worker 队列中 pending task 成为 flow 的额外引用，`switchToManual()` 无法将 refcount 降到 0，析构/join 永不触发。

==本质是 shared_ptr 在 lambda 中的引用泄漏==，属于 C++ 中常见的 `shared_ptr capture` anti-pattern。

详细原理参见 [[shared-ptr-lambda-capture-lifecycle|shared_ptr lambda 捕获生命周期陷阱]]。

## 解决方案

> [!success] 修复方式
> 将所有 `postTask` 的 lambda 捕获从 `shared_ptr` 改为 `weak_ptr + lock`，从根源消除 lambda 对 flow 的额外引用计数。

### 改了什么

**1. 类型替换** — `auto_guide_flow.h`

```cpp
// 改前
using AutoGuideFlowSPtr = QSharedPointer<AutoGuideFlow>;
// 改后
using AutoGuideFlowSPtr = std::shared_ptr<AutoGuideFlow>;
```

`QSharedPointer` 不支持标准的 `std::weak_ptr`，切换到 `std::shared_ptr` 以使用 weak_ptr。

**2. 所有 postTask 调用点** — `auto_guide_handler.cpp`（11 处）

```cpp
// 改前
auto flow = m_flows[robotId];
flow->postTask([flow, robotId, signal]() {
    flow->onPartReady(robotId, signal);
});

// 改后
std::weak_ptr<AutoGuideFlow> weakFlow = flow;
flow->postTask([weakFlow, robotId, signal]() {
    auto sp = weakFlow.lock();
    if (sp) {
        sp->onPartReady(robotId, signal);
    }
});
```

**3. `autoZeroProcess` 兼容调整**

```cpp
// 改前
m_zeroFlow.clear();
// 改后
m_zeroFlow.reset();   // QSharedPointer::clear() → std::shared_ptr::reset()
```

### 改动范围

| 位置 | 函数 | postTask 数 |
|------|------|:---:|
| auto 分支 | `onPartReady` / `onCaptureStart` / `onMeasureStop` / `onGuideStop` | 4 |
| manual 分支 | `onPartReady` / `onCaptureStart` / `onMeasureStop` / `onGuideStop` | 4 |
| 其他 | `onElecShim` / `onSendVin` / `onReset` / `onSpecialSignal` | 4 |
| 总计 | 8 个通知处理函数 | **11 处** |

### 第二轮问题：析构 join() 自调用崩溃

weak_ptr 修复上线后，切手动时发生了新的崩溃。从 full dump 分析（`.ecxr`）得到崩溃链：

```
Thread::join+0x57
  → std::_Throw_Cpp_error            ← std::system_error
    → _CxxThrowException → terminate() → abort()
```

**根因：`join()` 在 worker 线程自身调用时抛 `std::system_error`（`resource_deadlock_would_occur`）。**

worker 线程正在执行某个 task（如 `onPartReady`），该 task 通过 `METHOD_HANDLE_INVOKE` 回调链触发了 `setSystemMode(MANUAL)` → `switchToManual()` → `m_flows.clear()` → `~AutoGuideFlow()` → `m_worker->join()`。`join()` 发现自己要 join 的正是当前线程 → 异常 → abort。

这在 weak_ptr 修复之前从未暴露，因为泄漏导致析构从来不执行。

### 最终修复：exit() + stopWorker()

```cpp
void AutoGuideFlow::stopWorker()
{
    for (auto& connection : m_connections)
        connection.disconnect();
    m_connections.clear();
    m_ifStop = true;
    if (m_worker)
    {
        // exit()：通知 worker 排空队列后自然退出，不等待，安全地从任意线程调用
        m_worker->exit();
        m_worker.reset();
    }
    m_extraWorker.reset();
    WriteLocker locker(m_lock);
}
```

`switchToManual()` 先 stopWorker 再 clear：

```cpp
Ret AutoGuideHandler::switchToManual()
{
    for (auto& flow : m_flows)
        flow->stopWorker();
    m_flows.clear();
    m_runningFlowInfos.clear();
    return ERROR_NO;
}
```

**三种线程停止方式的对比：**

| 方案 | pending task | 是否阻塞 | self-join 安全 | 数据完整 |
|:---:|:---:|:---:|:---:|:---:|
| `join()` | 全部执行完 | ✅ 阻塞 | ❌ 崩溃 | ✅ |
| `terminate()` | 丢弃 | ✅ 不阻塞 | ✅ | ❌ |
| **`exit()`** | **全部执行完** | **✅ 不阻塞** | **✅** | **✅** |

- `join()`：等 worker 排空 + 线程退出，阻塞调用方。从 worker 自身调用时抛 `system_error`
- `terminate()`：丢弃 pending task，避免等待。但 `exit()` 也能不阻塞且保留 task
- `exit()`：通知 worker 排空已有队列后自然退出线程 loop，立即返回不阻塞。task 全部正常执行完毕，不丢数据

## 教训/预防

> [!tip] 如何避免再次踩坑
> - `postTask` / `postToThread` 等异步派发场景，优先使用 `weak_ptr` 捕获而非 `shared_ptr`
> - **标记条件**：lambda 捕获的 shared_ptr 会被序列化到另一个线程的任务队列中，且闭包生命周期可能长于原始持有者
> - 代码审查 checklist 增加一项："lambda 是否按值捕获了 `shared_ptr` 并 post 到其他线程？"
> - `std::shared_ptr` vs `QSharedPointer`：需要 weak_ptr 时用标准库，Qt 的 `QWeakPointer` 在 `QSharedPointer` 中的使用方式略有不同

## 关联笔记

- [[shared-ptr-lambda-capture-lifecycle|shared_ptr lambda 捕获生命周期陷阱]] — C++ 原理详解
- [[rivian-promise-double-setvalue-crash|Rivian 服务端崩溃分析]] — 同根因的连锁崩溃现场
- [[heap-lock-contention|堆锁竞争分析]] — 线程泄漏加剧的内存碎片化问题
