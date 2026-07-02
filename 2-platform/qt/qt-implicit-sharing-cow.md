---
title: qt-implicit-sharing-cow
tags: [cpp, qt, implicit-sharing, copy-on-write, detach, qvector, qstring, multithreading]
date: 2026-07-02
---

## 概念/定义

> [!tip] 核心思路
> Qt 容器（`QVector`、`QString`、`QByteArray` 等）采用**隐式共享**（Implicit Sharing，也叫 Copy-on-Write / COW）：拷贝操作是浅拷贝（共享内部数据块 d-pointer），仅在**非 const 访问**时触发 **detach**（深拷贝），创建独立副本。

```cpp
QVector<int> a = {1, 2, 3};
QVector<int> b = a;          // 浅拷贝：a 和 b 共享同一个 d-pointer，refcount = 2

const auto& x = b[0];        // const 访问 → 不触发 detach
b[0] = 10;                   // 非 const operator[] → 触发 detach → b 获得独立副本
                             // a 仍指向旧数据，refcount = 1
```

## 关键要点

### detach 触发条件

> [!warning] 以下操作对非 const QVector 会触发 detach
> `operator[](int)`、`begin()`、`end()`、`data()`、`reserve()`、`resize()`、`clear()`、`append()`、`remove()` 等

```cpp
QVector<Foo> vec;           // 非 const QVector
vec.begin();                 // ← 触发 detach（如果 refcount > 1）
vec.operator[](0);           // ← 触发 detach

const QVector<Foo>& cvec = vec;
cvec.begin();                // ← const_iterator begin() const，不 detach
cvec.at(0);                  // ← const T& at(int) const，不 detach
```

### 范围 for 循环的陷阱

```cpp
// ❌ 危险：auto& 触发非 const begin() → detach
for (auto& elem : someVector)  { ... }

// ✅ 安全：const auto& 调用 const begin() → 不 detach
for (const auto& elem : someVector) { ... }
```

> [!warning] `auto&` 即使不写元素也会触发 detach
> C++ 编译器根据 `auto&`（非 const）选择 `iterator begin()`（非 const），Qt 在 refcount > 1 时自动 detach。**不需要真正写入元素，detach 已经发生了。**

### 多线程下的致命问题

```
1. Thread A 通过 ReadLocker 获取 QVector 的浅拷贝 → refcount = 2
2. Thread B 用 auto& 遍历自己的浅拷贝 → begin() 触发 detach
   → 创建新数据，旧数据 refcount 减 1
   → 如果 refcount = 0 → free(旧数据)
3. Thread A 仍持有浅拷贝，其 d-pointer 指向已释放内存
4. Thread A 的后续操作（析构、读、序列化）→ UAF / double-free / heap corruption
```

> [!danger] 核心矛盾
> Qt 隐式共享的 refcount **跨线程不安全**。==任何线程的非 const 访问都可能导致其他线程持有的浅拷贝变为悬挂指针。== 读取操作本身不会导致崩溃，但后续的析构或访问会触发。

### Qt COW 与其他 COW 的区别

| 场景 | 实现 | 线程安全 |
|------|------|----------|
| OS 虚拟内存 fork() | Page 级别 | ✅ OS 管理 |
| C++ `std::string` (C++03) | 引用计数 | ⚠️ 部分实现 |
| C++ `std::string` (C++11+) | 无 COW | ✅ 独立副本 |
| **Qt `QVector`/`QString`** | **d-pointer + 原子 refcount** | **⚠️ refcount 原子，但 detach 时机依赖于调用的 const 性** |
| `isv::memory::SharedPtr` | 原子引用计数 | ✅ Interlocked 操作 |

## 安全实践

1. **`const auto&` 默认原则**：遍历 Qt 容器时，不需要修改元素就用 `const auto&`
2. **跨线程数据隔离**：从锁保护的共享数据拷贝出去后，要么立即 detach 为独立副本，要么通过 const-only 路径访问
3. **detach 审计**：审查所有 `auto&` 循环是否可能遍历共享数据

## 参考资料

- [Qt Implicit Sharing 官方文档](https://doc.qt.io/qt-5/implicitsharing.html)
- [[bf-qt-cow-multithread-double-free-crash]] — 本原理导致的实际崩溃案例
- [[cross-thread-image-race-serialization-crash]] — 同类型的隐式共享多线程竞争崩溃
- [[copy-on-write]] — 操作系统/文件系统层面的 COW 原理
