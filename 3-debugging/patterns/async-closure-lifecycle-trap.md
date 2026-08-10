---
title: 异步闭包生命周期陷阱（两案例合并总结）
tags: [cpp, debug, concurrency, lambda, shared-ptr, threadpool, pattern]
date: 2026-08-07
---

## 概述

> [!tip] 核心思路
> 异步闭包的生命周期由任务执行与调度组件决定，而非调用点；组件对闭包的不当保留会造成引用泄漏或内存滞留——两种变体，同一根源。

**异步闭包的生命周期**：异步闭包指通过 `postTask`/线程池 `push` 投递到其他线程执行的 lambda。其生命周期不随调用点返回而结束，而是延续到"出队执行完毕且任务对象被销毁"为止，由三个阶段构成：

1. **投递** — 调用点执行 `postTask(lambda)`，闭包被包装成任务对象放入组件队列，此刻起脱离调用点作用域
2. **执行** — 组件从队列取出任务对象并执行闭包（变体 A 的滞留发生在此阶段之前）
3. **销毁** — 任务对象执行完后应被销毁、释放其捕获（变体 B 的滞留发生在此阶段之后）

三个阶段均由**任务执行与调度组件**控制，调用点无法干预。该组件（executor / 任务队列 / 线程池）是负责接收、排队、调度、执行异步任务的运行时载体，本项目对应：

- `TaskRunner` — 执行器接口（`push`/`run`）
- `TaskLoop` — 任务循环，单线程从队列取任务执行
- `ThreadPool` — 线程池，多消费者 + 任务缓冲
- `Thread` — 宿主线程

```cpp
flow->postTask([flow, ...]() { ... });   // 调用点返回了，闭包仍被组件持有，生命周期≠调用点作用域
```

组件在阶段 2 之前或阶段 3 之后对任务对象的不当保留，分别产生下文两种变体：

## 两种变体

### 变体 A：入队未执行任务持引用（引用环）

> [!danger] 变体 A
> lambda 按值捕获 shared_ptr 投进**对象自己的 worker 队列**，形成 对象→队列→lambda→对象 的环，析构/join 永不执行。

- **案例**：[[bf-auto-guide-thread-leak-weak-ptr-fix]] — 自动引导切手动后线程只增不减
- 机制：`m_flows.clear()` 后 refcount 仍被队列中 lambda 持有 → `~AutoGuideFlow()`（含 `m_worker->join()`）不执行 → 线程泄漏
- 判别：线程数只增不减；切手动后不回落
- 修复：捕获改 `weak_ptr + lock`（断环在捕获点）

### 变体 B：已执行任务被池保留（捕获不销毁）

> [!danger] 变体 B
> 线程池保留已执行完的任务对象，任务槽被覆盖前其按值捕获的数据一直存活——执行完成 ≠ 释放完成。

- **案例**：[[tnrs-multisensor-jpeg-cache-threadpool-retention]] — 去车后内存只涨不跌
- 机制：写盘 lambda 执行完，池保留任务对象 → `items` 向量（≈500MB）滞留
- 判别：手动 `join()` 线程池后内存回落（铁证）
- 修复：任务末尾显式释放 `items.clear()` / `pic.reset()`（释放点在任务内）

## 对比

| 维度 | 变体 A（引用环） | 变体 B（池保留） |
|------|------|------|
| 闭包位置 | 队列中未执行 | 已执行完 |
| 生命周期延长 | 入队起点被延长 | 执行终点被延长 |
| 泄漏物 | 对象 + 线程 | 捕获的数据 |
| 特征 | 线程数只增不减 | 内存只涨不跌 |
| 判别实验 | 切手动线程不回落 | join 池内存回落 |
| 修复方式 | weak_ptr 断环 | 任务内显式释放 |
| 适用条件 | 对象销毁后任务可放弃 | 数据必须活到任务结束 |

## 修复原则

> [!success] 选择依据
> 对象生命周期短、任务可放弃 → `weak_ptr + lock`；数据必须存活到任务结束、结束后必须释放 → 任务末尾显式清空。

```cpp
// 弱引用：对象没了任务放弃执行
std::weak_ptr<T> weak = sp;
worker->push([weak]() {
    auto p = weak.lock();
    if (p) p->doSomething();
});

// 显式释放：数据活到任务结束，结束后立即清空
pool->push([items = std::move(items)]() mutable {
    // ...处理...
    items.clear();   // 防池保留任务对象导致滞留
});
```

## 教训/预防

> [!tip] 如何避免再次踩坑
> 审查所有投给 worker/线程池的 lambda：捕获了 shared_ptr 或大数据就必须显式管理其生命周期（weak_ptr 或任务末释放）；判别"任务执行与调度组件保留闭包"用 join/clear 对照实验。

- 代码审查：逐项核对 [[cpp-code-review-checklist]]（lambda 是否按值捕获 shared_ptr 并投递到其他线程？任务捕获的大数据是否在任务内释放？）
- 原理详解：[[shared-ptr-lambda-capture-lifecycle]]
- 分析方法：[[windbg-smartptr-refcount-dump-analysis]]
