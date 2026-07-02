---
title: heap-corruption-c0000374
tags: [debug, crash, windbg, heap-corruption, double-free, c0000374]
date: 2026-07-02
---

## 概念/定义

> [!tip] 核心思路
> `c0000374`（STATUS_HEAP_CORRUPTION）是 Windows 堆管理器在 `RtlFreeHeap` 中检测到堆元数据被破坏或 double-free 时抛出的异常。与 `c0000005`（访问违例）不同，它表示**堆的内部状态不一致**，而不是简单的非法地址访问。

## 关键要点

### c0000374 vs c0000005 对比

| 特征 | `c0000005` | `c0000374` |
|------|------------|------------|
| 含义 | Access Violation | Heap Corruption |
| 触发点 | 读写非法地址 | `free()` / `delete` 时堆管理器检测到异常 |
| 典型原因 | NULL 解引用、UAF、野指针写 | double-free、free 地址不是堆起始、堆元数据被覆盖 |
| Dump 中表现 | 明确的可读/可写地址违规 | 停在 `ntdll!RtlFreeHeap` 或 `ntdll!RtlReportFatalFailure` |

### double-free 的特征

> [!warning] 如何在 Dump 中确认 double-free

在 Windbg 中：
```
!heap -p -a <free时传入的地址>
```

输出示例：
```
address 000002a3faaab3d0 found in _HEAP @ 2a3f73f0000
  HEAP_ENTRY: 000002a3faaab3d0 —— state: (free)    ← 已经标记为 free！
```

> [!danger] 如果 `state: (free)` 但代码正在执行 `free()` → **double-free**，即该地址已被释放过一次。

如果 `state: (busy)` → 不是 double-free，可能是堆元数据被 buffer overflow/underflow 破坏了。

### 完整诊断流程

```
1. .ecxr                          → 查看异常上下文
2. kPL                            → 查看调用栈，找到触发 free 的代码
3. !heap -p -a <addr>             → 查看 address 所在的 heap entry 状态
4. !address <addr>                → 查看地址所属的内存区域类型
5. dv / frame N / r               → 查看函数参数和寄存器，定位被 free 的对象
```

### 常见场景

| 场景 | 表现 | 诊断线索 |
|------|------|----------|
| **Qt COW double-free** | `~QVector<T>()` → `freeData` → heap corruption | `!heap -p -a` 显示 `(free)`；调用栈中有 `detach()` / `begin()` |
| **手写 double-free** | 两次 `delete ptr` | `!heap -p -a` 显示 `(free)` |
| **Buffer overflow** | 随机崩溃在 free 时 | `!heap -p -a` 显示 `(busy)` 但堆元数据异常 |
| **跨线程共享释放** | 线程 A 释放后线程 B 再释放 | `(free)` + 多线程调用栈 |

## 参考资料

- [Microsoft: STATUS_HEAP_CORRUPTION](https://docs.microsoft.com/en-us/windows/win32/debug/system-error-codes--1300-1699-)
- [[bf-qt-cow-multithread-double-free-crash]] — Qt COW 导致 double-free 的实际案例
- [[cross-thread-image-race-serialization-crash]] — 同类：隐式共享多线程竞争导致堆损坏
- [[rivian-promise-double-setvalue-crash]] — double-setvalue 导致的堆损坏
- [[heap-lock-contention]] — Windbg `!heap -s` 堆分析
