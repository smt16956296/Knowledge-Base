---
title: shared_ptr lambda 捕获生命周期陷阱
tags: [cpp, language, shared-ptr, memory, lambda, concurrency]
date: 2026-07-18
---

## 概念/定义

> [!tip] 核心思路
> Lambda 按值捕获 `shared_ptr` 会创建一个额外的引用计数，使对象的生命周期延长到闭包被销毁为止。当 lambda 被派发到其他线程的任务队列时，这个闭包可能比预期的生命周期长得多，造成==引用泄漏==（reference leak）。

C++11 引入的 `shared_ptr` 通过引用计数管理对象的生命周期。`shared_ptr` 本身可以像普通值一样拷贝——每次拷贝增加引用计数。当最后一个 `shared_ptr` 被销毁时，管理的对象才被释放。

```cpp
auto sp = std::make_shared<Widget>();
assert(sp.use_count() == 1);          // 一个所有者

auto copy = sp;
assert(sp.use_count() == 2);          // 两个所有者

copy.reset();
assert(sp.use_count() == 1);          // 回到一个
```

## 关键要点

### 陷阱触发条件

当以下条件同时满足时，就会发生引用泄漏：

1. **Lambda 按值捕获 `shared_ptr`** — `[sp]() { sp->doSomething(); }`
2. **Lambda 被序列化到另一个线程** — 通过 `postTask`、`async`、线程池等
3. **任务队列的消费者生命周期长于预期** — 队列未及时排空，或队列本身持有关闭包
4. **对象的所有者想提前释放对象** — 调用 `reset()` 或 `clear()` 后发现 refcount 不归零

### 堆栈 vs 队列中的 lambda

| 场景 | lambda 生命周期 | shared_ptr refcount 行为 |
|------|:---:|:---:|
| 直接调用 `f([sp]{...})`（同步） | 函数返回时 | 🔒 安全 |
| `std::thread([sp]{...}).detach()` | 线程退出时 | ⚠️ 需要注意 |
| `queue.push([sp]{...})`（任务队列） | **任务出队执行后** | 🔴 **容易泄漏** |
| `std::async([sp]{...})` | future 析构时 | ⚠️ 需要注意 |

### 经典反模式

```cpp
class Worker {
    ThreadSPtr m_thread;
public:
    void postTask(std::function<void()> task);
};

class Manager {
    std::shared_ptr<Worker> m_worker;
    
    void doSomething() {
        auto wp = m_worker;               // 获取 shared_ptr
        m_worker->postTask([wp]() {       // ❌ 按值捕获 shared_ptr
            wp->process();
        });
        // 此时 m_worker.reset() — refcount 降到 1（lambda 还持有）
        // Worker 不被析构，thread 不 join → 泄漏
    }
};
```

## 解决方案

### 方案 1：weak_ptr + lock（推荐）

```cpp
std::weak_ptr<AutoGuideFlow> weakFlow = flow;
flow->postTask([weakFlow, robotId, signal]() {
    auto sp = weakFlow.lock();
    if (sp) {
        sp->onPartReady(robotId, signal);
    }
});
```

==lambda 只持有 weak_ptr，不增加引用计数==。当原始 shared_ptr 被 reset 后，`lock()` 返回空，lambda 安全跳过。

**适用场景**：
- 异步任务可以被安全跳过（如信号处理、缓存更新、UI 刷新）
- 数据完整性要求高（写数据库/文件的任务应该执行完再析构）

### 方案 2：弱引用 + worker 线程优雅退出（推荐组合）

weak_ptr 解决了引用泄漏，但还需要考虑 worker 线程自身的停止策略。三种线程停止方式：

| 方式 | pending task | 是否阻塞 | self-join 安全 | 数据完整 |
|:---:|:---:|:---:|:---:|:---:|
| `join()` | 全部执行完 | ✅ 阻塞 | ❌ 崩溃 | ✅ |
| `terminate()` | 丢弃 | ✅ 不阻塞 | ✅ | ❌ |
| **`exit()`** | **全部执行完** | **✅ 不阻塞** | **✅** | **✅** |

```cpp
class AutoGuideFlow {
    zyxlib::ThreadSPtr m_worker;
public:
    void stopWorker() {
        // 先断连通知，防止新 task 加入
        m_connections.disconnect();
        m_ifStop = true;
        if (m_worker) {
            m_worker->exit();   // 通知 worker 排空队列后自然退出，不等待
            m_worker.reset();   // 释放 Thread 对象
        }
    }
    
    ~AutoGuideFlow() {
        stopWorker();    // 析构统一调 stopWorker，不直接 join
    }
};
```

```cpp
// 外部调用侧：在释放 shared_ptr 之前先停 worker
void switchToManual() {
    for (auto& flow : m_flows)
        flow->stopWorker();   // exit() 不阻塞
    m_flows.clear();          // 析构时 m_worker 已 null，跳过 join
}
```

