---
title: C++ 代码审查 Checklist
tags: [cpp, review, checklist, concurrency, memory]
date: 2026-08-07
---

## 说明

> [!info] 使用方式
> 代码评审时逐项核对；此清单随踩坑记录持续补充。

## 审查清单

| 类别 | 检查项 | 风险/危害 | 处置建议 | 参考 |
|------|--------|-----------|----------|------|
| 并发/异步闭包 | lambda 是否按值捕获 `shared_ptr` 并投递到其他线程（`postTask`/线程池 `push`）？ | 闭包生命周期由任务执行与调度组件决定；投进对象自身队列的 pending 任务持引用可形成引用环，析构/join 永不执行 → 对象与线程泄漏 | 对象生命周期短、任务可放弃 → 捕获 `weak_ptr + lock`（断环在捕获点） | [[async-closure-lifecycle-trap]] |
| 并发/异步闭包 | 任务捕获的大数据（向量/图片/条目）是否在任务内显式释放？ | 线程池保留已执行任务对象，任务槽被覆盖前其捕获一直存活 → 写盘完成但内存只涨不跌 | 任务末尾显式释放：`items.clear()` / `pic.reset()`（lambda 需 `mutable`） | [[async-closure-lifecycle-trap]] |

## 补充记录

- 2026-08-07 初始建立：异步闭包生命周期陷阱两个变体（引用环 / 线程池保留任务捕获），来源 [[bf-auto-guide-thread-leak-weak-ptr-fix]] 与 [[tnrs-multisensor-jpeg-cache-threadpool-retention]]