**适用场景**：
- 任务不可丢弃（必须执行完毕）
- worker 线程可能在 task 处理中间接触发自身的析构（需避免 self-join）

> [!warning] join() 的 self-join 陷阱
> 如果存在回调链 `worker 线程执行 task → 触发对象析构 → join(worker)`，`join()` 会抛 `std::system_error(resource_deadlock_would_occur)`。此时必须用 `exit()` 替代 `join()`。详见 [[bf-auto-guide-thread-leak-weak-ptr-fix|BF 自动引导线程泄漏笔记]] 的"第二轮问题"章节。

### 方案 3：shared_ptr + 提前 reset 捕获

```cpp
auto flow = m_flows[robotId];
flow->postTask([flow = std::move(flow)]() {  // move 而非 copy
    // 但 postTask 内部可能还 copy...
});
```

大部分 `postTask` 内部实现会再次拷贝 `std::function`，因此 `std::move` 只能减少一次拷贝，不能解决根本问题。

## 示例代码

### 复现引用泄漏

```cpp
#include <iostream>
#include <memory>
#include <thread>
#include <functional>
#include <queue>
#include <chrono>

struct Resource {
    ~Resource() { std::cout << "~Resource()\n"; }
    void work() { std::cout << "working\n"; }
};

class Runner {
    std::queue<std::function<void()>> m_tasks;
    std::thread m_thread;
    bool m_running = true;
public:
    Runner() {
        m_thread = std::thread([this] {
            while (m_running) {
                if (!m_tasks.empty()) {
                    auto task = std::move(m_tasks.front());
                    m_tasks.pop();
                    task();
                } else {
                    std::this_thread::sleep_for(std::chrono::milliseconds(10));
                }
            }
        });
    }
    void post(std::function<void()> task) { m_tasks.push(std::move(task)); }
    ~Runner() { m_running = false; m_thread.join(); }
};

int main() {
    auto runner = std::make_shared<Runner>();
    auto res = std::make_shared<Resource>();
    
    // ❌ bug: shared_ptr 被 lambda 捕获
    runner->post([res] { res->work(); });
    
    // 期望释放 Resource，但 lambda 还持有
    res.reset();
    // Resource::~Resource() 不打印 — 泄漏
    
    // 只有在 runner 的生命周期结束后才释放
    runner.reset();
    // 这时候 Resource 才被释放
}
```

### 修复版

```cpp
int main() {
    auto runner = std::make_shared<Runner>();
    auto res = std::make_shared<Resource>();
    
    // ✅ weak_ptr + lock
    std::weak_ptr<Resource> weakRes = res;
    runner->post([weakRes] {
        auto sp = weakRes.lock();
        if (sp) sp->work();
    });
    
    res.reset();
    // ~Resource() 立即调用 ✅
    
    runner.reset();
}
```

## 注意事项/踩坑点

> [!warning] weak_ptr 不是免费的
> 每次 `lock()` 需要原子操作（增加/减少引用计数），高频调用有轻微性能开销。但相比线程泄漏带来的崩溃风险，这个开销可以忽略。

> [!warning] Qt QSharedPointer 的 QWeakPointer 语法不同
> ```cpp
> // QSharedPointer
> QWeakPointer<Widget> weak = widget;      // 隐式构造
> auto sp = weak.toStrongRef();            // 提升（不是 lock()）
> if (sp) sp->show();
> ```
> 
> 如果团队需要在 Qt 环境和标准库之间切换，注意 API 差异。

> [!warning] 区分"跨线程 post"和"同线程延迟调用"
> - `QTimer::singleShot` / `QMetaObject::invokeMethod` 如果目标对象已析构，Qt 的事件循环会自动跳过
> - `postTask` 到自定义 worker 线程没有这种保护 → 必须用 weak_ptr

## std::shared_ptr 与 QSharedPointer 对比

| 特性 | std::shared_ptr | QSharedPointer |
|------|:---:|:---:|
| weak_ptr 支持 | `std::weak_ptr` | `QWeakPointer` |
| weak_ptr 提升 | `.lock()` | `.toStrongRef()` |
| 线程安全 refcount | ✅ 标准保证 | ✅ 原子操作 |
| 交叉兼容 | — | `QSharedPointer::toStdSharedPtr()` |
| 适用场景 | 泛型 C++ 代码 | Qt 生态、元对象系统 |

> 在混合 Qt + 标准库的项目中，如果团队明确需要 weak_ptr，建议统一使用 `std::shared_ptr` + `std::weak_ptr`，减少认知负担。

## 参考资料

- [C++ Reference: std::shared_ptr](https://en.cppreference.com/w/cpp/memory/shared_ptr)
- [C++ Reference: std::weak_ptr](https://en.cppreference.com/w/cpp/memory/weak_ptr)
- [C++ Reference: Lambda expressions](https://en.cppreference.com/w/cpp/language/lambda)
- 关联笔记：[[bf-auto-guide-thread-leak-weak-ptr-fix|BF 自动引导切手动线程泄漏 — weak_ptr 修复]]
